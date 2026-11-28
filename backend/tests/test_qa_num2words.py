"""Sum-in-words (сумма прописью) — tests against real backend code.

Module under test: backend/app/num2words_ru.py (exists).
Plan §9/§14: sum digits must match sum in words in every generated contract.
"""
import sys
from decimal import Decimal

import pytest

from num2words_ru import number_to_words, plural_form, sum_to_words


class TestNumberToWords:
    @pytest.mark.parametrize("n,expected", [
        (0, "ноль"),
        (1, "один"),
        (2, "два"),
        (5, "пять"),
        (11, "одиннадцать"),
        (19, "девятнадцать"),
        (21, "двадцать один"),
        (100, "сто"),
        (101, "сто один"),
        (111, "сто одиннадцать"),
        (1000, "одна тысяча"),
        (2000, "две тысячи"),
        (5000, "пять тысяч"),
        (21000, "двадцать одна тысяча"),
        (100000, "сто тысяч"),
        (1000000, "один миллион"),
        (2000000, "два миллиона"),
        (5000000, "пять миллионов"),
        (1234567, "один миллион двести тридцать четыре тысячи пятьсот шестьдесят семь"),
        (1000000000, "один миллиард"),
    ])
    def test_number_to_words(self, n, expected):
        assert number_to_words(n) == expected

    def test_feminine_thousands(self):
        # 1/2 тысячи are feminine: одна / две, not один / два.
        assert number_to_words(1000).startswith("одна")
        assert number_to_words(2000).startswith("две")
        assert number_to_words(21000).startswith("двадцать одна")

    def test_negative(self):
        assert number_to_words(-5) == "минус пять"


class TestPluralForm:
    @pytest.mark.parametrize("n,expected", [
        (1, "рубль"), (2, "рубля"), (5, "рублей"), (11, "рублей"),
        (21, "рубль"), (22, "рубля"), (25, "рублей"),
        (101, "рубль"), (111, "рублей"), (0, "рублей"),
    ])
    def test_ruble_forms(self, n, expected):
        assert plural_form(n, ("рубль", "рубля", "рублей")) == expected

    @pytest.mark.parametrize("n,expected", [
        (1, "копейка"), (2, "копейки"), (5, "копеек"),
        (21, "копейка"), (11, "копеек"),
    ])
    def test_kopeck_forms(self, n, expected):
        assert plural_form(n, ("копейка", "копейки", "копеек")) == expected


class TestSumToWords:
    @pytest.mark.parametrize("amount,expected", [
        (0, "Ноль рублей ноль копеек"),
        (1, "Один рубль ноль копеек"),
        (2.50, "Два рубля пятьдесят копеек"),
        (5.05, "Пять рублей пять копеек"),
        (21.10, "Двадцать один рубль десять копеек"),
        (1000, "Одна тысяча рублей ноль копеек"),
        (123.45, "Сто двадцать три рубля сорок пять копеек"),
        (123456.78, "Сто двадцать три тысячи четыреста пятьдесят шесть рублей "
                    "семьдесят восемь копеек"),
        (100000.99, "Сто тысяч рублей девяносто девять копеек"),
        (1000000.01, "Один миллион рублей одна копейка"),
        # Kopecks are feminine: одна/две копейки, not один/два.
        (1.01, "Один рубль одна копейка"),
        (1.02, "Один рубль две копейки"),
        (2.02, "Два рубля две копейки"),
        (21.01, "Двадцать один рубль одна копейка"),
    ])
    def test_sum_to_words(self, amount, expected):
        assert sum_to_words(amount) == expected

    @pytest.mark.parametrize("amount", [100, "100.00", Decimal("100.00"), 100.0])
    def test_input_types_agree(self, amount):
        assert sum_to_words(amount) == "Сто рублей ноль копеек"

    def test_rounding_half_up(self):
        # 123.455 -> 123.46 with ROUND_HALF_UP (banker's rounding would differ).
        assert sum_to_words("123.455") == "Сто двадцать три рубля сорок шесть копеек"

    def test_capitalised_first_letter(self):
        assert sum_to_words(5)[0].isupper()

    def test_invalid_input_raises(self):
        with pytest.raises(Exception):
            sum_to_words("не сумма")

    def test_digits_and_words_agree_for_contract_amounts(self):
        """Property check: for typical contract sums the words contain the
        correct ruble form for that amount (guards digit/word mismatch)."""
        for amount in [1, 2, 5, 11, 21, 101, 1001, 50000, 250000]:
            words = sum_to_words(amount)
            rubles = int(amount)
            expected_form = plural_form(rubles, ("рубль", "рубля", "рублей"))
            assert expected_form in words, (amount, words)
