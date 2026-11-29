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
GENERATED_DIR = os.path.join(BASE_DIR, "generated")
os.makedirs(GENERATED_DIR, exist_ok=True)


_BOOL_TRUE = {"true", "1", "yes", "on", "да"}
_BOOL_FALSE = {"false", "0", "no", "off", "нет"}

MONTHS_RU = ["января", "февраля", "марта", "апреля", "мая", "июня",
             "июля", "августа", "сентября", "октября", "ноября", "декабря"]


def format_date_ru(value) -> str:
    """Format a date as «28 ноября 2026 г.».

    Accepts ISO (2026-11-28), dotted (28.11.2026), slashed dates and
    datetime objects; anything unparseable is returned as-is.
    Parsing is shared with validation.parse_date (single source of
    truth for the accepted formats).
    """
    from datetime import date, datetime as _dt

    from .validation import parse_date

    if value is None:
        return ""
    if isinstance(value, _dt):
        value = value.date()
    if isinstance(value, date):
        return f"{value.day} {MONTHS_RU[value.month - 1]} {value.year} г."
    s = str(value).strip()
    d = parse_date(s)
    if d is None:
        # Slashed dates are DD/MM/YYYY ONLY when unambiguous: the first
        # component must be > 12 (it cannot be a month). An ambiguous
        # «11/12/2026» is returned as-is — guessing DD/MM would bake a
        # wrong date into a contract when the input was MM/DD.
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
        if m and int(m.group(1)) > 12 and int(m.group(2)) <= 12:
            d = parse_date(f"{m.group(1)}.{m.group(2)}.{m.group(3)}")
    if d is None:
        return s
    return f"{d.day} {MONTHS_RU[d.month - 1]} {d.year} г."


def _display_value(value) -> str:
    """Render one answer value for document text.

    Booleans / checkbox values become «да»/«нет», never 'True'/'False'
    or the HTML form value 'on'.
    """
    if isinstance(value, bool):
        return "да" if value else "нет"
    if value is None:
        return ""
    s = str(value).strip()
    low = s.lower()
    if low in _BOOL_TRUE:
        return "да"
    if low in _BOOL_FALSE:
        return "нет"
    return s


def _cleanup_text(text: str) -> str:
    """Remove the wreckage left by empty optional variables: double
    spaces, ' : .', '; .', empty parens, space before punctuation."""
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?%])", r"\1", text)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\[\s*\]", "", text)
    text = re.sub(r":\s*\.", ".", text)
    text = re.sub(r";\s*\.", ".", text)
    text = re.sub(r",\s*\.", ".", text)
    text = re.sub(r"\.\s*\.", ".", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def render_text(text: str, answers: dict) -> str:
    """Substitute {var} placeholders.

    Unknown / empty variables render as an empty string (never as a raw
    {var} in a finished document); checkbox values render as «да»/«нет»;
    the leftovers of empty fields are cleaned up.
    """
    def repl(m):
        key = m.group(1)
        return _display_value(answers.get(key, ""))
    return _cleanup_text(re.sub(r"\{([a-zA-Z0-9_]+)\}", repl, text))


def _select_options(field: dict) -> list:
    """Options of a select field, in either format.

    New: field['options'] = [{'value': code, 'label': text}] (or plain
    strings). Legacy: field['validation'] = 'code|label;code|label'.
    Returns a list of (value, label) pairs.
    """
    opts = field.get("options")
    if opts:
        out = []
        for o in opts:
            if isinstance(o, dict):
                out.append((str(o.get("value", "")), str(o.get("label", o.get("value", "")))))
            else:
                out.append((str(o), str(o)))
        return out
    validation = field.get("validation") or ""
    if "|" in validation:
        out = []
        for part in validation.split(";"):
            part = part.strip()
            if not part:
                continue
            if "|" in part:
                code, label = part.split("|", 1)
                out.append((code.strip(), label.strip()))
            else:
                out.append((part, part))
        return out
    return []


def _display_answers(template: dict, answers: dict) -> dict:
    """Map raw answers to display values before substitution.

    Select fields: a stored code ('separate') becomes its human-readable
    label ('раздельный режим собственности'). Checkbox fields become
    «да»/«нет». Everything else passes through unchanged.
    """
    out = dict(answers)
    for field in template.get("fields", []):
        key = field.get("key")
        if key not in out or out.get(key) in (None, ""):
            continue
        if field.get("type") == "select":
            labels = dict(_select_options(field))
            raw = str(out[key]).strip()
            if raw in labels:
                out[key] = labels[raw]
        elif field.get("type") == "checkbox":
            out[key] = _display_value(out[key])
    return out


def _signature_lines(template: dict, answers: dict) -> list:
    """Signature block lines with party requisites.

    Every '*_details' field (seller_details, buyer_details, ...) is a
    party's requisites block collected in the form; it is rendered under
    the party name in the signatures, with a signature line. Fields
    already empty get only the name + blank line.
    """
    lines = []
    fields = {f.get("key"): f for f in template.get("fields", [])}
    details_keys = [k for k in fields if k.endswith("_details")]
    if not details_keys:
        return lines
    for key in details_keys:
        field = fields[key]
        label = (field.get("label") or key).strip()
        # 'Продавец — реквизиты' -> party name 'Продавец'
        party = re.split(r"\s*[—\-–]\s*", label)[0].strip() or key
        details = _display_value(answers.get(key, ""))
        if details:
            lines.append(f"{party}: {details}")
        else:
            lines.append(f"{party}:")
        lines.append("__________________ / __________________ /")
    return lines


def _cond_truthy(value) -> bool:
    """Truthiness of a RAW answer for a bare clause condition.

    Booleans as-is; the strings «false»/«нет»/«0»/«» are falsy —
    ``bool("нет")`` is True in Python, which used to include every
    checkbox clause even when the box was unchecked (H7).
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    s = str(value).strip().lower()
    return s not in _BOOL_FALSE and s not in ("", "0")


def _cond_value(value) -> str:
    """Canonical string for ==/!= comparison on RAW answers.

    Booleans and their word forms («да»/«нет», «true»/«false») map to
    one spelling, so ``has_car==да`` works on a raw ``True``; anything
    else compares as the stripped string.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    s = str(value).strip()
    low = s.lower()
    if low in _BOOL_TRUE:
        return "true"
    if low in _BOOL_FALSE:
        return "false"
    return s


def condition_met(condition, answers: dict) -> bool:
    """Evaluate a clause condition against RAW answers (H7).

    ``answers`` must be the raw stored values, NOT the display-mapped
    ones: a select code («separate») must match ``==separate``, and a
    bare checkbox condition must be false when the box is unchecked.
    """
    if not condition:
        return True
    if "==" in condition:
        k, v = condition.split("==", 1)
        return _cond_value(answers.get(k.strip(), "")) == \
            _cond_value(v.strip().strip("'\""))
    if "!=" in condition:
        k, v = condition.split("!=", 1)
        return _cond_value(answers.get(k.strip(), "")) != \
            _cond_value(v.strip().strip("'\""))
    return _cond_truthy(answers.get(condition.strip()))


def render_template(template: dict, answers: dict) -> dict:
    """Return {'title':..., 'body': [(clause_title, text), ...]}.

    H7: clause conditions are evaluated on the RAW answers, the body
    is rendered with the DISPLAY answers (select codes become labels,
    checkboxes become «да»/«нет»). The old order — display mapping
    first, conditions second — made select conditions never fire
    (``separate`` became its label) and bare checkbox conditions
    always fire (``bool("нет")`` is True).
    """
    raw = dict(answers or {})
    display = _display_answers(template, answers)
    body = []
    for clause in template.get("clauses", []):
        if not condition_met(clause.get("condition"), raw):
            continue
        body.append((clause.get("title", ""),
                     render_text(clause.get("text", ""), display)))
    return {"title": render_text(template.get("title", ""), display),
            "body": body}


def _signatures_block_docx(doc, template: dict, answers: dict):
    """Signature lines: party requisites + signature line per party."""
    doc.add_paragraph("")
    sig = doc.add_paragraph()
    sig.add_run("Подписи сторон:").bold = True
    lines = _signature_lines(template, answers)
    if lines:
        for line in lines:
            doc.add_paragraph(line)
    else:
        doc.add_paragraph("__________________ / __________________ /")
        doc.add_paragraph("__________________ / __________________ /")


def _signatures_block_pdf(story, styles, template: dict, answers: dict):
    from reportlab.platypus import Paragraph, Spacer

    story.append(Spacer(1, 12))
    story.append(Paragraph("Подписи сторон:", styles["h2"]))
    lines = _signature_lines(template, answers)
    if lines:
        for line in lines:
            story.append(Paragraph(line.replace("&", "&amp;"), styles["body"]))
    else:
        story.append(Paragraph("__________________ / __________________ /", styles["body"]))
        story.append(Paragraph("__________________ / __________________ /", styles["body"]))


def build_docx(template: dict, answers: dict, path: str) -> str:
    rendered = render_template(template, answers)
    doc = DocxDocument()
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)
    title = doc.add_heading(rendered["title"], level=1)
    for run in title.runs:
        run.font.size = Pt(16)
    city = answers.get("city") or ""  # never invent a city
    date_s = format_date_ru(answers.get("date", ""))
    p = doc.add_paragraph(f"{city}                                                    {date_s}")
    p.alignment = 1
    for clause_title, text in rendered["body"]:
        if clause_title:
            h = doc.add_heading(clause_title, level=2)
            for run in h.runs:
                run.font.size = Pt(13)
        doc.add_paragraph(text)
    # signatures block (with party requisites)
    _signatures_block_docx(doc, template, answers)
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
    city = answers.get("city") or ""  # never invent a city
    date_s = format_date_ru(answers.get("date", ""))
    story.append(Paragraph(f"{city} &nbsp;&nbsp; {date_s}", styles["body"]))
    story.append(Spacer(1, 6))
    for clause_title, text in rendered["body"]:
        if clause_title:
            story.append(Paragraph(clause_title, styles["h2"]))
        for para in text.split("\n"):
            if para.strip():
                story.append(Paragraph(para.replace("&", "&amp;"), styles["body"]))
    _signatures_block_pdf(story, styles, template, answers)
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
