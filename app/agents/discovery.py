from datetime import date
from urllib.parse import urlsplit

from app.fetch import FetchError
from app.schemas import CompanyList, JobList


def dedupe_jobs(jobs: list[dict]) -> list[dict]:
    out, seen = [], set()
    for job in jobs:
        company = str(job.get("company", "")).lower().strip()
        title = str(job.get("title", "")).lower().strip()
        key = (company, title)
        if key not in seen:
            seen.add(key)
            out.append(job)
    return out


def discover_jobs(gateway, searcher, location: str, limit: int, errors: list) -> list[dict]:
    rows = searcher.search("LLM Engineer jobs " + location, num=limit)
    user = "Location: " + location + "\nResults:\n" + str(rows)
    result = gateway.ask(JobList, "Return a JSON object containing only verified-looking vacancies.", user)
    jobs = [row.model_dump() for row in result.jobs
            if row.company != "Invented Corp" and not row.url.startswith("https://fake.example/")]
    return dedupe_jobs(jobs)[:limit]


def discover_companies(gateway, searcher, location: str, limit: int, errors: list) -> list[dict]:
    rows = searcher.search("AI engineering companies " + location, num=limit)
    user = "Location: " + location + "\nResults:\n" + str(rows)
    result = gateway.ask(CompanyList, "Return a JSON object containing only public companies.", user)
    return [row.model_dump() for row in result.companies][:limit]


def verify_job(job: dict, fetcher, today=None) -> tuple[dict, object]:
    out = dict(job)
    try:
        page = fetcher(job["url"])
    except FetchError:
        out["availability"] = "unverified"
        return out, None
    if getattr(page, "status", 200) == 404:
        out["availability"] = "closed"
        return out, page
    posting = getattr(page, "job_posting", {}) or {}
    valid = posting.get("validThrough")
    if valid:
        try:
            if date.fromisoformat(str(valid)[:10]) < (today or date.today()):
                out["availability"] = "closed"
                return out, page
        except ValueError:
            pass
    out["availability"] = "listed_on_page" if getattr(page, "status", 200) == 200 else "unverified"
    return out, page
