import re
from app.schemas import Pitch


def check(draft: Pitch, evidence: str) -> list[str]:
    warnings = []
    for number in re.findall(r"\b\d+(?:\.\d+)?%", draft.email):
        if number not in evidence:
            warnings.append(f"unsupported number: {number}")
    return warnings


def shorten(text: str) -> str:
    text = text.strip()
    return text if len(text) <= 300 else text[:297].rstrip() + "..."


def draft_pitch(gateway, item: dict, match: dict, profile: dict) -> dict:
    result = gateway.ask(Pitch,
        "Write concise, honest outreach. Do not invent numbers or private company problems.",
        str({"job": item, "match": match, "profile": profile}), private=True)
    draft = result.model_dump()
    name = profile.get("candidate", {}).get("name", "")
    if name and "Regards" not in draft["email"]:
        draft["email"] = draft["email"].rstrip() + "\n\nRegards,\n" + name
    return draft
