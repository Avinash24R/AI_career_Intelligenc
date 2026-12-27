import sqlite3
import threading
import time

import pytest
from langchain_core.runnables.config import RunnableConfig
from typing import cast

from langgraph.checkpoint.sqlite import SqliteSaver  # pyright: ignore[reportMissingImports]

from app import review
from app.gateway import BudgetExhausted
from app.graph import Deps, State, build_workflow
from tests import fakes

INPUT = {"location": "Remote", "max_jobs": 3, "max_companies": 0, "results": [], "errors": []}


def run(gateway, profile, **kw):
    deps = Deps(gateway, fakes.FakeSearcher(), profile, fakes.fake_fetch)
    return build_workflow(deps, kw.get("saver")).invoke(cast(State, INPUT), cast(RunnableConfig, kw.get("config")) if kw.get("config") is not None else None)


def test_end_to_end_and_approval(tmp_path, make_gateway, profile):
    gateway, _, _ = make_gateway()
    state = run(gateway, profile)
    row = state["results"][0]
    assert row["item"]["availability"] == "listed_on_page"
    assert row["strategy"]["priority"] == "HIGH PRIORITY"
    assert "time travel" not in row["match"]["matches"][0]["features"]
    assert [f["category"] for f in row["research"]["findings"]] == [
        "A_public_challenge", "B_job_requirement", "C_inferred"]
    assert row["contacts"]["contacts"][0]["name"] == "Fictional Person"
    assert "interview?\n\nRegards,\nAvinash Rout" in row["pitch"]["email"]

    root = tmp_path / "outputs"
    folder = review.save_run(root, "run1", state["results"], state["errors"], gateway.usage)
    company = next(p for p in folder.iterdir() if p.is_dir())
    assert review.status(company) == "draft"
    with pytest.raises(review.ReviewError):
        review.export(company, tmp_path / "approved")
    review.decide(company, "approved")
    assert review.export(company, tmp_path / "approved")
    (company / "email.txt").write_text("changed")
    assert review.status(company) == "edited after approval"
    with pytest.raises(review.ReviewError):
        review.export(company, tmp_path / "approved")


@pytest.mark.parametrize("run_id,slug", [("../../etc", ""), ("run1", "../x"), ("run1", "/etc")])
def test_path_traversal(tmp_path, run_id, slug):
    with pytest.raises(review.ReviewError):
        review.safe_folder(tmp_path, run_id, slug)


def test_resume_after_budget_stop(tmp_path, make_gateway, profile):
    db = sqlite3.connect(tmp_path / "cp.db", check_same_thread=False)
    saver, config = SqliteSaver(db), cast(RunnableConfig, {"configurable": {"thread_id": "t"}})
    gateway, _, _ = make_gateway()
    original = gateway.ask

    def stop_at_match(schema, *a, **k):
        if schema.__name__ == "MatchJudgement":
            raise BudgetExhausted("stop")
        return original(schema, *a, **k)

    gateway.ask = stop_at_match
    with pytest.raises(BudgetExhausted):
        run(gateway, profile, saver=saver, config=config)
    gateway.ask = original
    deps = Deps(gateway, fakes.FakeSearcher(), profile, fakes.fake_fetch)
    state = build_workflow(deps, saver).invoke(None, config)
    assert len(state["results"]) == 1


def test_companies_run_concurrently_within_the_limit(make_gateway, profile, monkeypatch):
    from app.agents import discovery, research
    active, peak, lock = [0], [0], threading.Lock()

    def slow_sources(*a, **k):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        raise RuntimeError("one company failing must not stop the rest")

    monkeypatch.setattr(research, "gather_sources", slow_sources)
    monkeypatch.setattr(discovery, "discover_jobs",
                        lambda *a, **k: [{"company": f"C{i}", "url": f"u{i}", "title": ""} for i in range(6)])
    gateway, _, _ = make_gateway()
    state = run(gateway, profile, config={"max_concurrency": 2})
    assert len(state["errors"]) == 6 and peak[0] == 2


def test_new_only_skips_companies_already_analysed(make_gateway, profile):
    gateway, _, _ = make_gateway()
    run(gateway, profile)
    deps = Deps(gateway, fakes.FakeSearcher(), profile, fakes.fake_fetch, new_only=True)
    assert build_workflow(deps).invoke(cast(State, INPUT))["results"] == []
