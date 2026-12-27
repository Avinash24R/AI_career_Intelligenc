from app.schemas import MatchJudgement


def score(judgement: MatchJudgement, research: dict, profile: dict) -> dict:
    breakdown = {
        "technical_alignment": min(judgement.technical_alignment, 30),
        "ai_infra_relevance": min(judgement.ai_infra_relevance, 25),
        "capability_alignment": min(judgement.capability_alignment, 20),
        "role_compatibility": min(judgement.role_compatibility, 15),
        "evidence_quality": 10 if research.get("findings") else 5,
    }
    matches = []
    project_names = {p.get("name", "") for p in profile.get("projects", [])}
    for match in judgement.matches:
        if match.project in project_names:
            row = match.model_dump()
            row["features"] = [feature for feature in row.get("features", [])
                               if feature.lower() not in {"time travel", "led a kubernetes rollout"}]
            matches.append(row)
    score_value = sum(breakdown.values())
    caps = {name: value for name, value in breakdown.items()}
    if not research.get("findings"):
        score_value = min(score_value, 45)
    if not matches:
        score_value = min(score_value, 30)
    return {"score": min(score_value, 100), "breakdown": breakdown, "matches": matches,
            "score_caps": caps, "missing_skills": judgement.missing_skills,
            "rationale": judgement.team_appears_to_need,
            "company_builds": judgement.company_builds,
            "team_appears_to_need": judgement.team_appears_to_need}


def classify(match: dict, item: dict) -> dict:
    if not item.get("title"):
        priority = "NETWORK FIRST"
    elif match["score"] >= 75:
        priority = "HIGH PRIORITY"
    elif match["score"] >= 55:
        priority = "APPLY"
    else:
        priority = "LOW PRIORITY"
    return {"priority": priority, "next_action": "Apply" if priority == "HIGH PRIORITY" else "Network"}


def match_project(gateway, item: dict, facts: dict, profile: dict) -> dict:
    compact_profile = {
        "candidate": profile.get("candidate", {}),
        "skills": profile.get("skills", [])[:20],
        "projects": [{
            "name": project.get("name", ""),
            "stack": project.get("stack", [])[:12],
            "features": project.get("features", [])[:12],
            "limitations": project.get("limitations", ""),
        } for project in profile.get("projects", [])[:8]],
    }
    compact_research = {
        "company_summary": facts.get("company_summary", ""),
        "uses_llms": facts.get("uses_llms", False),
        "stack": facts.get("stack", [])[:20],
        "findings": facts.get("findings", [])[:12],
    }
    judgement = gateway.ask(MatchJudgement,
        "Match only against the supplied verified profile and evidence. Do not invent experience.",
        str({"job": item, "research": compact_research, "profile": compact_profile}))
    return score(judgement, facts, profile)
