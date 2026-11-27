"""Validation helpers: INN (10/12-digit checksum), dates, sums."""
import re
from datetime import date, datetime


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
    """Positive amount, max two decimal places, not absurdly large."""
    try:
        from decimal import Decimal, InvalidOperation

        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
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
