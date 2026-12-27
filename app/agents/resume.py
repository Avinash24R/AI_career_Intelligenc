"""Agent 8: content-only tailoring of your DOCX. Layout, styles, fonts, margins
and section order are never touched; unsupported claims are rejected."""
import json
import re
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from app.agents.candidate import brief
from app.agents.pitch import numbers
from app.gateway import Gateway
from app.schemas import ResumePlan
from app.security import has_pii, redact_pii, untrusted

PROMPT = """You edit resume CONTENT only. Return replacements by paragraph index for the professional summary,
skills, project descriptions and achievements, emphasising the best matching project. Keep each replacement
about as long as the original, keep any leading label such as "Skills:", and never add facts, numbers,
technologies, employers, titles, seniority or ownership that are not in the profile or the original resume.
List in claims_to_verify anything the candidate should double-check."""

MAX_RESUME_BYTES = 5_000_000
# Technology names that must already be known before they may appear.
TECH = ("kubernetes", "terraform", "kafka", "pytorch", "tensorflow", "langchain", "llamaindex", "aws", "gcp",
        "azure", "java", "golang", "typescript", "react", "spark", "airflow", "mongodb", "graphql", "grpc",
        "elasticsearch", "pgvector", "pinecone", "weaviate", "qdrant", "vllm", "cuda", "fine-tuning", "lora",
        "mlops", "c++", "scala", "node.js", "django", "flask", "snowflake", "openai", "anthropic", "gemini")


def mentions(text: str, term: str) -> bool:
    return bool(re.search(rf"(?<![\w+]){re.escape(term)}(?![\w+])", text.lower()))


def iter_paragraphs(container, seen=None):
    seen = set() if seen is None else seen
    yield from container.paragraphs
    for table in container.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell._tc not in seen:  # merged cells repeat
                    seen.add(cell._tc)
                    yield from iter_paragraphs(cell, seen)


def editable(paragraph) -> bool:
    text = paragraph.text.strip()
    if not text or has_pii(text) or (paragraph.style.name or "").startswith(("Heading", "Title")):
        return False
    xml = paragraph._p
    # Hyperlinks, fields, tabs and drawings would be damaged by run rewriting.
    return not any(xml.findall(f".//{qn(tag)}") for tag in
                   ("w:hyperlink", "w:fldSimple", "w:fldChar", "w:drawing", "w:tab", "w:br"))


def replace_paragraph_text(paragraph, new_text: str) -> None:
    """Keeps unchanged leading runs (for example a bold "Skills:" label) as they are."""
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(new_text)
        return
    label, colon, rest = new_text.partition(": ")
    if colon and len(runs) > 1 and runs[0].text.rstrip().endswith(":") and runs[0].bold and not runs[1].bold:
        runs[0].text, runs[1].text = f"{label}: ", rest
        for run in runs[2:]:
            run.text = ""
        return
    position, first = 0, 0
    while first < len(runs) - 1 and new_text.startswith(runs[first].text, position):
        position += len(runs[first].text)
        first += 1
    runs[first].text = new_text[position:]
    for run in runs[first + 1:]:
        run.text = ""


def unsupported(new_text: str, known: str) -> list[str]:
    problems = [f"new number {n}" for n in sorted(numbers(new_text) - numbers(known))]
    problems += [f"new technology '{t}'" for t in TECH if mentions(new_text, t) and not mentions(known, t)]
    problems += [f"new claim '{w}'" for w in ("led", "senior", "managed", "architected", "certified")
                 if mentions(new_text, w) and not mentions(known, w)]
    return problems


def tailor_resume(gateway: Gateway, template: str | Path, output: str | Path, profile: dict,
                  item: dict, match: dict) -> dict:
    template, output = Path(template), Path(output)
    if template.suffix.lower() != ".docx" or not template.is_file() or template.stat().st_size > MAX_RESUME_BYTES:
        raise ValueError("resume template must be a .docx file under 5 MB")
    if output.resolve() == template.resolve():
        raise ValueError("refusing to overwrite the original resume")
    document = Document(str(template))
    paragraphs = list(iter_paragraphs(document))
    choices = {i: p.text for i, p in enumerate(paragraphs) if editable(p)}
    listing, size = {}, 0
    for index, text in choices.items():
        size += len(text) + 12
        if size > 6000:
            break
        listing[index] = redact_pii(text)
    candidate = brief(profile)
    target = {"company": item["company"], "role": item.get("title", ""),
              "job_description": item.get("description", "")[:2000], "matches": match["matches"]}
    user = (f"Profile (trusted):\n{json.dumps(candidate)[:5000]}\nResume paragraphs (trusted):\n"
            f"{json.dumps(listing)}\n{untrusted('target', target)[:4000]}")
    plan = gateway.ask(ResumePlan, PROMPT, user[:16000], tier="strong", private=True)

    known = json.dumps(candidate) + " ".join(p.text for p in paragraphs)
    changed, rejected, done = [], [], set()
    for change in plan.replacements:
        i, new = change.index, " ".join(change.new_text.split())
        if i not in listing or i in done or not new:
            rejected.append({"index": i, "why": ["paragraph is not editable"]})
            continue
        problems = unsupported(new, known)
        if len(new) > max(len(choices[i]) * 1.25, len(choices[i]) + 30):
            problems.append("too long: would change the page layout")
        if problems:
            rejected.append({"index": i, "why": problems, "proposed": new})
            continue
        replace_paragraph_text(paragraphs[i], new)
        done.add(i)
        changed.append({"index": i, "old": choices[i], "new": new})
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output))
    final = " ".join(p.text for p in paragraphs).lower()
    before = " ".join(choices.values()).lower()
    return {"changed": changed, "rejected": rejected,
            "keywords_added": [k for k in plan.keywords_added if k.lower() in final and k.lower() not in before],
            "claims_to_verify": plan.claims_to_verify,
            "note": "Open the file and compare the page layout with your original before using it."}
