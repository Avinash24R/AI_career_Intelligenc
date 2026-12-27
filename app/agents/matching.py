"""Agent 5 (project matching) and Agent 9 (application strategy).

The model proposes; code enforces the scoring rules."""
import json

from app.agents.candidate import brief
from app.gateway import Gateway
from app.schemas import MatchJudgement
from app.security import untrusted

PROMPT = """You are a strict technical match analyst. Score the candidate's verified projects against the
company's evidenced needs: technical_alignment 0-30, ai_infra_relevance 0-25, capability_alignment 0-20,
role_compatibility 0-15. Use only project names and features exactly as written in the candidate profile.
Merely using the word AI is not alignment. Missing core requirements and seniority gaps lower scores.
List missing skills honestly."""

GATEWAY_TOPICS = {"cost", "latency", "model_routing", "caching", "rate_limiting", "token_budgets",
                  "multi_tenancy", "concurrency", "scalability", "observability", "reliability",
                  "provider_dependency"}


def evidence_points(findings: list[dict]) -> int:
    verified = [f for f in findings if f["quote_verified"]]
    a = sum(f["category"] == "A_public_challenge" for f in verified)
    b = sum(f["category"] == "B_job_requirement" for f in verified)
    return min(10, 4 * a + 3 * b + (1 if findings else 0))


def score(judgement: MatchJudgement, research: dict, profile: dict) -> dict:
    features = {p["name"]: set(p.get("features", [])) for p in profile["projects"]}
    matches = []
    for match in judgement.matches:
        if match.project in features:  # invented projects and features are dropped
            matches.append({**match.model_dump(),
                            "features": [f for f in match.features if f in features[match.project]]})

    def clamp(value, top):
        return max(0, min(value, top))

    parts = {"technical_alignment": clamp(judgement.technical_alignment, 30),
             "ai_infra_relevance": clamp(judgement.ai_infra_relevance, 25),
             "capability_alignment": clamp(judgement.capability_alignment, 20),
             "role_compatibility": clamp(judgement.role_compatibility, 15),
             "evidence_quality": evidence_points(research["findings"])}
    total = sum(parts.values())

    caps = []
    supported = [f for f in research["findings"]
                 if f["quote_verified"] and f["category"] in ("A_public_challenge", "B_job_requirement")]
    if not supported:
        caps.append((45, "no verified public need or requirement"))
    elif not any(f["topic"] in GATEWAY_TOPICS | {"rag_documents", "backend"} for f in supported):
        caps.append((55, "verified needs are unrelated to the projects"))
    if not research.get("uses_llms"):
        caps.append((35, "no evidence the company uses LLMs"))
    if not any(m["features"] for m in matches):
        caps.append((30, "no concrete project feature matched"))
    for limit, _ in caps:
        total = min(total, limit)

    return {"score": total, "breakdown": parts, "score_caps": [why for limit, why in caps],
            "company_builds": judgement.company_builds,
            "team_appears_to_need": judgement.team_appears_to_need,
            "matches": matches, "missing_skills": judgement.missing_skills,
            "evidence": [{k: f[k] for k in ("claim", "category", "source_url")} for f in supported]}


def classify(match: dict, item: dict) -> dict:
    """Deterministic strategy. Nothing is ever applied for or sent."""
    total = match["score"]
    has_job = bool(item.get("title")) and item.get("availability") != "closed"
    if total >= 70 and match["breakdown"]["evidence_quality"] >= 4:
        label = "HIGH PRIORITY" if has_job else "NETWORK FIRST"
    elif total >= 50:
        label = "APPLY" if has_job else "NETWORK FIRST"
    else:
        label = "LOW PRIORITY"
    action = {"HIGH PRIORITY": "Check the vacancy is open, review the drafts, then apply and message one contact.",
              "APPLY": "Check the vacancy is open, then apply with a reviewed resume.",
              "NETWORK FIRST": "Ask one engineer or manager for a short technical conversation.",
              "LOW PRIORITY": "Skip unless you find stronger evidence."}[label]
    return {"priority": label, "next_action": action}


def match_project(gateway: Gateway, item: dict, research: dict, profile: dict) -> dict:
    evidence = {"company": item["company"], "role": item.get("title", ""),
                "job_description": item.get("description", "")[:2500],
                "summary": research["company_summary"], "stack": research["stack"],
                "findings": [{k: f[k] for k in ("claim", "topic", "category")} for f in research["findings"]]}
    user = (f"Candidate profile (trusted):\n{json.dumps(brief(profile))}\n"
            f"{untrusted('company_evidence', evidence)}")
    judgement = gateway.ask(MatchJudgement, PROMPT, user, tier="strong", max_tokens=1600)
    return score(judgement, research, profile)
