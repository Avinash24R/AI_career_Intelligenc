# Architecture

## Agent responsibilities

| # | Agent | Code | Model tier | Guard in code |
|---|---|---|---|---|
| 1 | Candidate profile | `agents/candidate.py` | none | facts come only from `profile.json`; no links, grades or salary go to the model |
| 2 | Job discovery | `agents/discovery.py` | fast | URL must be from search, employer named in that result; vacancy page checked |
| 3 | Company discovery and research | `discovery.py`, `research.py` | fast | company named in the result; sources carry URLs |
| 4 | Challenge discovery | `research.py` (same call as 3) | fast | verbatim quote required for categories A and B |
| 5 | Matching | `agents/matching.py` | strong | invented projects/features dropped; score caps |
| 6 | Contacts | `agents/contacts.py` | fast | only `linkedin.com/in` URLs returned by search |
| 7 | Pitch | `agents/pitch.py` | strong | unsupported numbers flagged; note at most 300 characters |
| 8 | Resume | `agents/resume.py` | strong | new numbers/technologies/claims rejected; contact lines never sent |
| 9 | Strategy | `matching.classify` | none | fixed rules |

Agents 3 and 4 share one call so the same evidence is not sent twice.

## Score
Technical 30, AI infrastructure 25, capability 20, role 15, evidence 10. The first four are proposed by
the model and clamped; evidence is computed from verified quotes. Caps: no verified need 45; unrelated
needs 55; no LLM use 35; no matched feature 30. The score is a heuristic, not a hiring probability.

## Data and state
`var/career.db` (search cache 24 h, model cache 7 days, audit log of calls and decisions),
`var/checkpoints.db` (LangGraph), `var/outputs/<run_id>/<company>/` (drafts), `var/approved/`.
Pitch and resume replies are not cached.

## Trust boundary
Search results, pages, job posts are untrusted. The model has no tools and no secrets; replies are
schema-validated; pages are fetched with public-address checks, connection pinning, redirect checks and a
size limit; LinkedIn is never fetched. There is no server and no open port, so there is no API
authentication or CORS surface.

## Not built
No web UI, no email or LinkedIn integration, no JavaScript rendering (pages that need it stay
`unverified`), no headers/text boxes in resume editing, no GitHub repository analysis (the profile is the
source of truth), no multi-user support.
