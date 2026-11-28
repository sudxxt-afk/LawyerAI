"""Validation helpers — tests against real backend code.

Module under test: backend/app/validation.py (exists).
Plan §9: INN and dates are checked live in the contract questionnaire;
§14: sums are validated before generation.
"""
import pytest

from validation import (
    parse_date,
    validate_date,
    validate_inn,
    validate_snils,
    validate_sum,
)
from qa_reference import make_valid_inn12, make_valid_snils


class TestINN:
    def test_valid_inn10(self, valid_inn10):
        assert validate_inn(valid_inn10) is True

    def test_valid_inn10_with_spaces(self):
        # Module strips non-digits; behaviour is documented here, not assumed.
        assert validate_inn("7707 083893") is True

    def test_wrong_check_digit_inn10(self):
        assert validate_inn("7707083894") is False

    def test_valid_inn12_generated(self, valid_inn12):
        assert len(valid_inn12) == 12
        assert validate_inn(valid_inn12) is True

    def test_wrong_last_digit_inn12(self, valid_inn12):
        bad = valid_inn12[:-1] + ("0" if valid_inn12[-1] != "0" else "1")
        assert validate_inn(bad) is False

    def test_wrong_11th_digit_inn12(self, valid_inn12):
        bad = valid_inn12[:10] + ("0" if valid_inn12[10] != "0" else "1") + valid_inn12[11]
        assert validate_inn(bad) is False

    @pytest.mark.parametrize("bad", [
        "", "123", "123456789", "12345678901", "1234567890123",
        "abcdefghij", "770708389", None, 7707083893,
    ])
    def test_invalid_inn_rejected(self, bad):
        assert validate_inn(bad) is False


class TestDates:
    @pytest.mark.parametrize("good", ["01.01.2025", "29.02.2024", "31.12.2026", "2025-01-01"])
    def test_valid_dates(self, good):
        assert validate_date(good) is True
        assert parse_date(good) is not None

    @pytest.mark.parametrize("bad", [
        "29.02.2023",  # not a leap year
        "31.02.2024", "31.04.2024", "32.01.2024", "00.01.2024",
        "2025-13-01", "2025-02-30", "", "вчера", None,
    ])
    def test_invalid_dates(self, bad):
        assert validate_date(bad) is False
        assert parse_date(bad) is None

    def test_parse_date_returns_date(self):
        d = parse_date("15.03.2026")
        assert (d.year, d.month, d.day) == (2026, 3, 15)


class TestSums:
    @pytest.mark.parametrize("good", [100, "100.00", 0.01, "999999999999.99"])
    def test_valid_sums(self, good):
        assert validate_sum(good) is True

    @pytest.mark.parametrize("bad", [
        0, -5, "0.00", "100.005",  # three decimals
        "abc", None, 10 ** 12,     # absurdly large
    ])
    def test_invalid_sums(self, bad):
        assert validate_sum(bad) is False


class TestSNILS:
    def test_valid_snils_generated(self):
        assert validate_snils(make_valid_snils()) is True

    def test_wrong_check_snils(self):
        good = make_valid_snils()
        bad = good[:-1] + ("0" if good[-1] != "0" else "1")
        assert validate_snils(bad) is False

    def test_short_snils_rejected(self):
        assert validate_snils("123456789") is False
