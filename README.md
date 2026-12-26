# AI Career Intelligence Agent

A human-in-the-loop multi-agent workflow that discovers jobs, researches companies,
matches their public requirements to your skills/projects, and prepares tailored
resume and outreach drafts.

## Features
- Profile analysis from `data/profile.json`
- Google job discovery using SerpAPI
- Company and role research using public search results
- Separates sourced facts from inferred opportunities
- Matches your projects to role requirements and scores fit
- Drafts a company email and LinkedIn connection/follow-up messages
- Rewrites text in an existing DOCX resume while preserving the original document structure
- Saves JSON and Markdown reports

**Safety boundary:** this project prepares drafts only. It does not send email,
send LinkedIn invitations, submit applications, or automate authenticated LinkedIn.
You must review every claim, recipient, job status, and resume before use.

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env`, then set:
- `OPENAI_API_KEY`
- `SERPAPI_API_KEY`
- optionally `OPENAI_MODEL` and `OPENAI_BASE_URL`

Edit `data/profile.json` with accurate details. Place your sample resume at
`data/sample_resume.docx` (or update the path in the profile).

Run:

```bash
python -m app.main --query "AI Engineer OR LLM Engineer OR Backend Engineer" --location "Ahmedabad, India" --max-jobs 10
```

Results are saved under `outputs/<run_id>/`:
- `report.json`
- `outreach.md`
- `tailored_resume.docx` (if a template DOCX is present)
- `resume_notes.json`

## Architecture

`Profile -> Job Discovery -> Company Research -> Project Matching -> Outreach + Resume -> Human Review`

This is a sequential LangGraph workflow with specialized agent responsibilities,
rather than an uncontrolled autonomous swarm. That makes it easier to test,
audit, control cost, and trace where each claim came from.

## Evidence rules
- A job description is evidence of stated hiring requirements, not proof of an internal production problem.
- Company challenges must have public source evidence; otherwise label them as inferred opportunities.
- Never invent employment, seniority, metrics, responsibilities, or project ownership.
- Search results are unverified leads. Open the original vacancy page to confirm it is still active.

## Resume template note
The DOCX editor replaces paragraph text only. It preserves paragraph styles and
the existing document structure where possible, but complex text boxes, headers,
footers, and heavily fragmented run formatting require manual review. Compare
the generated file with your original before sending.
