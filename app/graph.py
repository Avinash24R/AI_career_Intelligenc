"""LangGraph orchestration: discover -> one branch per company (parallel,
bounded) -> report. SQLite checkpoints let an interrupted run resume without
repeating finished companies."""
import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, Send

from app.agents import contacts, discovery, matching, pitch, research
from app.fetch import fetch
from app.gateway import BudgetExhausted, Gateway
from app.obs import event
from app.search import Searcher

PITCH_PRIORITIES = ("HIGH PRIORITY", "APPLY", "NETWORK FIRST")


def merge_unique(left: list, right: list) -> list:
    merged = list(left)
    for item in right:
        if item not in merged:
            merged.append(item)
    return merged


@dataclass
class Deps:
    gateway: Gateway
    searcher: object
    profile: dict
    fetcher: Callable = fetch
    new_only: bool = False  # skip companies analysed within the cache lifetime


class State(TypedDict):
    location: str
    max_jobs: int
    max_companies: int
    items: list
    results: Annotated[list, merge_unique]
    errors: Annotated[list, merge_unique]


class Branch(TypedDict):
    item: dict


def build_workflow(deps: Deps, checkpointer=None):
    def discover(state: State):
        errors: list = []
        found = []
        for name, agent, limit in (("jobs", discovery.discover_jobs, state["max_jobs"]),
                                   ("companies", discovery.discover_companies, state["max_companies"])):
            if limit <= 0:
                continue
            try:
                found += agent(deps.gateway, deps.searcher, state["location"], limit, errors)
            except BudgetExhausted:
                raise
            except Exception as exc:
                errors.append(f"discovery of {name}: {exc}")
        # One branch per company: a company with a vacancy wins over the company-only lead.
        items, seen = [], set()
        for item in found:
            key = item["company"].lower().strip()
            done = deps.new_only and deps.gateway.store.get(deps.gateway.store.key("seen", key))
            if key not in seen and not done:
                seen.add(key)
                items.append(item)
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
                   "strategy": matching.classify(match, item)}
            # Spend tokens on people and prose only where the fit justifies it.
            if row["strategy"]["priority"] in PITCH_PRIORITIES:
                row["contacts"] = contacts.find_contacts(deps.gateway, deps.searcher, item["company"], errors)
                row["pitch"] = pitch.draft_pitch(deps.gateway, item, match, deps.profile)
            deps.gateway.store.audit(deps.gateway.run_id, "decision", {
                "company": item["company"], "score": match["score"], "caps": match["score_caps"],
                "priority": row["strategy"]["priority"], "sources": [s["url"] for s in facts["sources"]]})
            store = deps.gateway.store
            store.put(store.key("seen", item["company"].lower().strip()), True)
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
