from app.validation import (parse_date, validate_date, validate_inn,
                            validate_snils, validate_sum)


def test_inn_legal_entity_valid():
    # 7707083893 — valid 10-digit INN (Sberbank)
    assert validate_inn("7707083893") is True


def test_inn_legal_entity_invalid():
    assert validate_inn("7707083894") is False


def test_inn_individual_valid():
    # 500100732259 — valid 12-digit INN
    assert validate_inn("500100732259") is True


def test_inn_individual_invalid():
    assert validate_inn("500100732258") is False


def test_inn_wrong_length():
    assert validate_inn("12345") is False
    assert validate_inn("1234567890123") is False


def test_dates():
    assert validate_date("27.11.2026") is True
    assert validate_date("2026-11-27") is True
    assert validate_date("31.02.2026") is False
    assert validate_date("not-a-date") is False
    assert parse_date("01.01.2025").isoformat() == "2025-01-01"


def test_sums():
    assert validate_sum("1000.50") is True
    assert validate_sum(0) is False
    assert validate_sum(-5) is False
    assert validate_sum("10.999") is False
    assert validate_sum("abc") is False


def test_snils():
    assert validate_snils("112-233-445 95") is True
    assert validate_snils("112-233-445 96") is False
