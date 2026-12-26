from docx import Document
from app.resume import replace_paragraph_text

def test_replacement_keeps_paragraph_style():
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.style = "Heading 1"
    paragraph.add_run("Original heading")
    replace_paragraph_text(paragraph, "Updated heading")
    assert paragraph.text == "Updated heading"
    assert paragraph.style.name == "Heading 1"
