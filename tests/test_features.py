import pytest

from app.agents import discovery
from app.agents.filters import is_aggregator, is_listicle, owns_domain
from app.agents.pitch import check, strip_links
from app.agents.research import ground_projects
from app.browser import allowed, unwrap
from app.main import import_earlier_runs
from app.schemas import CompanyProject, Pitch, Source
from app.store import Store, company_key
from tests.fakes import Response
from tests.test_security import searcher


def test_job_boards_and_listicles_are_recognised():
    assert is_aggregator("https://in.indeed.com/q-llm-jobs.html") and is_aggregator("https://www.naukri.com/x")
    assert is_listicle("Top 10 AI Companies in Ahmedabad") and is_listicle("600 LLM Engineer Job Vacancies")
    assert not is_listicle("Acme | AI Software Development Company")
    assert owns_domain("BMV System Integration", "https://systemintegration.in/about")
    assert not owns_domain("BMV System Integration", "https://www.bmwiventures.com/news")


def test_company_names_match_across_suffixes(tmp_path):
    assert company_key("BMV System Integration Pvt. Ltd.") == company_key("bmv system integration")
    store = Store(tmp_path)
    store.mark_seen("Acme Technologies Pvt Ltd")
    assert Store(tmp_path).is_seen("ACME")  # survives a restart
    assert store.forget("acme") and not store.is_seen("Acme")


def test_old_outputs_count_as_seen_until_forgotten(tmp_path):
    folder = tmp_path / "outputs" / "run1" / "acme-1"
    folder.mkdir(parents=True)
    (folder / "job.json").write_text('{"company": "Acme"}')
    store = Store(tmp_path)
    import_earlier_runs(store, tmp_path / "outputs")
    assert store.is_seen("Acme")
    store.forget("Acme")
    import_earlier_runs(store, tmp_path / "outputs")
    assert not store.is_seen("Acme")


def test_google_jobs_fields_are_read(tmp_path):
    body = {"jobs": [{"title": "AI Engineer", "company_name": "Acme", "location": "Ahmedabad",
                      "description": "Build things", "detected_extensions": {"posted_at": "2 days ago"},
                      "apply_links": [{"source": "Acme", "link": "https://acme.example.com/careers/1"}]},
                     {"title": "No link", "company_name": "Other"}],
            "pagination": {"next_page_token": "abc"}}
    s = searcher(tmp_path, [Response(200, body)])
    jobs, token = s.jobs("AI Engineer", "India")
    assert token == "abc" and [j["company"] for j in jobs] == ["Acme"]
    assert jobs[0]["url"] == "https://acme.example.com/careers/1"


def test_google_redirect_links_are_dropped(tmp_path):
    body = {"organic_results": [{"link": "https://www.google.com/goto?url=xyz"}, {"link": "https://a.example/"}]}
    assert [r["url"] for r in searcher(tmp_path, [Response(200, body)]).search("q")] == ["https://a.example/"]


def test_later_pages_fill_the_gap_left_by_seen_companies():
    class Paged:
        def jobs(self, query, location="", page_token=""):
            company = "Second" if page_token else "First"
            return ([{"company": company, "title": "AI Engineer", "url": f"https://{company}.example",
                      "description": ""}], "" if page_token else "next")

    found = discovery.discover_jobs(Paged(), "India", 1, [], skip=lambda c: c == "First", roles=("AI Engineer",))
    assert [j["company"] for j in found] == ["Second"]


def test_projects_must_appear_in_their_source():
    sources = [Source(id="S1", url="https://a.example", text="We built a customer support chatbot with n8n.")]
    projects = [CompanyProject(name="Customer Support Chatbot", source_id="S1"),
                CompanyProject(name="Self Driving Tractor", source_id="S1")]
    assert [p["name"] for p in ground_projects(projects, sources)] == ["Customer Support Chatbot"]


def test_no_invented_application_or_links():
    draft = Pitch(subject="Hi", email="Following up on my application.", linkedin_note="Hi",
                  linkedin_followup="About the position at Acme")
    assert any("no vacancy" in w for w in check(draft, "", has_vacancy=False))
    assert "linkedin.com" not in strip_links("Find me at https://linkedin.com/in/wrong-person")


@pytest.mark.parametrize("url,method", [("http://127.0.0.1/", "GET"), ("http://169.254.169.254/latest", "GET"),
                                        ("file:///etc/passwd", "GET"), ("https://www.linkedin.com/in/x", "GET"),
                                        ("https://8.8.8.8/", "POST")])
def test_browser_blocks_private_addresses_and_writes(url, method):
    assert not allowed(url, method)


def test_browser_allows_public_reads_and_unwraps_results():
    assert allowed("https://8.8.8.8/", "GET")
    assert unwrap("https://duckduckgo.com/l/?uddg=https%3A%2F%2Fa.example%2F") == "https://a.example/"


def test_company_discovery_skips_listicles_and_seen(make_gateway):
    class Web:
        def search(self, query, num=8, page=1):
            return [{"title": "Top 10 AI companies", "url": "https://list.example.org/", "snippet": "Beta"},
                    {"title": "Acme Example | AI software", "url": "https://acme.example.com/", "snippet": ""},
                    {"title": "Beta Robotics | AI software", "url": "https://betarobotics.example/", "snippet": ""}]

    gateway, _, _ = make_gateway()
    leads = [("Listed Elsewhere", "https://list.example.org/"), ("Acme Example", "https://acme.example.com/"),
             ("Beta Robotics", "https://betarobotics.example/")]
    gateway.ask = lambda schema, *a, **k: schema(companies=[{"company": c, "url": u} for c, u in leads])
    found = discovery.discover_companies(gateway, Web(), "India", 5, [], skip=lambda c: c == "Acme Example")
    assert [c["company"] for c in found] == ["Beta Robotics"]
