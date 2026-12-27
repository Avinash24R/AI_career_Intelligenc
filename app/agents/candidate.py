"""Agent 1: candidate profile. Deterministic on purpose: the facts are already
structured in data/profile.json, so no model call can inflate them."""
import json
from pathlib import Path


class ProfileError(ValueError):
    pass


def load_profile(path: str | Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProfileError(f"cannot read profile: {exc}") from exc
    if not data.get("candidate", {}).get("name") or not data.get("projects") or not data.get("skills"):
        raise ProfileError("profile needs candidate.name, skills and projects")
    return data


def brief(profile: dict) -> dict:
    """What the model is allowed to see: no links, address, grades or salary."""
    who = profile["candidate"]
    return {
        "headline": who.get("headline", ""),
        "experience_note": who.get("experience_summary", ""),
        "preferred_roles": who.get("constraints", {}).get("preferred_roles", []),
        "locations": who.get("location_preferences", []),
        "skills": profile["skills"],
        "projects": [{k: p.get(k) for k in ("name", "stack", "features", "kind", "limitations", "metrics_note")
                      if p.get(k)} for p in profile["projects"]],
    }
