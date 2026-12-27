"""Agent 7: outreach drafts. Code checks length and unsupported numbers."""
import json
import re
from typing import cast

from app.agents.candidate import brief
from app.gateway import Gateway
from app.schemas import Pitch
from app.security import untrusted

PROMPT = """Write the email the way a real student engineer would write to a small team: plain everyday words,
short sentences, contractions, warm and direct. 110 to 170 words in 3 or 4 short paragraphs.
1) Say something specific you learned about what they build (from the facts).
2) Say you built an AI gateway and what it does for a team: it sits between their apps and the model, shows
   token usage and estimated cost per client, sets daily token budgets and rate limits, caches repeated
   questions, and can send simple requests to a smaller model. Mention only what is in the candidate profile.
3) Say honestly where it could help them. If the need is inferred, write "I'd guess" or "I imagine".
4) Ask for a 20 minute chat or a chance to show a demo.
No buzzwords, no flattery, no "I hope this email finds you well", no performance numbers, no claims about
private problems, no links, no signature. Never imply formal employment. linkedin_note: under 280 characters.
linkedin_followup is sent after they accept the connection; it follows up on nothing else."""

NO_VACANCY = ("\nThere is NO known vacancy for this candidate. Do not mention a role, position, opening or "
              "application, and do not say the candidate applied.")

BANNED = ("senior", "years of professional", "worked at", "in production at")
STIFF = ("hope this email finds you", "leverage", "synergy", "cutting-edge", "thrilled", "esteemed",
         "passionate about", "delve", "seamless", "revolutionize", "dear sir")
_APPLIED = re.compile(r"(?i)\b(my application|i(?:'ve| have)? applied|the (?:open )?(?:position|vacancy|opening)"
                      r"|role at|position at|application (?:for|to))\b")
_LINK = re.compile(r"\(?\b(?:https?://|www\.|linkedin\.com|github\.com)\S*|[\w.+-]+@[\w-]+\.[\w.]+")


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?%?", text))


def check(pitch: Pitch, allowed_text: str, has_vacancy: bool = True) -> list[str]:
    body = f"{pitch.subject} {pitch.email} {pitch.linkedin_note} {pitch.linkedin_followup}"
    warnings = []
    body_claims = re.sub(r"\d+[- ]?(minutes?|mins?)\b", "", body)  # meeting lengths are not claims
    extra = sorted(numbers(body_claims) - numbers(allowed_text))
    if extra:
        warnings.append(f"numbers not found in your profile or the evidence: {', '.join(extra)}")
    warnings += [f"contains the phrase '{p}': check it is true" for p in BANNED if p in body.lower()]
    warnings += [f"sounds stiff: '{p}'" for p in STIFF if p in body.lower()]
    if not has_vacancy and _APPLIED.search(body):
        warnings.append("mentions a role or application, but no vacancy was found")
    if len(pitch.linkedin_note) > 300:
        warnings.append("connection note was over 300 characters and was shortened")
    return warnings


def shorten(text: str, limit: int = 300) -> str:
    if len(text) <= limit:
        return text
    return text[:limit - 1].rsplit(" ", 1)[0] + "\u2026"


def strip_links(text: str) -> str:
    """Links come only from your profile: a model can guess a wrong profile address."""
    return re.sub(r"[ \t]{2,}", " ", _LINK.sub("", text)).strip()


def signature(profile: dict, match: dict) -> str:
    candidate = profile["candidate"]
    links = candidate.get("links", {})
    repo = next((p.get("url", "") for p in profile["projects"] if p["name"].startswith("AI Gateway")), "")
    lines = ["Thanks,", candidate["name"]]
    lines += [f"{label}: {url}" for label, url in (("LinkedIn", links.get("linkedin")), ("AI Gateway", repo),
                                                   ("GitHub", links.get("github"))) if url]
    return "\n\n" + "\n".join(lines)


def draft_pitch(gateway: Gateway, item: dict, match: dict, profile: dict) -> dict:
    facts = {"company": item["company"], "role": item.get("title", ""),
             "company_builds": match["company_builds"], "need": match["team_appears_to_need"],
             "evidence": match["evidence"], "matches": match["matches"]}
    candidate = brief(profile)
    user = f"Candidate (trusted):\n{json.dumps(candidate)}\n{untrusted('company_facts', facts)}"
    has_vacancy = bool(item.get("title"))
    prompt = PROMPT if has_vacancy else PROMPT + NO_VACANCY
    allowed = json.dumps(candidate) + json.dumps(facts)
    pitch = gateway.ask(Pitch, prompt, user, tier="strong", private=True, max_tokens=1600)
    warnings = check(pitch, allowed, has_vacancy)
    if warnings:  # one rewrite with the problems named, then the human decides
        pitch = gateway.ask(Pitch, prompt, f"{user}\nRewrite. Fix these problems: {'; '.join(warnings)}",
                            tier="strong", private=True, max_tokens=1600)
        warnings = check(pitch, allowed, has_vacancy)
    data: dict[str, object] = {k: strip_links(v) for k, v in pitch.model_dump().items()}
    data["linkedin_note"] = shorten(cast(str, data["linkedin_note"]))
    data["email"] = cast(str, data["email"]) + signature(profile, match)
    data["warnings"] = warnings
    return data
