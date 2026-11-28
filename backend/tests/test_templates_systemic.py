"""Systemic template fixes (feature/templates-systemic):

- sum_to_words: feminine kopecks («одна копейка»);
- render_text: unknown vars render empty (never raw {var} in a finished
  document), checkbox values become «да»/«нет», leftovers of empty
  optional fields are cleaned up;
- select fields: options live in field['options'] as [{value, label}],
  generation puts the human-readable label into the text, not the code;
- signature block: party requisites (*_details) are rendered;
- validation: passport / phone / e-mail checked on the backend;
- content: mortgage-pledge (102-FZ art. 55 p.5), rent-annuity (GK 584,
  registration since 01.03.2013), claim-debt (GK 809 p.4/p.1);
- no «Цена» clause in gift / power-of-attorney / statement / receipt /
  labour templates.
"""
import glob
import json
import os
import re

import pytest

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "templates")


def _load(slug):
    with open(os.path.join(TEMPLATES_DIR, slug + ".json"),
              encoding="utf-8") as f:
        return json.load(f)


def _required_answers(tpl):
    """Minimal answers: every required field filled with a plausible value."""
    out = {}
    for f in tpl.get("fields", []):
        if not f.get("required"):
            continue
        key, typ = f["key"], f.get("type")
        val = f.get("validation") or typ or ""
        if typ == "date":
            out[key] = "27.11.2026"
        elif val == "sum" or typ == "sum":
            out[key] = "50000"
        elif val == "inn" or typ == "inn":
            out[key] = "7707083893"
        elif val == "passport" or typ == "passport":
            out[key] = "82 00 123456, выдан ОВД г. Махачкалы 01.01.2020"
        elif val == "phone" or typ == "phone":
            out[key] = "+7 900 123-45-67"
        elif val == "email" or typ == "email":
            out[key] = "test@example.com"
        elif typ == "select":
            opts = f.get("options") or []
            out[key] = opts[0]["value"] if opts and isinstance(opts[0], dict) else (opts[0] if opts else "")
        elif typ == "checkbox":
            out[key] = "true"
        else:
            out[key] = "Тестовое значение"
    out.setdefault("city", "г. Махачкала")
    out.setdefault("date", "27.11.2026")
    return out


# --- 1. sum in words -------------------------------------------------------

def test_sum_to_words_kopecks_feminine():
    from app.num2words_ru import sum_to_words

    assert "одна копейка" in sum_to_words(100000.01)
    assert "две копейки" in sum_to_words(5.02)
    assert "один рубль" in sum_to_words(1).lower()
    assert "пятьдесят тысяч рублей" in sum_to_words(50000).lower()


# --- 2. render_text ---------------------------------------------------------

def test_render_text_unknown_var_renders_empty():
    from app.contracts import render_text

    out = render_text("Цена: {amount_words}.", {"amount": "100"})
    assert "{" not in out and "}" not in out
    # empty optional value: the dangling ': .' is cleaned to '.'
    assert out == "Цена."


def test_render_text_checkbox_yes_no():
    from app.contracts import render_text

    assert render_text("Страхование: {insurance_required}.", {"insurance_required": True}) == "Страхование: да."
    assert render_text("Страхование: {insurance_required}.", {"insurance_required": False}) == "Страхование: нет."
    assert render_text("Страхование: {insurance_required}.", {"insurance_required": "on"}) == "Страхование: да."
    assert render_text("Страхование: {insurance_required}.", {"insurance_required": "False"}) == "Страхование: нет."


def test_render_text_cleans_broken_sentences():
    from app.contracts import render_text

    out = render_text("Реквизиты: {bank_details}. Ответа: {answer}.", {})
    assert "{bank_details}" not in out
    assert ": ." not in out and "; ." not in out and "  " not in out
    assert "Ответа." in out


# --- 3. select options ------------------------------------------------------

def test_select_fields_have_options_array():
    for path in glob.glob(os.path.join(TEMPLATES_DIR, "*.json")):
        with open(path, encoding="utf-8") as f:
            tpl = json.load(f)
        for fld in tpl.get("fields", []):
            if fld.get("type") == "select":
                assert "|" not in (fld.get("validation") or ""), tpl["slug"]
                opts = fld.get("options")
                assert opts and isinstance(opts, list), tpl["slug"]
                for o in opts:
                    assert isinstance(o, dict) and o.get("value") and o.get("label"), tpl["slug"]


def test_select_code_renders_as_label():
    from app.contracts import render_template

    tpl = _load("marriage-contract")
    answers = _required_answers(tpl)
    answers["property_regime"] = "separate"
    rendered = render_template(tpl, answers)
    text = " ".join(t for _, t in rendered["body"])
    assert "раздельный режим собственности" in text
    assert "separate" not in text


# --- 4. signatures with party requisites ------------------------------------

def test_signature_block_contains_party_details(tmp_path):
    from docx import Document as DocxDocument

    from app.contracts import build_docx

    tpl = _load("dogovor-kupli-prodazhi-doma")
    answers = _required_answers(tpl)
    answers["seller_details"] = "Иванов И.И., паспорт 82 00 123456"
    answers["buyer_details"] = "Петров П.П., паспорт 82 01 654321"
    path = str(tmp_path / "doc.docx")
    build_docx(tpl, answers, path)
    doc = DocxDocument(path)
    full = "\n".join(p.text for p in doc.paragraphs)
    assert "Иванов И.И., паспорт 82 00 123456" in full
    assert "Петров П.П., паспорт 82 01 654321" in full


# --- 5. validation ----------------------------------------------------------

def test_validate_passport_phone_email():
    from app.validation import validate_email, validate_passport, validate_phone

    assert validate_passport("82 00 123456") is True
    assert validate_passport("8200123456") is True
    assert validate_passport("82 00 123456, выдан ОВД 01.01.2020") is True
    assert validate_passport("серия 8200 № 123456") is True
    assert validate_passport("12345") is False
    assert validate_passport("паспорт") is False

    assert validate_phone("+7 900 123-45-67") is True
    assert validate_phone("89001234567") is True
    assert validate_phone("8 (900) 123-45-67") is True
    assert validate_phone("12345") is False
    assert validate_phone("+1 555 123-45-67") is False

    assert validate_email("test@example.com") is True
    assert validate_email("a.b+tag@sub.example.co") is True
    assert validate_email("not-an-email") is False
    assert validate_email("a@b") is False


def test_validate_answers_rejects_bad_passport_phone_email():
    from fastapi import HTTPException

    from app.routers.documents import _validate_answers

    tpl = _load("gift-flat")
    good = _required_answers(tpl)
    _validate_answers(tpl, good)  # must not raise

    bad = dict(good, donor_passport="123")
    with pytest.raises(HTTPException) as ei:
        _validate_answers(tpl, bad)
    assert "donor_passport" in str(ei.value.detail)

    bad = dict(good, donor_phone="123")
    with pytest.raises(HTTPException) as ei:
        _validate_answers(tpl, bad)
    assert "donor_phone" in str(ei.value.detail)

    tpl2 = _load("prosecutor-complaint")
    good2 = _required_answers(tpl2)
    bad2 = dict(good2, applicant_email="not-an-email")
    with pytest.raises(HTTPException) as ei:
        _validate_answers(tpl2, bad2)
    assert "applicant_email" in str(ei.value.detail)


def test_validate_answers_rejects_bad_select_value():
    from fastapi import HTTPException

    from app.routers.documents import _validate_answers

    tpl = _load("marriage-contract")
    answers = _required_answers(tpl)
    answers["property_regime"] = "no-such-regime"
    with pytest.raises(HTTPException):
        _validate_answers(tpl, answers)


# --- 6/7/8. content fixes ----------------------------------------------------

def test_mortgage_pledge_bans_extrajudicial_foreclosure_for_homes():
    tpl = _load("mortgage-pledge")
    text = " ".join(c["text"] for c in tpl["clauses"])
    assert "п. 5 ст. 55" in text
    assert "жилое помещение" in text
    assert "не допускается" in text


def test_rent_annuity_registration_norm_current():
    tpl = _load("rent-annuity")
    text = " ".join(c["text"] for c in tpl["clauses"])
    assert "01.03.2013" in text
    assert "584" in text
    assert "подлежит также государственной регистрации" not in text
    assert "переход права собственности" in text


def test_claim_debt_interest_hint_current():
    tpl = _load("claim-debt")
    hint = next(f["hint"] for f in tpl["fields"] if f["key"] == "interest")
    assert "100 000" in hint
    assert "809" in hint
    assert "ключевой ставке" in hint


# --- 9. no «Цена» where a price cannot exist --------------------------------

def test_no_price_clause_in_gift_power_of_attorney_statement_receipt_labour():
    bad_slugs = []
    for path in glob.glob(os.path.join(TEMPLATES_DIR, "*.json")):
        with open(path, encoding="utf-8") as f:
            tpl = json.load(f)
        slug = tpl["slug"]
        is_target = (
            slug.startswith(("gift", "doverennost", "zayavlenie", "raspiska",
                             "trudovoy", "prikaz", "zaveshchanie"))
            or "dareniya" in slug or slug == "will"
        )
        if not is_target:
            continue
        for c in tpl.get("clauses", []):
            if "цена" in (c.get("title") or "").lower():
                bad_slugs.append((slug, c.get("title")))
    assert bad_slugs == [], bad_slugs


# --- generated files: no raw placeholders ------------------------------------

SAMPLE_SLUGS = ["gift-flat", "marriage-contract", "mortgage-pledge",
                "rent-annuity", "claim-debt", "sale-flat", "sale-car",
                "dogovor-okazaniya-uslug", "doverennost-prostaya",
                "trudovoy-dogovor", "zayavlenie-prinyatie-nasledstva",
                "loan-individual-receipt"]


@pytest.mark.parametrize("slug", SAMPLE_SLUGS)
def test_generated_docx_has_no_raw_placeholders(slug, tmp_path):
    from docx import Document as DocxDocument

    from app.contracts import build_docx

    tpl = _load(slug)
    answers = _required_answers(tpl)
    path = str(tmp_path / "doc.docx")
    build_docx(tpl, answers, path)
    doc = DocxDocument(path)
    full = "\n".join(p.text for p in doc.paragraphs)
    assert "{" not in full and "}" not in full, slug
    assert "True" not in full and "False" not in full, slug
    # 'on' as a whole word must not leak from checkbox values
    assert not re.search(r"\bon\b", full), slug


@pytest.mark.parametrize("slug", SAMPLE_SLUGS)
def test_generated_pdf_has_no_raw_placeholders(slug, tmp_path):
    from pypdf import PdfReader

    from app.contracts import build_pdf

    tpl = _load(slug)
    answers = _required_answers(tpl)
    path = str(tmp_path / "doc.pdf")
    build_pdf(tpl, answers, path)
    reader = PdfReader(path)
    full = "\n".join((p.extract_text() or "") for p in reader.pages)
    assert "{" not in full and "}" not in full, slug
    assert "True" not in full and "False" not in full, slug
    assert not re.search(r"\bon\b", full), slug
