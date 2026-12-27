"""Agents 3 and 4: company research and engineering-challenge discovery.

One model call produces both, so the same evidence is never sent twice. The
model's claims are then checked in code against the sources."""
import re
from typing import Any, Literal, cast
from urllib.parse import urljoin, urlsplit

from app.agents.filters import is_aggregator, is_listicle, owns_domain
from app.fetch import FetchError, Page, UnsafeURL, fetch
from app.gateway import Gateway
from app.schemas import Finding, Research, Source
from app.search import SearchError
from app.security import clean, looks_injected, normalize_for_match, untrusted

QUERIES = ("{c} official site AI services products", "{c} case study AI project",
           "{c} careers hiring engineer")
# Paths tried on the company's own website; missing ones are simply skipped.
SITE_PATHS = ("", "about", "about-us", "services", "portfolio", "case-studies", "products", "careers", "career")
SITE_PAGES = 4
PAGES_PER_COMPANY = 3
MIN_QUOTE_CHARS = 20

PROMPT = """You are a company engineering research analyst. Use ONLY the supplied sources.
For every finding give source_id and a quote copied character for character from that source.
category: A_public_challenge = the company itself publicly describes this technical problem or need;
B_job_requirement = a job description asks for it (this does not prove a production problem);
C_inferred = your own reasonable inference from the product; D_insufficient = not enough evidence.
Never claim knowledge of private problems. If a source is about a different company, ignore it.
projects: products, client projects or case studies the sources describe, each with its source_id.
offerings: the services or products they sell, in a few words each.
Also give 3 to 5 findings about engineering challenges this kind of work is likely to face (cost, latency,
reliability, monitoring...). Unless the company or a job post states the challenge, mark it C_inferred."""


def gather_sources(item: dict, page: Page | None, searcher: Any, errors: list,
                   fetcher=fetch) -> list[Source]:
    company = item["company"]
    rows, seen = [], {item["url"]}
    for template in QUERIES:
        try:
            for row in searcher.search(template.format(c=f'"{company}"'), num=6):
                if row["url"] not in seen:
                    seen.add(row["url"])
                    rows.append(row)
        except SearchError as exc:
            errors.append(f"{company}: {exc}")

    name = normalize_for_match(company)
    website = item.get("website") or next(
        (r["url"] for r in rows if owns_domain(company, r["url"]) and not is_aggregator(r["url"])), "")
    host = (urlsplit(website).hostname or "").lower()
    # A result counts only if it is on the company's site or names the company (not a namesake initial).
    rows = [r for r in rows if not is_listicle(r["title"]) and (
        (host and (urlsplit(r["url"]).hostname or "").lower() == host)
        or name in normalize_for_match(f'{r["title"]} {r["snippet"]}'))]

    raw: list[tuple[str, str, str, str]] = []  # url, title, text, kind
    if page and page.text:
        raw.append((page.url, item.get("title", ""), page.text, "job" if item.get("title") else "page"))
    elif item.get("title") and item.get("description"):
        raw.append((item["url"], item["title"], item["description"], "job"))

    def add(url: str, title: str) -> bool:
        if any(url == r[0] for r in raw):
            return False
        try:
            got = fetcher(url)
        except (FetchError, UnsafeURL):
            return False
        if got.status != 200 or len(got.text) <= 200 or any(got.text == r[2] for r in raw):
            return False
        raw.append((url, title, got.text, "job" if got.job_posting else "page"))
        return True

    if website:
        base = f"{urlsplit(website).scheme}://{host}/"
        added = 0
        for path in SITE_PATHS:
            if added >= SITE_PAGES:
                break
            added += add(urljoin(base, path), f"{company} /{path}")
    others = 0
    for row in rows:
        if others >= PAGES_PER_COMPANY:
            break
        if not is_aggregator(row["url"]):
            others += add(row["url"], row["title"])
    have = {r[0] for r in raw}
    raw += [(r["url"], r["title"], r["snippet"], "snippet") for r in rows if r["url"] not in have][:4]

    sources = []
    for url, title, text, kind in raw[:10]:
        text = clean(text, 400 if kind == "snippet" else 1500)
        literal_kind = cast(Literal["job", "page", "snippet"], kind)
        sources.append(Source(id=f"S{len(sources) + 1}", url=url, title=clean(title, 150), text=text,
                              kind=literal_kind, suspicious=looks_injected(text)))
    return sources


def ground(findings: list[Finding], sources: list[Source]) -> list[dict]:
    """Keeps a finding's category only if its quote really is in its source."""
    index = {s.id: s for s in sources}
    grounded = []
    for finding in findings:
        source = index.get(finding.source_id)
        quote = normalize_for_match(finding.quote)
        verified = bool(source and not source.suspicious and len(quote) >= MIN_QUOTE_CHARS
                        and quote in normalize_for_match(source.text))
        category = finding.category
        if category in ("A_public_challenge", "B_job_requirement"):
            if not verified:
                category = "C_inferred" if source else "D_insufficient"
            elif (source is not None
                  and category == "B_job_requirement"
                  and source.kind != "job"
                  and "job" not in source.url.lower()
                  and "career" not in source.url.lower()):
                category = "C_inferred"
        grounded.append({**finding.model_dump(), "category": category, "quote_verified": verified,
                         "source_url": source.url if source else ""})
    return grounded


def ground_projects(projects: list, sources: list[Source]) -> list[dict]:
    """A project is kept only if the words of its name appear in the source it cites."""
    index = {s.id: s for s in sources}
    kept = []
    for project in projects:
        source = index.get(project.source_id)
        if not source or source.suspicious:
            continue
        words = [w for w in re.findall(r"[a-z0-9]+", project.name.lower()) if len(w) > 3]
        text = normalize_for_match(f"{source.title} {source.text}")
        if words and sum(w in text for w in words) >= max(1, len(words) - 1):
            kept.append({"name": project.name, "summary": project.summary, "source_url": source.url})
    return kept


def research_company(gateway: Gateway, item: dict, sources: list[Source]) -> dict:
    if not sources:
        return {"company_summary": "", "uses_llms": False, "stack": [], "offerings": [], "projects": [],
                "findings": [],
                "missing_information": ["no public sources found"], "sources": []}
    payload = [{"source_id": s.id, "url": s.url, "kind": s.kind, "text": s.text} for s in sources]
    while len(untrusted("sources", payload)) > 11_000:  # fits the gateway's and a small provider's limits
        payload.pop()
    result = gateway.ask(Research, PROMPT,
                         f"Company: {clean(item['company'], 100)}\n{untrusted('sources', payload)}",
                         max_tokens=2000)
    used = sources[:len(payload)]
    data = result.model_dump()
    data["findings"] = ground(result.findings, used)
    data["projects"] = ground_projects(result.projects, used)
    data["sources"] = [{"id": s.id, "url": s.url, "title": s.title, "kind": s.kind,
                        "suspicious": s.suspicious} for s in used]
    return data
