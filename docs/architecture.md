# Architecture

## Workflow
1. **Profile Agent** extracts strengths, role queries, and constraints from the profile.
2. **Job Discovery Agent** searches Google results through SerpAPI and extracts specific vacancy leads.
3. **Company Research Agent** searches public company/product/engineering/job information.
4. **Problem Analysis** records sourced public challenges separately from inferred opportunities.
5. **Project Matching Agent** compares requirements with candidate skills and project evidence.
6. **Outreach Agent** drafts a tailored company email and optional LinkedIn messages.
7. **Resume Agent** rewrites content in the existing DOCX template for the highest-scoring role.
8. **Human review** is mandatory before any application or outreach.

## Why LangGraph?
The workflow is sequential and stateful. Each stage has a clear input/output contract,
which makes it easier to test, debug, retry, and trace than one enormous prompt.

## Evidence discipline
A role description proves that a requirement was requested. It does not prove that the
company has a specific internal defect. Use source URLs for public claims; label hypotheses.

## Limitations
Google search results are leads and can be stale. The prototype does not crawl every page,
verify vacancy status, store history in a database, or send messages. DOCX text boxes and
some advanced layouts may not be editable through python-docx.
