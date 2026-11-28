"""Contract generation: DOCX via python-docx, PDF via reportlab.

Templates are JSON: {slug, title, category, version, fields, clauses,
variables, legal_basis}. Clauses support {variable} substitution and an
optional "condition" — "field==value" / "field!=value" / "field" (truthy).
"""
import os
import re

from docx import Document as DocxDocument
from docx.shared import Pt

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
GENERATED_DIR = os.path.join(BASE_DIR, "generated")
os.makedirs(GENERATED_DIR, exist_ok=True)


MONTHS_RU = ["января", "февраля", "марта", "апреля", "мая", "июня",
             "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def format_date_ru(value) -> str:
    """Format a date as «28 ноября 2026 г.».

    Accepts ISO (2026-11-28), dotted (28.11.2026), slashed dates and
    datetime objects; anything unparseable is returned as-is.
    """
    from datetime import date, datetime as _dt
    if value is None:
        return ""
    if isinstance(value, _dt):
        value = value.date()
    if isinstance(value, date):
        return f"{value.day} {MONTHS_RU[value.month - 1]} {value.year} г."
    s = str(value).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.match(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})$", s)
        if not m:
            return s
        d, mo, y = (int(x) for x in m.groups())
    try:
        return f"{d} {MONTHS_RU[mo - 1]} {y} г."
    except (IndexError, ValueError):
        return s


def render_text(text: str, answers: dict) -> str:
    """Substitute {var} placeholders; unknown vars become an empty string.

    Required fields are enforced earlier by _validate_answers (422 in
    routers/documents.py), so by the time rendering runs any unknown
    variable is optional — it must not leak into DOCX/PDF as a raw {var}.
    """
    def repl(m):
        key = m.group(1)
        return str(answers.get(key, ""))
    return re.sub(r"\{([a-zA-Z0-9_]+)\}", repl, text)


def condition_met(condition, answers: dict) -> bool:
    if not condition:
        return True
    if "==" in condition:
        k, v = condition.split("==", 1)
        return str(answers.get(k.strip(), "")) == v.strip().strip("'\"")
    if "!=" in condition:
        k, v = condition.split("!=", 1)
        return str(answers.get(k.strip(), "")) != v.strip().strip("'\"")
    return bool(answers.get(condition.strip()))


def render_template(template: dict, answers: dict) -> dict:
    """Return {'title':..., 'body': [(clause_title, text), ...]}."""
    body = []
    for clause in template.get("clauses", []):
        if not condition_met(clause.get("condition"), answers):
            continue
        body.append((clause.get("title", ""),
                     render_text(clause.get("text", ""), answers)))
    return {"title": render_text(template.get("title", ""), answers),
            "body": body}


def build_docx(template: dict, answers: dict, path: str) -> str:
    rendered = render_template(template, answers)
    doc = DocxDocument()
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)
    title = doc.add_heading(rendered["title"], level=1)
    for run in title.runs:
        run.font.size = Pt(16)
    city = answers.get("city", "г. Москва")
    date_s = format_date_ru(answers.get("date", ""))
    p = doc.add_paragraph(f"{city}                                                    {date_s}")
    p.alignment = 1
    for clause_title, text in rendered["body"]:
        if clause_title:
            h = doc.add_heading(clause_title, level=2)
            for run in h.runs:
                run.font.size = Pt(13)
        doc.add_paragraph(text)
    # signatures block
    doc.add_paragraph("")
    sig = doc.add_paragraph()
    sig.add_run("Подписи сторон:").bold = True
    doc.add_paragraph("__________________ / __________________ /")
    doc.add_paragraph("__________________ / __________________ /")
    doc.save(path)
    return path


def build_pdf(template: dict, answers: dict, path: str) -> str:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
    font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
    if os.path.exists(font_path):
        pdfmetrics.registerFont(TTFont("Serif", font_path))
        if os.path.exists(font_bold):
            pdfmetrics.registerFont(TTFont("Serif-Bold", font_bold))
        fname, fname_b = "Serif", "Serif-Bold"
    else:
        fname, fname_b = "Times-Roman", "Times-Bold"

    rendered = render_template(template, answers)
    styles = {
        "title": ParagraphStyle("title", fontName=fname_b, fontSize=15,
                                leading=19, alignment=1, spaceAfter=12),
        "h2": ParagraphStyle("h2", fontName=fname_b, fontSize=12,
                             leading=15, spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("body", fontName=fname, fontSize=11,
                               leading=15, spaceAfter=6),
    }
    story = [Paragraph(rendered["title"], styles["title"])]
    city = answers.get("city", "г. Москва")
    date_s = format_date_ru(answers.get("date", ""))
    story.append(Paragraph(f"{city} &nbsp;&nbsp; {date_s}", styles["body"]))
    story.append(Spacer(1, 6))
    for clause_title, text in rendered["body"]:
        if clause_title:
            story.append(Paragraph(clause_title, styles["h2"]))
        for para in text.split("\n"):
            if para.strip():
                story.append(Paragraph(para.replace("&", "&amp;"), styles["body"]))
    story.append(Spacer(1, 12))
    story.append(Paragraph("Подписи сторон:", styles["h2"]))
    story.append(Paragraph("__________________ / __________________ /", styles["body"]))
    story.append(Paragraph("__________________ / __________________ /", styles["body"]))
    SimpleDocTemplate(path, pagesize=A4, topMargin=50, bottomMargin=50,
                      leftMargin=60, rightMargin=60).build(story)
    return path


def build_report_pdf(title: str, score: int, risks: list, path: str) -> str:
    """Review report PDF (plan 10)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
    font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
    if os.path.exists(font_path):
        pdfmetrics.registerFont(TTFont("Serif", font_path))
        if os.path.exists(font_bold):
            pdfmetrics.registerFont(TTFont("Serif-Bold", font_bold))
        fname, fname_b = "Serif", "Serif-Bold"
    else:
        fname, fname_b = "Times-Roman", "Times-Bold"
    st = {
        "title": ParagraphStyle("t", fontName=fname_b, fontSize=15, leading=19,
                                alignment=1, spaceAfter=12),
        "h2": ParagraphStyle("h", fontName=fname_b, fontSize=12, leading=15,
                             spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("b", fontName=fname, fontSize=11, leading=15,
                               spaceAfter=6),
    }
    story = [Paragraph("Отчёт о проверке документа", st["title"]),
             Paragraph(f"Документ: {title}", st["body"]),
             Paragraph(f"Общая оценка: {score} / 100", st["body"]),
             Spacer(1, 6)]
    for r in risks:
        story.append(Paragraph(
            f"{r.get('clause', '')} — {r.get('risk', '')} "
            f"[{r.get('level', 'medium')}]", st["h2"]))
        story.append(Paragraph(
            f"Норма: {r.get('norm', {}).get('act', '')} "
            f"ст. {r.get('norm', {}).get('article', '')}. "
            f"{r.get('suggestion', '')}", st["body"]))
    SimpleDocTemplate(path, pagesize=A4, topMargin=50, bottomMargin=50,
                      leftMargin=60, rightMargin=60).build(story)
    return path
