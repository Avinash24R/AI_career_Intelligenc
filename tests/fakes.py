"""Offline stand-ins. Every company, person and URL here is FICTIONAL."""
import json
import re

from app.config import Settings
from app.fetch import Page

JOB_URL = "https://jobs.example.com/acme/llm-engineer"
BLOG_URL = "https://acme.example.com/blog/llm-costs"
PERSON_URL = "https://linkedin.com/in/fictional-person"
QUOTE = "Our LLM inference bill grew quickly because many customers ask the same questions."
JOB_TEXT = ("LLM Engineer at Acme Example. Apply now. You will build model routing and semantic caching "
            "for our multi-tenant LLM platform using Python and Rust.")
BLOG_TEXT = f"Acme Example engineering blog. {QUOTE} We are looking at caching and routing."


class Response:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body or {}, headers or {}

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def completion(content, cache="miss"):
    return Response(200, {"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 100, "completion_tokens": 50}},
                    {"x-gateway-cache": cache, "x-gateway-model": "fake", "x-gateway-cost-usd": "0.000010"})


def answer_for(system: str, user: str) -> dict:
    """Replies according to which schema the prompt asks for."""
    title = re.search(r'"title":"(\w+)","type":"object"\}$', system.strip())
    name = title.group(1) if title else ""
    if name == "Ping":
        return {"ok": True}
    if name == "JobList":
        return {"jobs": [{"company": "Acme Example", "title": "LLM Engineer", "location": "Remote",
                          "url": JOB_URL},
                         {"company": "Invented Corp", "title": "CTO", "url": "https://fake.example/x"}]}
    if name == "CompanyList":
        return {"companies": []}
    if name == "Research":
        source_id = "S1"
        for block in re.findall(r'\{"source_id": "(S\d+)", "url": "([^"]+)"', user):
            if block[1] == BLOG_URL:
                source_id = block[0]
        return {"company_summary": "Fictional multi-tenant LLM support platform.", "uses_llms": True,
                "stack": ["Python"], "findings": [
                    {"claim": "Inference cost grows with repeated questions", "topic": "cost",
                     "category": "A_public_challenge", "source_id": source_id, "quote": QUOTE},
                    {"claim": "Role asks for model routing and semantic caching", "topic": "model_routing",
                     "category": "B_job_requirement", "source_id": "S1",
                     "quote": "You will build model routing and semantic caching"},
                    {"claim": "They have a secret outage problem", "topic": "reliability",
                     "category": "A_public_challenge", "source_id": "S1",
                     "quote": "we suffer weekly outages in production"}]}
    if name == "MatchJudgement":
        return {"technical_alignment": 25, "ai_infra_relevance": 22, "capability_alignment": 17,
                "role_compatibility": 12, "company_builds": "A multi-tenant LLM support platform",
                "team_appears_to_need": "Lower cost for repeated questions",
                "matches": [{"project": "AI Gateway / CostGate", "features": ["semantic caching",
                             "LLM model routing", "time travel"], "matched_need": "cost",
                             "value_to_demonstrate": "cache and routing demo"}],
                "missing_skills": ["production operations at scale"]}
    if name == "ContactList":
        return {"contacts": [{"name": "Fictional Person", "position": "Engineering Manager",
                              "url": PERSON_URL, "reason": "leads the platform team"}]}
    if name == "Pitch":
        return {"subject": "LLM Engineer: semantic caching and routing work",
                "email": "Hello,\n\nYour engineering blog says repeated customer questions push up your LLM "
                         "inference bill. I'm an AI Engineer with hands-on experience building AI-powered "
                         "backend systems, and I built AI Gateway, a Rust gateway with exact and semantic "
                         "caching and model routing. I would like to show how it decides when a request can "
                         "be answered from cache and when a small model is enough, and hear how your team "
                         "approaches it. Could we set up a short technical discussion or interview?",
                "linkedin_note": "Hello, I read Acme Example's post on LLM costs. I built a Rust LLM gateway "
                                 "with semantic caching and model routing and would value connecting.",
                "linkedin_followup": "Thanks for connecting. My gateway project caches repeated questions per "
                                     "tenant and routes simple ones to a smaller model. Would 20 minutes to "
                                     "compare approaches be useful?"}
    if name == "ResumePlan":
        found = re.search(r'"(\d+)": "Built an LLM gateway', user)
        changes = [{"index": int(found.group(1)), "new_text":
                    "Built an LLM gateway in Rust with semantic caching and model routing."}] if found else []
        return {"replacements": changes, "keywords_added": ["semantic caching"],
                "claims_to_verify": ["Confirm semantic caching is enabled in the deployment you describe."]}
    raise AssertionError(f"unexpected schema {name}")


class FakeSession:
    def __init__(self, script=None):
        self.calls, self.script = [], list(script or [])

    def post(self, url, json=None, headers=None, **_):
        self.calls.append({"url": url, "body": json, "headers": headers})
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if json is None:
            raise AssertionError("FakeSession.post received no JSON body")
        system, user = json["messages"][0]["content"], json["messages"][1]["content"]
        return completion(__import__("json").dumps(answer_for(system, user)))


def job(company, title="LLM Engineer", url=JOB_URL):
    return {"company": company, "title": title, "location": "Remote", "url": url, "via": "Example board",
            "posted": "3 days ago", "description": JOB_TEXT, "apply_links": []}


class FakeSearcher:
    def jobs(self, query, location="", page_token=""):
        return [job("Indeed", "600 Llm Engineer Job Vacancies", "https://in.indeed.com/q"), job("Acme Example")], ""

    def search(self, query, num=8, page=1):
        if "site:linkedin.com/in" in query:
            return [{"title": "Fictional Person - Engineering Manager - Acme Example", "url": PERSON_URL,
                     "snippet": "Engineering Manager at Acme Example"}]
        return [{"title": "LLM Engineer - Acme Example", "url": JOB_URL, "snippet": "Acme Example hiring"},
                {"title": "Acme Example blog: LLM costs", "url": BLOG_URL, "snippet": "Acme Example on cost"}]


def fake_fetch(url):
    if url == JOB_URL:
        return Page(url, 200, JOB_TEXT + " " * 1 + "More about the team. " * 10,
                    {"@type": "JobPosting", "datePosted": "2026-12-01"})
    if url == BLOG_URL:
        return Page(url, 200, BLOG_TEXT + " Background information. " * 10)
    return Page(url, 200, f"Acme Example company page at {url}. " * 10)


def settings(tmp_path, **extra):
    base = dict(gateway_key="test-key-0123456789", search_key="serp-test", data_dir=tmp_path,
                llm_min_interval=0.0, model_fast="small", model_strong="large")
    return Settings(**{**base, **extra})


__all__ = ["json"]
