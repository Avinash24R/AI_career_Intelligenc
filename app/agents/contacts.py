"""Agent 6: public professional contacts, only as they appear in search results."""
import re
from typing import Any

from app.gateway import Gateway
from app.schemas import ContactList
from app.search import SearchError, canonical_url
from app.security import normalize_for_match, untrusted

TITLES = '("CTO" OR "VP Engineering" OR "Head of AI" OR "Engineering Manager" OR "Founder" OR "Technical Recruiter")'
_PROFILE = re.compile(r"https://([a-z]{2,3}\.)?linkedin\.com/in/[^/]+/?$", re.I)
MANUAL = ("No verified contact found. Search LinkedIn manually for '{c}' with the titles "
          "Engineering Manager, Head of AI or CTO.")


def find_contacts(gateway: Gateway, searcher: Any, company: str, errors: list) -> dict:
    try:
        rows = searcher.search(f'site:linkedin.com/in "{company}" {TITLES}', num=10)
    except SearchError as exc:
        errors.append(f"{company}: {exc}")
        rows = []
    name = normalize_for_match(company)
    rows = [r for r in rows
            if _PROFILE.match(r["url"]) and name in normalize_for_match(f'{r["title"]} {r["snippet"]}')]
    verified = []
    if rows:
        found = gateway.ask(ContactList, "Pick people who currently appear to work at the company in a role "
                            "relevant to engineering hiring. Copy name and url exactly. Skip former employees.",
                            f"Company: {company}\n{untrusted('search_results', rows)}")
        by_url = {r["url"]: r for r in rows}
        for person in found.contacts:
            row = by_url.get(canonical_url(person.url))
            if row and normalize_for_match(person.name) in normalize_for_match(f'{row["title"]} {row["snippet"]}'):
                verified.append({**person.model_dump(), "url": row["url"],
                                 "check": "Confirm on the profile that the role is current."})
    return {"contacts": verified[:4], "note": "" if verified else MANUAL.format(c=company)}
