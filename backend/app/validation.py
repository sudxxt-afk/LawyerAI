"""Validation helpers: INN (10/12-digit checksum), dates, sums, passport,
phone, e-mail."""
import re
from datetime import datetime


def validate_inn(inn: str) -> bool:
    """Check Russian INN (ИНН): 10 digits (legal entity) or 12 (individual)."""
    if not isinstance(inn, str):
        return False
    s = re.sub(r"\D", "", inn)
    if len(s) == 10:
        weights = [2, 4, 10, 3, 5, 9, 4, 6, 8]
        check = sum(int(d) * w for d, w in zip(s[:9], weights)) % 11 % 10
        return check == int(s[9])
    if len(s) == 12:
        w1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        c1 = sum(int(d) * w for d, w in zip(s[:10], w1)) % 11 % 10
        if c1 != int(s[10]):
            return False
        w2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        c2 = sum(int(d) * w for d, w in zip(s[:11], w2)) % 11 % 10
        return c2 == int(s[11])
    return False


def validate_date(value: str) -> bool:
    """Accept DD.MM.YYYY or YYYY-MM-DD, must be a real calendar date."""
    if not isinstance(value, str):
        return False
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            datetime.strptime(value.strip(), fmt)
            return True
        except ValueError:
            continue
    return False


def parse_date(value: str):
    """Return datetime.date or None."""
    if not isinstance(value, str):
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def validate_sum(value) -> bool:
    """Positive amount, max two decimal places, not absurdly large.

    Scientific notation («1e3») is rejected: a sum in a contract must
    be written out plainly, and «1e3»/«1E+3» is not a plain amount.
    """
    if isinstance(value, str) and "e" in value.lower():
        return False
    try:
        from decimal import Decimal, InvalidOperation

        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return False
    if "e" in str(d).lower():
        return False
    if d <= 0 or d >= Decimal("1000000000000"):
        return False
    return d == d.quantize(Decimal("0.01"))


def validate_snils(snils: str) -> bool:
    """Check SNILS checksum (11 digits)."""
    if not isinstance(snils, str):
        return False
    s = re.sub(r"\D", "", snils)
    if len(s) != 11:
        return False
    total = sum(int(d) * (9 - i) for i, d in enumerate(s[:9]))
    check = total % 101
    if check == 100:
        check = 0
    return check == int(s[9:])


def validate_passport(value: str) -> bool:
    """Russian passport: series (4 digits) + number (6 digits).

    Accepts '00 00 000000', '0000 000000', 'серия 0000 № 000000' and the
    same followed by issuer text ('выдан ...'): the series+number are the
    first 10 digits before any 'выдан' text.
    """
    if not isinstance(value, str):
        return False
    head = re.split(r"(?i)\bвыдан[ао]?\b", value.strip(), maxsplit=1)[0]
    head = re.sub(r"(?i)\b(серия|номер)\b", " ", head)
    head = re.sub(r"[^\d\s\-]", " ", head)
    m = re.search(r"(\d[\d\s\-]*\d)", head)
    if not m:
        return False
    digits = re.sub(r"\D", "", m.group(1))
    # Exactly 10 digits (4 series + 6 number): a longer digit run is
    # a pasted series+number+extra digits, not a valid passport (M-C7).
    return len(digits) == 10


def validate_phone(value: str) -> bool:
    """Russian phone: 11 digits, starts with 7 or 8 (+7 / 8, spaces,
    dashes and brackets allowed)."""
    if not isinstance(value, str):
        return False
    s = re.sub(r"\D", "", value)
    return len(s) == 11 and s[0] in ("7", "8")


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


def validate_email(value: str) -> bool:
    """Basic e-mail shape check (no DNS lookup)."""
    if not isinstance(value, str):
        return False
    return bool(_EMAIL_RE.match(value.strip()))
