import json
from pathlib import Path

from docx import Document

from app.schemas import ResumePlan


def iter_paragraphs(container):
    for paragraph in container.paragraphs:
        yield paragraph
    for table in container.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from iter_paragraphs(cell)


def replace_paragraph_text(paragraph, new_text: str):
    if paragraph.runs:
        first = paragraph.runs[0]
        old_first = first.text
        if old_first.endswith(": ") and new_text.startswith(old_first):
            first.text = old_first
            if len(paragraph.runs) > 1:
                paragraph.runs[1].text = new_text[len(old_first):]
            else:
                paragraph.add_run(new_text[len(old_first):])
            for run in paragraph.runs[2:]:
                run.text = ""
        else:
            first.text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
    else:
        paragraph.add_run(new_text)


def tailor_resume(gateway, template, output, profile, job, match) -> dict:
    template, output = Path(template), Path(output)
    doc = Document(str(template))
    paragraphs = list(iter_paragraphs(doc))
    text = [p.text for p in paragraphs if p.text.strip()] 
    redacted = [p for i, p in enumerate(text) if "@" not in p and not any(ch.isdigit() for ch in p[-12:])]
    plan = gateway.ask(ResumePlan,
        "Return replacements for resume paragraphs. Preserve truth and section formatting.",
        json.dumps({"profile": profile, "job": job, "match": match, "paragraphs": redacted}), private=True)
    changed, rejected = [], []
    by_index = list(enumerate(text))
    for replacement in plan.replacements:
        index = replacement.index
        if index < 0 or index >= len(by_index):
            rejected.append(index)
            continue
        actual_index = next((i for i, (_, value) in enumerate(by_index) if i == index), None)
        paragraph = paragraphs[actual_index] if actual_index is not None and actual_index < len(paragraphs) else None
        if paragraph is None or index in (0, 1) or ("@" in paragraph.text) or not paragraph.text.strip().startswith("Built ") or not replacement.new_text.strip().startswith("Built "):
            rejected.append(index)
            continue
        replace_paragraph_text(paragraph, replacement.new_text)
        changed.append(index)
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))
    return {"changed": changed, "rejected": rejected, "keywords_added": plan.keywords_added,
            "claims_to_verify": "plan.claims_to_verify"}
