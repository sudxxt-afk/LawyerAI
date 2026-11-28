"""Contract generation: DOCX/PDF must open, sums must match in words.

Plan §9/§14: questionnaire validates INN/dates/sums live; generated DOCX
and PDF are real files; sum in digits == sum in words; versions increment.

Two layers:
1. RUNNABLE reference generation — proves the toolchain (python-docx +
   reportlab with a Cyrillic font) can produce a valid contract from a
   template fixture, and that sum_to_words integration is correct.
2. CONTRACT tests — same assertions against the builder's generator;
   SKIPPED until backend/app/documents.py (or generation.py) exists.
"""
import re
from pathlib import Path

import pytest

from qa_reference import require_backend_module
from num2words_ru import sum_to_words
from validation import validate_date, validate_inn, validate_sum

DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

SERVICES_TEMPLATE = {
    "slug": "services",
    "title": "Договор оказания услуг",
    "clauses": [
        ("1. Предмет договора",
         "Исполнитель обязуется оказать Заказчику услуги: {services_desc}, "
         "а Заказчик обязуется оплатить их."),
        ("2. Цена договора",
         "Цена договора составляет {amount} ({amount_words}). "
         "Оплата производится в течение 5 рабочих дней."),
        ("3. Ответственность сторон",
         "За неисполнение обязательств стороны несут ответственность "
         "в соответствии с законодательством РФ."),
    ],
}

ANSWERS = {
    "party_a": "ООО «Тест»",
    "party_b": "Иванов Иван Иванович",
    "city": "Махачкала",
    "date": "27.11.2026",
    "amount": "123456.78",
    "services_desc": "разработка сайта",
}


def render_text(template, answers):
    out = [template["title"], ""]
    for title, text in template["clauses"]:
        out.append(title)
        out.append(text.format(**answers))
    out.append("")
    out.append(f"Заказчик: {answers['party_a']}    Исполнитель: {answers['party_b']}")
    out.append(f"{answers['city']}, {answers['date']}")
    return "\n".join(out)


class TestReferenceDocxGeneration:
    def test_docx_opens_and_contains_answers(self, tmp_path):
        pytest.importorskip("docx")
        from docx import Document

        answers = dict(ANSWERS)
        answers["amount_words"] = sum_to_words(answers["amount"])
        path = tmp_path / "contract.docx"
        doc = Document()
        for line in render_text(SERVICES_TEMPLATE, answers).split("\n"):
            doc.add_paragraph(line)
        doc.save(path)

        assert path.stat().st_size > 1000
        reopened = Document(path)
        full = "\n".join(p.text for p in reopened.paragraphs)
        assert "ООО «Тест»" in full
        assert "123456.78" in full
        assert "Сто двадцать три тысячи четыреста пятьдесят шесть рублей" in full
        assert "семьдесят восемь копеек" in full
        assert "разработка сайта" in full

    def test_digits_and_words_match_in_docx(self, tmp_path):
        """The exact bug class the plan calls out: digits vs words mismatch."""
        pytest.importorskip("docx")
        from docx import Document

        for amount in ["1000.00", "25000.50", "123456.78", "1000000.01"]:
            answers = dict(ANSWERS, amount=amount)
            answers["amount_words"] = sum_to_words(amount)
            path = tmp_path / f"c_{amount}.docx"
            doc = Document()
            doc.add_paragraph(render_text(SERVICES_TEMPLATE, answers))
            doc.save(path)
            text = "\n".join(p.text for p in Document(path).paragraphs)
            assert amount in text
            assert sum_to_words(amount) in text


class TestReferencePdfGeneration:
    def test_pdf_opens_and_contains_cyrillic(self, tmp_path):
        pytest.importorskip("reportlab")
        pytest.importorskip("pypdf")
        if not Path(DEJAVU).exists():
            pytest.skip("DejaVuSans.ttf not available — Cyrillic PDF untestable here")
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate
        from reportlab.lib.styles import ParagraphStyle
        from pypdf import PdfReader

        pdfmetrics.registerFont(TTFont("DejaVu", DEJAVU))
        style = ParagraphStyle("body", fontName="DejaVu", fontSize=11, leading=15)
        answers = dict(ANSWERS)
        answers["amount_words"] = sum_to_words(answers["amount"])
        path = tmp_path / "contract.pdf"
        doc = SimpleDocTemplate(str(path), pagesize=A4)
        story = [Paragraph(line, style)
                 for line in render_text(SERVICES_TEMPLATE, answers).split("\n") if line]
        doc.build(story)

        assert path.stat().st_size > 1000
        reader = PdfReader(str(path))
        assert len(reader.pages) >= 1
        text = "\n".join(p.extract_text() or "" for p in reader.pages)
        assert "Тест" in text
        assert "123456.78" in text


class TestQuestionnaireValidation:
    """Questionnaire answers must be validated with the real validators."""

    def test_valid_answers_pass(self):
        assert validate_inn("7707083893") is True
        assert validate_date("27.11.2026") is True
        assert validate_sum("123456.78") is True

    @pytest.mark.parametrize("answers,field", [
        ({"inn": "7707083894"}, "inn"),       # bad checksum
        ({"inn": "123"}, "inn"),
        ({"date": "31.02.2026"}, "date"),     # impossible date
        ({"date": "29.02.2023"}, "date"),     # not a leap year
        ({"amount": "0"}, "amount"),
        ({"amount": "-100"}, "amount"),
        ({"amount": "100.005"}, "amount"),    # three decimals
    ])
    def test_invalid_answers_rejected(self, answers, field):
        validators = {"inn": validate_inn, "date": validate_date, "amount": validate_sum}
        assert validators[field](answers[field]) is False


BUILDER_TEMPLATE = {
    "slug": "services",
    "title": "Договор оказания услуг",
    "category": "Бизнес",
    "version": "1.0",
    "fields": [
        {"key": "party_a", "label": "Заказчик", "type": "text", "required": True},
        {"key": "party_b", "label": "Исполнитель", "type": "text", "required": True},
        {"key": "inn", "label": "ИНН заказчика", "type": "text", "required": False,
         "validation": "inn"},
        {"key": "date", "label": "Дата договора", "type": "date", "required": True,
         "validation": "date"},
        {"key": "city", "label": "Город", "type": "text", "required": True},
        {"key": "amount", "label": "Сумма, ₽", "type": "number", "required": True,
         "validation": "sum"},
        {"key": "services_desc", "label": "Описание услуг", "type": "textarea",
         "required": True},
    ],
    "clauses": [
        {"id": "subject", "title": "1. Предмет договора",
         "text": "Исполнитель {party_b} обязуется оказать Заказчику {party_a} "
                 "услуги: {services_desc}, "
                 "а Заказчик обязуется оплатить их."},
        {"id": "price", "title": "2. Цена договора",
         "text": "Цена договора составляет {amount} ({amount_words}). "
                 "Оплата производится в течение 5 рабочих дней."},
        {"id": "liability", "title": "3. Ответственность сторон",
         "text": "За неисполнение обязательств стороны несут ответственность "
                 "в соответствии с законодательством РФ."},
    ],
}


class TestBackendGeneration:
    """Tests against the real generator: app/contracts.py
    build_docx / build_pdf / render_template / condition_met."""

    def _contracts(self):
        return require_backend_module("contracts")

    def _answers(self):
        answers = dict(ANSWERS)
        answers["amount_words"] = sum_to_words(answers["amount"])
        answers["inn"] = "7707083893"
        return answers

    def test_build_docx_opens_and_has_words(self, tmp_path):
        from docx import Document

        gen = self._contracts()
        path = gen.build_docx(BUILDER_TEMPLATE, self._answers(),
                              str(tmp_path / "c.docx"))
        assert Path(path).stat().st_size > 1000
        text = "\n".join(p.text for p in Document(path).paragraphs)
        assert "ООО «Тест»" in text
        assert "123456.78" in text
        assert "Сто двадцать три тысячи четыреста пятьдесят шесть рублей" in text
        assert "семьдесят восемь копеек" in text

    def test_build_pdf_opens_and_has_cyrillic(self, tmp_path):
        from pypdf import PdfReader

        gen = self._contracts()
        path = gen.build_pdf(BUILDER_TEMPLATE, self._answers(),
                             str(tmp_path / "c.pdf"))
        assert Path(path).stat().st_size > 1000
        reader = PdfReader(path)
        assert len(reader.pages) >= 1
        text = "\n".join(p.extract_text() or "" for p in reader.pages)
        assert "Тест" in text
        assert "123456.78" in text

    def test_render_template_condition(self):
        gen = self._contracts()
        tpl = {"title": "T", "clauses": [
            {"id": "a", "title": "A", "text": "always"},
            {"id": "b", "title": "B", "text": "only with amount",
             "condition": "amount"},
            {"id": "c", "title": "C", "text": "never here",
             "condition": "missing_field"},
        ]}
        out = gen.render_template(tpl, {"amount": "100"})
        titles = [t for t, _ in out["body"]]
        assert "A" in titles and "B" in titles and "C" not in titles

    def test_unknown_placeholder_renders_empty(self):
        """render_text renders unknown {vars} as empty — a finished
        document must never contain a raw {var}; derived values
        (e.g. {amount_words}) are enriched by the documents router
        before rendering, so they still appear when present."""
        gen = self._contracts()
        assert "{amount_words}" not in gen.render_text(
            "Цена: {amount_words}", {"amount": "100"})
        assert gen.render_text(
            "Цена: {amount_words}", {"amount": "100"}) == "Цена:"
        assert "Пятьдесят тысяч рублей ноль копеек" in gen.render_text(
            "Цена: {amount_words}",
            {"amount": "50000", "amount_words": "Пятьдесят тысяч рублей ноль копеек"})


class TestDocumentsAPI:
    """End-to-end via the real API: seed one template row into the
    isolated test DB, then POST /api/documents and download both files."""

    def _setup(self):
        main = require_backend_module("main")
        from fastapi.testclient import TestClient
        from app.db import SessionLocal
        from app.models import Template
        from qa_reference import unique_email
        import json

        db = SessionLocal()
        try:
            if not db.query(Template).filter_by(slug="services").first():
                db.add(Template(slug="services", category="Бизнес",
                                title="Договор оказания услуг",
                                schema_json=json.dumps(BUILDER_TEMPLATE,
                                                       ensure_ascii=False),
                                version=1, published=True))
                db.commit()
        finally:
            db.close()
        c = TestClient(main.app)
        r = c.post("/api/auth/register", json={
            "email": unique_email("qa-docs"), "password": "Test12345!",
            "name": "QA", "user_type": "lawyer", "consent": True})
        assert r.status_code in (200, 201), r.text
        return c, {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_create_document_and_download_both_formats(self):
        c, headers = self._setup()
        answers = dict(ANSWERS)
        answers["inn"] = "7707083893"
        r = c.post("/api/documents",
                   json={"template_slug": "services", "answers": answers},
                   headers=headers)
        assert r.status_code == 201, r.text
        doc_id = r.json()["id"]
        for fmt in ("docx", "pdf"):
            # Real flow: signed download link first (C-07), then GET it.
            link = c.post(f"/api/documents/{doc_id}/download-link",
                          params={"format": fmt}, headers=headers)
            assert link.status_code == 200, link.text
            url = link.json()["url"]
            assert "sig=" in url and "exp=" in url
            dl = c.get(url, headers=headers)
            assert dl.status_code == 200, (fmt, dl.text)
            assert len(dl.content) > 1000, fmt

    def test_download_without_signature_is_403(self):
        c, headers = self._setup()
        answers = dict(ANSWERS)
        answers["inn"] = "7707083893"
        r = c.post("/api/documents",
                   json={"template_slug": "services", "answers": answers},
                   headers=headers)
        assert r.status_code == 201, r.text
        doc_id = r.json()["id"]
        dl = c.get(f"/api/documents/{doc_id}/download",
                   params={"format": "docx"}, headers=headers)
        assert dl.status_code == 403, dl.text

    def test_invalid_inn_rejected_by_api(self):
        c, headers = self._setup()
        answers = dict(ANSWERS, inn="7707083894")
        r = c.post("/api/documents",
                   json={"template_slug": "services", "answers": answers},
                   headers=headers)
        assert r.status_code in (400, 422), r.text

    def test_unknown_template_404(self):
        c, headers = self._setup()
        r = c.post("/api/documents",
                   json={"template_slug": "no-such", "answers": ANSWERS},
                   headers=headers)
        assert r.status_code == 404, r.text
