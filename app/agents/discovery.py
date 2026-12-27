"""Agent 2 (vacancies, from Google Jobs) and the company-first half of Agent 3."""
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from app.agents.filters import is_aggregator, is_board_name, is_listicle, owns_domain
from app.fetch import FetchError, Page, UnsafeURL, fetch
from app.gateway import Gateway
from app.schemas import CompanyList
from app.search import SearchError, canonical_url
from app.security import normalize_for_match, untrusted
from app.store import company_key

ROLES = ("AI Engineer", "LLM Engineer", "Machine Learning Engineer", "AI Backend Engineer", "Backend Engineer")
COMPANY_QUERIES = (
    "AI software development company {location} official site",
    "AI product startup {location} careers",
    "generative AI chatbot company {location} about us",
    "SaaS company {location} we are building LLM features",
)
MAX_PAGES = 3
CLOSED_MARKERS = ("no longer accepting applications", "position has been filled", "job is no longer available",
                  "this job has expired", "posting is closed", "no longer open")


def _never(_company: str) -> bool:
    return False


def _search_all(searcher: Any, queries: list[str], errors: list, page: int) -> list[dict]:
    rows, seen = [], set()
    for query in queries:
        try:
            for row in searcher.search(query, page=page):
                if row["url"] not in seen:
                    seen.add(row["url"])
                    rows.append(row)
        except SearchError as exc:
            errors.append(f"search: {exc}")
    return rows


def _batches(rows: list, size: int = 14):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def dedupe_jobs(jobs: list[dict]) -> list[dict]:
    seen, unique = set(), []
    for job in jobs:
        keys = {job["url"], normalize_for_match(f'{job["company"]}|{job["title"]}|{job.get("location", "")}')}
        if not keys & seen:
            seen |= keys
            unique.append(job)
    return unique


def discover_jobs(searcher: Any, location: str, limit: int, errors: list,
                  skip=_never, roles=ROLES) -> list[dict]:
    """Vacancies from Google Jobs, one per employer. No model call: the fields are structured.
    `skip(company)` removes companies analysed before, and later pages fill the gap."""
    jobs: list[dict] = []
    taken: set[str] = set()
    tokens = {role: "" for role in roles}
    for _page in range(MAX_PAGES):
        for role in list(tokens):
            try:
                jobs_method = getattr(searcher, "jobs", None)
                if jobs_method is not None:
                    found, token = jobs_method(role, location, tokens[role])
                else:
                    found = searcher.search(f"{role} jobs {location}", num=20)
                    token = ""
            except SearchError as exc:
                errors.append(f"job search: {exc}")
                del tokens[role]
                continue
            if token:
                tokens[role] = token
            else:
                del tokens[role]
            for job in found:
                key = company_key(job["company"])
                if key in taken or is_board_name(job["company"]) or skip(job["company"]):
                    continue
                taken.add(key)
                jobs.append({**job, "source": "google_jobs"})
                if len(jobs) >= limit:
                    return jobs
        if not tokens:
            break
    return jobs


def verify_job(job: dict, fetcher=fetch, today: date | None = None) -> tuple[dict, Page | None]:
    """A search snippet never proves a vacancy is open: look at the page itself."""
    today = today or date.today()
    listed = job.get("description", "")
    job = {**job, "availability": "unverified", "published": job.get("posted", ""), "salary": "",
           "description": listed}
    try:
        page = fetcher(job["url"])
    except (FetchError, UnsafeURL) as exc:
        job["availability_note"] = f"page not fetched: {exc}"
        return job, None
    if page.status in (404, 410):
        job["availability"] = "closed"
        return job, None
    if page.status != 200:
        job["availability_note"] = f"HTTP {page.status}"
        return job, None
    lower = page.text.lower()
    posting = page.job_posting
    job["published"] = str(posting.get("datePosted", ""))[:10] or job["published"]
    job["salary"] = str(posting.get("baseSalary", ""))[:200] if posting.get("baseSalary") else ""
    expires = str(posting.get("validThrough", ""))[:10]
    if any(marker in lower for marker in CLOSED_MARKERS) or (expires and expires < today.isoformat()):
        job["availability"] = "closed"
    elif posting or (job["title"].lower() in lower and "apply" in lower):
        job["availability"] = "listed_on_page"
    job["description"] = listed or page.text[:5000]
    return job, page


def discover_companies(gateway: Gateway, searcher: Any, location: str, limit: int,
                       errors: list, skip=_never) -> list[dict]:
    companies: list[dict] = []
    seen: set[str] = set()
    for page in range(1, MAX_PAGES + 1):
        rows = _search_all(searcher, [q.format(location=location) for q in COMPANY_QUERIES], errors, page)
        # Only pages that can be a company's own site: no job boards, directories or listicles.
        rows = [r for r in rows if not is_aggregator(r["url"]) and not is_listicle(r["title"])]
        by_url = {row["url"]: row for row in rows}
        for batch in _batches(rows[:28]):
            found = gateway.ask(CompanyList, "List operating companies whose OWN website is in these results and "
                                "that build or run AI or LLM software. Exclude articles, directories and job "
                                "boards. Copy url exactly.", untrusted("search_results", batch))
            for lead in found.companies:
                url = canonical_url(lead.url)
                key = company_key(lead.company)
                row = by_url.get(url)
                if not row or key in seen or not owns_domain(lead.company, url) or skip(lead.company):
                    continue
                seen.add(key)
                parts = urlsplit(url)
                companies.append({"company": lead.company, "title": "", "location": location, "url": url,
                                  "website": f"{parts.scheme}://{parts.netloc}/", "snippet": row["snippet"],
                                  "availability": "no_vacancy_found"})
                if len(companies) >= limit:
                    return companies
    return companies
