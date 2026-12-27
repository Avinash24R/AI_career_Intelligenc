from docx import Document
from docx.shared import Pt

from app.agents.resume import replace_paragraph_text, tailor_resume
from tests.fakes import completion


def test_bold_label_and_style_survive():
    paragraph = Document().add_paragraph(style="List Bullet")
    label = paragraph.add_run("Skills: ")
    label.bold = True
    paragraph.add_run("Python, Redis").font.size = Pt(10)
    replace_paragraph_text(paragraph, "Skills: Rust, Redis")
    assert [r.text for r in paragraph.runs] == ["Skills: ", "Rust, Redis"]
    assert paragraph.runs[0].bold and not paragraph.runs[1].bold
    assert paragraph.runs[1].font.size == Pt(10)
    assert paragraph.style is not None and paragraph.style.name == "List Bullet"


def test_only_supported_content_changes(tmp_path, make_gateway, profile):
    template = tmp_path / "resume.docx"
    doc = Document()
    doc.sections[0].left_margin = Pt(40)
    doc.add_heading("Projects", level=1)
    doc.add_paragraph("someone@example.com | +91 98765 43210")
    doc.add_paragraph("Built an LLM gateway in Rust with caching and routing.")
    doc.add_paragraph("Built a document question answering tool in Python.")
    doc.save(template)
    plan = ('{"replacements":['
            '{"index":2,"new_text":"Built a Rust LLM gateway with semantic caching and model routing."},'
            '{"index":3,"new_text":"Led a Kubernetes rollout that cut costs 90%."},'
            '{"index":1,"new_text":"x"}]}')
    gateway, session, _ = make_gateway([completion(plan)])
    notes = tailor_resume(gateway, template, tmp_path / "out.docx", profile,
                          {"company": "Acme Example"}, {"matches": []})
    out = Document(tmp_path / "out.docx")
    assert out.paragraphs[2].text.startswith("Built a Rust LLM gateway")
    assert out.paragraphs[3].text == "Built a document question answering tool in Python."
    assert out.paragraphs[1].text.startswith("someone@")
    assert out.sections[0].left_margin == doc.sections[0].left_margin
    assert len(notes["changed"]) == 1 and len(notes["rejected"]) == 2
    sent = session.calls[0]["body"]["messages"][1]["content"]
    assert "someone@example.com" not in sent and "98765" not in sent
    assert session.calls[0]["headers"]["x-cache-mode"] == "bypass"


def test_renamed_label_does_not_turn_the_line_bold():
    paragraph = Document().add_paragraph()
    paragraph.add_run("AI and LLM: ").bold = True
    paragraph.add_run("RAG")
    replace_paragraph_text(paragraph, "AI and ML: RAG, TensorFlow")
    assert [r.text for r in paragraph.runs] == ["AI and ML: ", "RAG, TensorFlow"]
    assert not paragraph.runs[1].bold
