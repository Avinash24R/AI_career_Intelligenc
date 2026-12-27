from datetime import date

from app.agents import discovery, matching, pitch, research
from app.agents.contacts import find_contacts
from app.fetch import FetchError, Page
from app.schemas import Finding, MatchJudgement, Pitch, ProjectMatch, Source
from tests import fakes


def finding(**kw):
    base = dict(claim="c", topic="cost", category="A_public_challenge", source_id="S1", quote=fakes.QUOTE)
    return Finding(**{**base, **kw})


def source(text=fakes.BLOG_TEXT, **kw):
    return Source(id="S1", url="https://acme.example.com/blog", text=text, **kw)


def test_hallucinated_quote_is_downgraded():
    out = research.ground([finding(quote="we lose millions every single month")], [source()])[0]
    assert out["category"] == "C_inferred" and not out["quote_verified"]


def test_unknown_source_and_injected_source():
    assert research.ground([finding(source_id="S9")], [source()])[0]["category"] == "D_insufficient"
    assert not research.ground([finding()], [source(suspicious=True)])[0]["quote_verified"]


def test_job_requirement_needs_a_job_source():
    out = research.ground([finding(category="B_job_requirement")], [source()])[0]
    assert out["category"] == "C_inferred"


def judgement(**kw):
    base = dict(technical_alignment=30, ai_infra_relevance=25, capability_alignment=20, role_compatibility=15,
                matches=[ProjectMatch(project="AI Gateway / CostGate", features=["semantic caching"])])
    return MatchJudgement(**{**base, **kw})


def test_the_word_ai_alone_cannot_score_high(profile):
    result = matching.score(judgement(), {"findings": [], "uses_llms": True}, profile)
    assert result["score"] <= 45
    assert matching.classify(result, {"title": "x"})["priority"] == "LOW PRIORITY"


def test_invented_projects_are_dropped(profile):
    bad = judgement(matches=[ProjectMatch(project="Quantum Mesh", features=["x"])], technical_alignment=999)
    result = matching.score(bad, {"findings": [], "uses_llms": True}, profile)
    assert not result["matches"] and result["score"] <= 30
    assert result["breakdown"]["technical_alignment"] == 30


def test_no_vacancy_means_network_first():
    match = {"score": 80, "breakdown": {"evidence_quality": 8}}
    assert matching.classify(match, {"title": ""})["priority"] == "NETWORK FIRST"
    assert matching.classify(match, {"title": "LLM Engineer"})["priority"] == "HIGH PRIORITY"


def test_duplicate_jobs():
    job = {"company": "Acme", "title": "LLM Engineer", "location": "Remote", "url": "https://a/1"}
    assert len(discovery.dedupe_jobs([job, dict(job), {**job, "url": "https://b/2"}])) == 1


def test_fake_company_is_rejected(make_gateway):
    gateway, _, _ = make_gateway()
    jobs = discovery.discover_jobs(gateway, fakes.FakeSearcher(), "Remote", 5, [])
    assert [j["company"] for j in jobs] == ["Acme Example"]


def test_snippet_never_proves_open():
    def broken(url):
        raise FetchError("boom")

    job = {"url": "https://a.example", "title": "LLM Engineer"}
    assert discovery.verify_job(job, broken)[0]["availability"] == "unverified"
    gone = discovery.verify_job(job, lambda u: Page(u, 404))[0]
    assert gone["availability"] == "closed"
    old = Page("u", 200, "LLM Engineer apply", {"validThrough": "2025-01-01"})
    assert discovery.verify_job(job, lambda u: old, date(2026, 6, 1))[0]["availability"] == "closed"


def test_contacts_need_real_profile_urls(make_gateway):
    gateway, _, _ = make_gateway()

    class Empty:
        def search(self, *a, **k):
            return []

    result = find_contacts(gateway, Empty(), "Acme Example", [])
    assert result["contacts"] == [] and "manually" in result["note"]
    found = find_contacts(gateway, fakes.FakeSearcher(), "Acme Example", [])
    assert found["contacts"][0]["url"] == fakes.PERSON_URL


def test_pitch_flags_unsupported_numbers():
    draft = Pitch(subject="s", email="I cut costs by 70%", linkedin_note="x" * 400, linkedin_followup="f")
    warnings = pitch.check(draft, "no figures")
    assert any("70%" in w for w in warnings)
    assert len(pitch.shorten("word " * 100)) <= 300
