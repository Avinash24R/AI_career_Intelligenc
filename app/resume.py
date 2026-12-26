from pathlib import Path
import json
from docx import Document
from app.llm import ask_json

RESUME_PROMPT = '''
You are an ATS-aware resume content editor. Rewrite CONTENT ONLY for the target role.
Do not change template, section order, or formatting instructions. Do not invent facts,
metrics, employment, seniority, certifications, or project ownership. Preserve truthful scope.
Return JSON:
{"replacements":[{"old_text":"exact existing paragraph text","new_text":"replacement text"}],
"warnings":[]}.
Only replace exact complete paragraph text. Keep bullets concise and evidence-based.
'''

def iter_paragraphs(container):
    for paragraph in container.paragraphs:
        yield paragraph
    for table in container.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from iter_paragraphs(cell)

def replace_paragraph_text(paragraph, new_text: str):
    # Keeps paragraph style and first run formatting; inspect complex formatting manually.
    if paragraph.runs:
        paragraph.runs[0].text = new_text
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.add_run(new_text)

def tailor_resume(template_path: str, output_path: str, profile: dict, job: dict, match: dict):
    source = Path(template_path)
    if not source.exists():
        raise FileNotFoundError(f"Resume template not found: {source}")
    doc = Document(str(source))
    paragraphs = list(iter_paragraphs(doc))
    original_text = [p.text for p in paragraphs if p.text.strip()]
    plan = ask_json(RESUME_PROMPT, json.dumps({
        "existing_resume_paragraphs": original_text,
        "candidate_profile": profile,
        "target_job": job,
        "project_match": match
    }, ensure_ascii=False))
    lookup = {}
    for paragraph in paragraphs:
        if paragraph.text.strip():
            lookup.setdefault(paragraph.text, []).append(paragraph)

    applied = 0
    for change in plan.get("replacements", []):
        old, new = change.get("old_text", ""), change.get("new_text", "")
        matches = lookup.get(old, [])
        if old and new and matches:
            replace_paragraph_text(matches.pop(0), new)
            applied += 1

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_path)
    return {
        "output": output_path,
        "replacements_applied": applied,
        "warnings": plan.get("warnings", []),
        "manual_review_required": True
    }
