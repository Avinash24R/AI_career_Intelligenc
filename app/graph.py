"""LangGraph orchestration: discover -> one branch per company (parallel,
bounded) -> report. SQLite checkpoints let an interrupted run resume without
repeating finished companies."""
import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, Send

from app.agents import contacts, discovery, matching, pitch, research
from app.fetch import fetch
from app.gateway import BudgetExhausted, Gateway
from app.obs import event
from app.search import SearchError
from app.store import company_key

PITCH_PRIORITIES = ("HIGH PRIORITY", "APPLY", "NETWORK FIRST")


@dataclass
class Deps:
    gateway: Gateway
    searcher: Any
    profile: dict
    fetcher: Callable = fetch
    include_seen: bool = False  # by default a company analysed in an earlier run is skipped
    force_pitch: bool = False   # draft even for a low score (used when you name the company)


class State(TypedDict):
    location: str
    max_jobs: int
    max_companies: int
    items: list
    results: Annotated[list, operator.add]
    errors: Annotated[list, operator.add]


class Branch(TypedDict):
    item: dict


def find_openings(searcher, item: dict, errors: list) -> list[dict]:
    """Current Google Jobs listings for exactly this employer."""
    try:
        jobs_method = getattr(searcher, "jobs", None)
        if jobs_method is None:
            return []
        found, _ = jobs_method(f"{item['company']} jobs")
    except SearchError as exc:
        errors.append(f"{item['company']}: {exc}")
        return []
    key = company_key(item["company"])
    return [{k: job[k] for k in ("title", "location", "url", "posted", "via")}
            for job in found if company_key(job["company"]) == key][:8]


def build_workflow(deps: Deps, checkpointer=None):
    def discover(state: State):
        errors: list = []
        if state.get("items"):  # a company named on the command line
            return {"errors": errors}
        store = deps.gateway.store
        skip = (lambda _: False) if deps.include_seen else store.is_seen
        items: list = []
        if state["max_jobs"] > 0:
            try:
                items += discovery.discover_jobs(deps.searcher, state["location"], state["max_jobs"], errors, skip)
            except Exception as exc:
                errors.append(f"discovery of jobs: {exc}")
        if state["max_companies"] > 0:
            taken = {company_key(i["company"]) for i in items}
            try:
                items += discovery.discover_companies(
                    deps.gateway, deps.searcher, state["location"], state["max_companies"], errors,
                    lambda name: company_key(name) in taken or skip(name))
            except BudgetExhausted:
                raise
            except Exception as exc:
                errors.append(f"discovery of companies: {exc}")
        if not items and not errors:
            errors.append("no new companies found. Try another --location, or --include-seen to repeat.")
        event("discovered", companies=len(items), errors=len(errors))
        return {"items": items, "errors": errors}

    def fan_out(state: State):
        return [Send("analyse", {"item": item}) for item in state["items"]] or END

    def analyse(state: Branch):
        item, errors = state["item"], []
        try:
            page = None
            if item.get("title"):
                item, page = discovery.verify_job(item, deps.fetcher)
                if item["availability"] == "closed":
                    return {"errors": [f"{item['company']}: vacancy closed, skipped"]}
            sources = research.gather_sources(item, page, deps.searcher, errors, deps.fetcher)
            facts = research.research_company(deps.gateway, item, sources)
            match = matching.match_project(deps.gateway, item, facts, deps.profile)
            row = {"item": item, "research": facts, "match": match,
                   "strategy": matching.classify(match, item),
                   "openings": find_openings(deps.searcher, item, errors)}
            # Spend tokens on people and prose only where the fit justifies it.
            if deps.force_pitch or row["strategy"]["priority"] in PITCH_PRIORITIES:
                row["contacts"] = contacts.find_contacts(deps.gateway, deps.searcher, item["company"], errors)
                row["pitch"] = pitch.draft_pitch(deps.gateway, item, match, deps.profile)
            deps.gateway.store.audit(deps.gateway.run_id, "decision", {
                "company": item["company"], "score": match["score"], "caps": match["score_caps"],
                "priority": row["strategy"]["priority"], "sources": [s["url"] for s in facts["sources"]]})
            deps.gateway.store.mark_seen(item["company"], deps.gateway.run_id)
            return {"results": [row], "errors": errors}
        except BudgetExhausted:
            raise  # stop the run; resume later from the checkpoint
        except Exception as exc:  # one company failing must not stop the others
            event("company_failed", company=item.get("company"), error=type(exc).__name__)
            return {"errors": errors + [f"{item.get('company', 'unknown')}: {exc}"]}

    graph = StateGraph(State)
    graph.add_node("discover", discover, retry_policy=RetryPolicy(max_attempts=2, initial_interval=2.0))
    graph.add_node("analyse", analyse)
    graph.add_edge(START, "discover")
    graph.add_conditional_edges("discover", fan_out, ["analyse", END])
    graph.add_edge("analyse", END)
    return graph.compile(checkpointer=checkpointer)
