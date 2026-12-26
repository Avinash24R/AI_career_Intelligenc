from typing import TypedDict
from langgraph.graph import StateGraph, END
from app.agents import (
    profile_agent, discover_job_results, extract_job_leads,
    research_company, match_candidate, draft_outreach
)

class CareerState(TypedDict, total=False):
    profile: dict
    query: str
    location: str
    max_jobs: int
    profile_analysis: dict
    search_results: list
    jobs: list
    analyses: list
    errors: list

def profile_node(state: CareerState):
    return {"profile_analysis": profile_agent(state["profile"])}

def discovery_node(state: CareerState):
    try:
        raw = discover_job_results(state["query"], state["location"], state["max_jobs"])
        return {"search_results": raw, "jobs": extract_job_leads(raw, state["max_jobs"])}
    except Exception as exc:
        return {"errors": state.get("errors", []) + [f"job_discovery: {exc}"]}

def research_and_match_node(state: CareerState):
    analyses, errors = [], list(state.get("errors", []))
    for job in state.get("jobs", []):
        try:
            research = research_company(job)
            match = match_candidate(job, research, state["profile"])
            outreach = draft_outreach(job, research, match, state["profile"])
            analyses.append({
                "job": job,
                "company_research": research,
                "match": match,
                "outreach": outreach
            })
        except Exception as exc:
            errors.append(f'{job.get("company", "unknown")}: {exc}')
    return {"analyses": analyses, "errors": errors}

def build_workflow():
    workflow = StateGraph(CareerState)
    workflow.add_node("profile_analysis", profile_node)
    workflow.add_node("job_discovery", discovery_node)
    workflow.add_node("company_research_matching_outreach", research_and_match_node)
    workflow.set_entry_point("profile_analysis")
    workflow.add_edge("profile_analysis", "job_discovery")
    workflow.add_edge("job_discovery", "company_research_matching_outreach")
    workflow.add_edge("company_research_matching_outreach", END)
    return workflow.compile()
