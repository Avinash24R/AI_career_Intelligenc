# Audit of the original project (commit 5f619cb)

Line numbers refer to the original files.

## A. Confirmed defects and performance problems

### A1. Cannot work through AI Gateway (blocker)
- Where: `app/llm.py:14-22`
- Existing: OpenAI SDK with `response_format={"type": "json_object"}`
- Problem: the gateway's request type has `deny_unknown_fields`; this returns HTTP 400 (reproduced)
- Fix / replacement: `app/gateway.py`
  ```python
  body = {"model": model, "messages": messages, "temperature": 0.2, "max_tokens": n}
  result = schema.model_validate(extract_json(reply))   # JSON enforced on our side
  ```
- Benefit: all traffic gets the gateway's auth, budget, cache and cost records
- Verify: `test_request_only_uses_fields_the_gateway_accepts`, `python -m app.main doctor`

### A2. Sequential processing, one slow company blocks all
- Where: `app/graph.py:31-43`
- Existing: a `for` loop doing research, match and outreach per job
- Problem: run time grows linearly; a crash loses every finished company
- Fix: `[Send("analyse", {"item": i}) for i in items]` with `max_concurrency` and `SqliteSaver`
- Benefit: bounded parallelism and resume. Provider rate limits can still dominate run time
- Verify: `test_companies_run_concurrently_within_the_limit`, `test_resume_after_budget_stop`

### A3. A model call whose result is never used
- Where: `app/graph.py:19-20`, `app/agents.py:49-50`
- Existing: `profile_agent` asks a model to analyse an already structured profile
- Problem: `profile_analysis` is never read
- Fix: `brief(profile)` in code, no call
- Benefit: one fewer call per run, and no chance of inflated skills
- Verify: no profile schema appears in the audit log

### A4. Different vacancies are merged
- Where: `app/agents.py:61`
- Existing: `row["url"].split("?")[0].lower()`
- Problem: `?gh_jid=1` and `?gh_jid=2` become one job
- Fix: `canonical_url()` removes only tracking parameters
- Verify: `test_tracking_removed_but_job_id_kept`

### A5. Unchecked model output
- Where: `app/agents.py:69-71`, `app/main.py:33`
- Existing: returned JSON is used as is
- Problem: invented companies/URLs reach the report; a text `fit_score` breaks `max()`
- Fix: Pydantic schemas, URL and employer cross-check, clamped integer scores
- Verify: `test_fake_company_is_rejected`, `test_invented_projects_are_dropped`

### A6. Research relies on search snippets only; vacancies never checked
- Where: `app/agents.py:73-87`, `app/search.py:21-29`
- Problem: claims cannot be traced to page text; closed jobs look open
- Fix: `fetch()`, `verify_job()`, quote checking in `ground()`
- Verify: `test_hallucinated_quote_is_downgraded`, `test_snippet_never_proves_open`

### A7. No cache, retry policy, usage tracking or logs
- Where: `app/search.py:7-19`, `app/llm.py:5-13` (new client per call)
- Problem: repeat runs pay again; one transient error drops a company; SDK default timeout is very long
- Fix: SQLite cache, bounded backoff with `Retry-After`, timeouts, JSON logs, token budget
- Verify: `tests/test_gateway.py`, `test_search_retries_filters_and_caches`

### A8. Drafts written for poor matches
- Where: `app/graph.py:35`
- Fix: contacts and pitch only for APPLY, HIGH PRIORITY and NETWORK FIRST

### A9. Resume formatting lost
- Where: `app/resume.py:24-31`
- Existing: all text goes into the first run
- Problem: a bold "Skills:" label makes the whole paragraph bold
- Fix: keep unchanged leading runs; skip hyperlinks, fields and headings
- Verify: `test_bold_label_and_style_survive`

### A10. `pytest` fails on a fresh checkout
- Where: `tests/test_resume.py:2` (`ModuleNotFoundError: app`)
- Fix: `pythonpath = ["."]` in `pyproject.toml`

## B. Security: confirmed

| Sev. | Where | Attack / failure | Impact | Fix | Regression test |
|---|---|---|---|---|---|
| High | `search.py:19` with `graph.py:27,43`, `report.py:7`, `main.py:48` | any SerpAPI HTTP error message contains the full URL including `api_key` (reproduced); it is printed and saved in `report.json` | key theft if logs or reports are shared | status code only, plus log redaction | `test_search_key_not_leaked_in_errors` |
| Medium | `resume.py:40` | every paragraph, including email and phone, is sent to the model provider | personal data disclosure | contact lines excluded and patterns redacted | `test_only_supported_content_changes` |
| Medium | `agents.py:11-47, 85` | a web page tells the model to change its output; only one of five prompts warns against it, and nothing validates the result | false claims or links in drafts | wrapping, schemas, quote and URL checks, human approval | `test_injection_is_wrapped_and_defanged`, grounding tests |
| Low | `report.py:20-21` | web text is written as raw Markdown | tracking images or misleading links in the report | escaping | `test_markdown_from_web_is_inert` |

## C. Theoretical risks handled in the new code
The original fetched no pages, so it had no SSRF. The new fetcher adds that surface and guards it
(`test_ssrf_blocked`, redirect and pinning tests). Path traversal through run ids is blocked
(`test_path_traversal`). The original had no SQL, shell execution, server, CORS or authentication.

## D. Hardening and remaining risk
- Files are written owner-only; `var/` is not encrypted. Protect the VM and its backups.
- Injection filtering is pattern based and can be bypassed. Read drafts before using them.
- A verified quote proves the text is on the page, not that the page is true or about the right company.
- The resume claim check uses a fixed technology list; it cannot catch every exaggeration.
- Pin dependency versions (`pip freeze`) once it works on your VM.
- The gateway stores usage rows, and batch content, in its own database. This app does not use batches.

## Project claims checked against your repositories
- **AI Gateway:** routing, exact and semantic caching, rate limits, budgets, tenant-keyed cache,
  single-flight, cost records, Prometheus metrics, Groq and Ollama are in the code. Semantic caching is
  not available with Groq (no embeddings). The 69.6% figure came from a mock model; do not quote it.
- **Dossier Copilot:** cited answers and number checks exist; its README says no real model was measured
  when that section was written and the corpus is fictional.
- **AI Document Pipeline:** summarization is commented out (`app/tasks/pdf_task.py`:
  `summary = text`). Do not claim LLM summarization until you re-enable it. The profile now says so.
- **OPTIBIDS:** not inspected; confirm your own contribution before claiming it.

## Performance
No before/after benchmark: the original cannot call the gateway, and no real provider or search key was
available. Calls per company are now 2, or 4 for companies worth pitching (contacts and pitch added),
against 3 before, plus batched discovery and optional resume calls.

## Verification results
60 tests pass; `ruff` clean; `bandit` no findings (three reviewed `nosec` lines); `pip-audit` no known
vulnerabilities at the time of the run. An end-to-end run went through a locally built AI Gateway with real
PostgreSQL and Redis; the model server, search and web pages were scripted. Not tested: a real LLM, live
SerpAPI, live websites, Docker Compose, systemd, your VM and your resume.

## Fixes of 27 December 2026

Found in the outputs of the previous code:

| Symptom | Cause | Fix |
|---|---|---|
| "Indeed / 600 LLM Engineer Job Vacancies" treated as a job | jobs extracted by a model from web results | Google Jobs structured listings, board names rejected |
| Company picked from a listicle | no check that the page is the company's own | own-domain, aggregator and listicle checks |
| Unrelated pages (another "BM…" firm) used as evidence | no name or domain filter | only the company's site or pages naming it |
| Email thanked for an application never sent | prompt did not say there was no vacancy | explicit instruction, code check, one rewrite |
| Wrong LinkedIn address | model guessed it | model links removed, signature from the profile |
| Companies repeated | skipping was opt-in and expired | permanent list, on by default |
| Résumé claims check printed a placeholder string | `"plan.claims_to_verify"` returned literally | real list, unsupported claims rejected |

Not tested: live SearchAPI, a public search engine in the agent browser, a visible browser window,
a real model. Tests use stand-ins; the browser was tested against a local page.
