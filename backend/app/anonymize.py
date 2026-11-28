"""Anonymize personal data before ANY call to an external LLM (C-06, 152-FZ).

Masks passport, INN (10/12), SNILS, phone, email, bank cards. The original
is stored only in our own DB; the LLM only ever sees the masked version.
"""
import re

PATTERNS = [
    # passport: series + number, e.g. "12 34 567890" / "1234 567890"
    (re.compile(r"\b\d{2}\s?\d{2}\s?\d{6}\b"), "[ПАСПОРТ]"),
    # SNILS: 123-456-789 01
    (re.compile(r"\b\d{3}-\d{3}-\d{3}\s\d{2}\b"), "[СНИЛС]"),
    # INN individual (12 digits) — before 10-digit to prefer longer match
    (re.compile(r"\b\d{12}\b"), "[ИНН]"),
    # INN legal entity (10 digits)
    (re.compile(r"\b\d{10}\b"), "[ИНН]"),
    # bank card 16 digits with spaces/dashes
    (re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"), "[КАРТА]"),
    # phone +7 / 8, various formats
    (re.compile(r"(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}\b"),
     "[ТЕЛЕФОН]"),
    # email
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
]


def anonymize(text: str) -> str:
    if not text:
        return text
    out = str(text)
    for rx, repl in PATTERNS:
        out = rx.sub(repl, out)
    return out


def anonymize_for_llm(text: str, user=None, extra_values=None) -> str:
    """Mask patterns + the user's own known identifiers (name, phone, email,
    INN) if a user object is passed. extra_values masks additional known
    strings (e.g. counterparty names from a document) the same way."""
    out = anonymize(text)
    if user is not None:
        for value, repl in (
                (getattr(user, "name", ""), "[ИМЯ]"),
                (getattr(user, "phone", ""), "[ТЕЛЕФОН]"),
                (getattr(user, "email", ""), "[EMAIL]"),
                (getattr(user, "inn", ""), "[ИНН]")):
            if value and len(str(value)) >= 3 and str(value) in out:
                out = out.replace(str(value), repl)
    for value in (extra_values or []):
        if value and len(str(value)) >= 3 and str(value) in out:
            out = out.replace(str(value), "[ИМЯ]")
    return out


def contains_personal_data(text: str) -> bool:
    """True if any pattern matches (used in tests / guards)."""
    return any(rx.search(text or "") for rx, _ in PATTERNS)
