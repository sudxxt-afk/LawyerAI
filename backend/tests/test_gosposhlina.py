"""Калькулятор госпошлины (идея #14).

Проверяются: границы каждой ступени обеих шкал (порог −1, порог,
порог +1), фиксированные пошлины, максимум 900 000 ₽ (СОЮ) и
10 000 000 ₽ (арбитраж), округление до полных рублей (п. 6 ст. 52
НК РФ), 422 на неверные входные данные, список видов и сквозной
расчёт через API.

Ставки — НК РФ ст. 333.19 и 333.21 в ред. ФЗ № 259-ФЗ от 08.08.2024.
"""
import pytest

from app.gosposhlina import (
    GOSPOSHLINA_KINDS,
    _format_rate,
    calculate,
)
from fractions import Fraction


# --- Суд общей юрисдикции (ст. 333.19 п. 1 пп. 1) ---

def test_general_min_amount():
    assert calculate("property-general", 1)["fee"] == 4_000


@pytest.mark.parametrize("amount,expected", [
    (99_999, 4_000),
    (100_000, 4_000),
    (100_001, 4_000),  # 4 000 + 3% от 1 ₽ = 4 000,03 -> 4 000
    (200_000, 7_000),  # 4 000 + 3% от 100 000
    (299_999, 10_000),  # 4 000 + 5 999,97 = 9 999,97 -> 10 000
    (300_000, 10_000),
    (300_001, 10_000),  # 10 000 + 2,5% от 1 ₽ = 10 000,025 -> 10 000
    (500_000, 15_000),
    (500_001, 15_000),  # 15 000 + 2% от 1 ₽ = 15 000,02 -> 15 000
    (1_000_000, 25_000),
    (1_000_001, 25_000),  # 25 000 + 1% от 1 ₽ = 25 000,01 -> 25 000
    (3_000_000, 45_000),
    (3_000_001, 45_000),  # 45 000 + 0,7% от 1 ₽ = 45 000,007 -> 45 000
    (8_000_000, 80_000),  # 45 000 + 0,7% от 5 000 000
    (8_000_001, 80_000),  # 80 000 + 0,35% от 1 ₽ = 80 000,0035 -> 80 000
    (24_000_000, 136_000),  # 80 000 + 0,35% от 16 000 000
    (24_000_001, 136_000),
    (50_000_000, 214_000),  # 136 000 + 0,3% от 26 000 000
    (50_000_001, 214_000),
    (100_000_000, 314_000),  # 214 000 + 0,2% от 50 000 000
    (100_000_001, 314_000),
])
def test_general_scale_boundaries(amount, expected):
    r = calculate("property-general", amount)
    assert r["fee"] == expected, (amount, r)
    assert r["amount"] == amount
    assert r["max_fee"] == 900_000
    assert r["article"] == "НК РФ, ст. 333.19 п. 1 пп. 1"
    assert sum(b["value"] for b in r["breakdown"]) == expected


def test_general_rounding_down_below_50_kopecks():
    # 4 000 + 3% от 16 ₽ = 4 000,48 -> 4 000 (менее 50 коп. отбрасывается).
    assert calculate("property-general", 100_016)["fee"] == 4_000


def test_general_rounding_up_from_50_kopecks():
    # 4 000 + 3% от 17 ₽ = 4 000,51 -> 4 001 (50 коп. и более — вверх).
    assert calculate("property-general", 100_017)["fee"] == 4_001


def test_general_rounding_note_present():
    r = calculate("property-general", 100_033)  # 4 000,99 -> 4 001
    assert r["fee"] == 4_001
    assert "52" in r["note"]  # ссылка на п. 6 ст. 52 НК РФ


def test_general_just_below_cap():
    # 314 000 + 0,15% от 390 666 000 = 899 999 — на рубль ниже максимума.
    r = calculate("property-general", 490_666_000)
    assert r["fee"] == 899_999
    assert r["max_fee"] == 900_000


def test_general_rounds_up_to_cap_value():
    # 899 999,501 -> 900 000 по округлению, но это ещё не ограничение.
    assert calculate("property-general", 490_666_334)["fee"] == 900_000


def test_general_cap():
    r = calculate("property-general", 600_000_000)
    assert r["fee"] == 900_000
    assert r["max_fee"] == 900_000
    assert "900 000" in r["note"]
    assert sum(b["value"] for b in r["breakdown"]) == 900_000


def test_cap_breakdown_adjustment_row():
    # Контракт, на который опирается фронтенд: при ограничении максимумом
    # breakdown содержит ровно одну строку с ОТРИЦАТЕЛЬНЫМ значением —
    # величину снижения до максимума. Страница рендерит её как
    # «Снижено до максимума на X ₽», а не как голое отрицательное число.
    # СОЮ: без ограничения 314 000 + 0,15% от 500 000 000 = 1 064 000.
    r = calculate("property-general", 600_000_000)
    neg = [b for b in r["breakdown"] if b["value"] < 0]
    assert len(neg) == 1
    assert neg[0]["value"] == 900_000 - 1_064_000 == -164_000
    assert "900 000" in neg[0]["label"]
    assert sum(b["value"] for b in r["breakdown"]) == r["fee"] == 900_000
    # Арбитраж: без ограничения 725 000 + 0,5% от 1 950 000 000 = 10 475 000.
    r = calculate("property-arbitration", 2_000_000_000)
    neg = [b for b in r["breakdown"] if b["value"] < 0]
    assert len(neg) == 1
    assert neg[0]["value"] == 10_000_000 - 10_475_000 == -475_000
    assert "10 000 000" in neg[0]["label"]
    assert sum(b["value"] for b in r["breakdown"]) == r["fee"] == 10_000_000


# --- Арбитражный суд (ст. 333.21 п. 1 пп. 1) ---

def test_arbitration_min_amount():
    assert calculate("property-arbitration", 1)["fee"] == 10_000


@pytest.mark.parametrize("amount,expected", [
    (100_000, 10_000),
    (100_001, 10_000),  # 10 000 + 5% от 1 ₽ = 10 000,05 -> 10 000
    (200_000, 15_000),  # 10 000 + 5% от 100 000
    (999_999, 55_000),  # 10 000 + 44 999,95 = 54 999,95 -> 55 000
    (1_000_000, 55_000),
    (1_000_001, 55_000),  # 55 000 + 3% от 1 ₽ = 55 000,03 -> 55 000
    (10_000_000, 325_000),  # 55 000 + 3% от 9 000 000
    (10_000_001, 325_000),
    (50_000_000, 725_000),  # 325 000 + 1% от 40 000 000
    (50_000_001, 725_000),
    (1_900_000_000, 9_975_000),  # ниже максимума
    (1_905_000_000, 10_000_000),  # ровно максимум, без ограничения
])
def test_arbitration_scale_boundaries(amount, expected):
    r = calculate("property-arbitration", amount)
    assert r["fee"] == expected, (amount, r)
    assert r["max_fee"] == 10_000_000
    assert r["article"] == "НК РФ, ст. 333.21 п. 1 пп. 1"
    assert sum(b["value"] for b in r["breakdown"]) == expected


def test_arbitration_rounding_exactly_50_kopecks_rounds_up():
    # 10 000 + 5% от 10 ₽ = 10 000,50 -> 10 001 (ровно 50 коп. — вверх).
    assert calculate("property-arbitration", 100_010)["fee"] == 10_001


def test_arbitration_cap():
    r = calculate("property-arbitration", 2_000_000_000)
    assert r["fee"] == 10_000_000
    assert "10 000 000" in r["note"]
    assert sum(b["value"] for b in r["breakdown"]) == 10_000_000


# --- Фиксированные пошлины ---

def test_non_property_individual_default():
    r = calculate("non-property")
    assert r["fee"] == 3_000
    assert r["amount"] is None
    assert r["article"] == "НК РФ, ст. 333.19 п. 1 пп. 3"


def test_non_property_legal():
    assert calculate("non-property", payer="legal")["fee"] == 20_000


def test_divorce():
    r = calculate("divorce")
    assert r["fee"] == 5_000
    assert "каждым из супругов" in r["note"]
    assert r["article"] == "НК РФ, ст. 333.19 п. 1 пп. 5"


def test_divorce_payer_and_amount_ignored():
    # У развода одна ставка для всех и нет цены иска.
    assert calculate("divorce", amount=1_000_000, payer="legal")["fee"] == 5_000


def test_appeal_individual_and_legal():
    assert calculate("appeal")["fee"] == 3_000
    assert calculate("appeal", payer="legal")["fee"] == 15_000
    assert calculate("appeal")["article"] == "НК РФ, ст. 333.19 п. 1 пп. 19"


def test_cassation_individual_and_legal():
    assert calculate("cassation")["fee"] == 5_000
    assert calculate("cassation", payer="legal")["fee"] == 20_000
    assert calculate("cassation")["article"] == "НК РФ, ст. 333.19 п. 1 пп. 20"


# --- Ошибки на уровне чистой логики ---

def test_unknown_kind_raises_key_error():
    with pytest.raises(KeyError):
        calculate("no-such-kind", 100_000)


def test_property_without_amount_raises():
    with pytest.raises(ValueError):
        calculate("property-general")
    with pytest.raises(ValueError):
        calculate("property-arbitration", None)


def test_property_zero_or_negative_amount_raises():
    with pytest.raises(ValueError):
        calculate("property-general", 0)
    with pytest.raises(ValueError):
        calculate("property-arbitration", -100)


# --- Форматирование процента (без float) ---

def test_format_rate():
    assert _format_rate(Fraction(3, 100)) == "3%"
    assert _format_rate(Fraction(25, 1000)) == "2,5%"
    assert _format_rate(Fraction(7, 1000)) == "0,7%"
    assert _format_rate(Fraction(35, 10000)) == "0,35%"
    assert _format_rate(Fraction(15, 10000)) == "0,15%"
    assert _format_rate(Fraction(5, 1000)) == "0,5%"


# --- API ---

def test_get_gosposhlina_list_returns_all_kinds(client):
    r = client.get("/api/gosposhlina")
    assert r.status_code == 200, r.text
    kinds = r.json()
    assert len(kinds) == len(GOSPOSHLINA_KINDS) == 6
    by_id = {k["id"]: k for k in kinds}
    assert by_id["property-general"]["needs_amount"] is True
    assert by_id["property-general"]["payers"] is None
    assert by_id["non-property"]["needs_amount"] is False
    assert by_id["non-property"]["payers"] == ["individual", "legal"]
    assert by_id["divorce"]["article"] == "НК РФ, ст. 333.19 п. 1 пп. 5"
    for k in kinds:
        assert k["title"] and k["article"] and k["description"]


def test_calculate_e2e_general_100k(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-general", "amount": 100_000})
    assert r.status_code == 200, r.text
    assert r.json()["fee"] == 4_000


def test_calculate_e2e_general_300k(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-general", "amount": 300_000})
    assert r.status_code == 200, r.text
    assert r.json()["fee"] == 10_000


def test_calculate_e2e_divorce(client):
    r = client.post("/api/gosposhlina/calculate", json={"kind": "divorce"})
    assert r.status_code == 200, r.text
    assert r.json()["fee"] == 5_000


def test_calculate_e2e_arbitration_1m(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-arbitration", "amount": 1_000_000})
    assert r.status_code == 200, r.text
    assert r.json()["fee"] == 55_000


def test_calculate_unknown_kind_422(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "nope", "amount": 100_000})
    assert r.status_code == 422, r.text


def test_calculate_missing_amount_422(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-general"})
    assert r.status_code == 422, r.text


def test_calculate_zero_amount_422(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-general", "amount": 0})
    assert r.status_code == 422, r.text


def test_calculate_negative_amount_422(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-arbitration", "amount": -5})
    assert r.status_code == 422, r.text


def test_calculate_float_amount_422(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "property-general", "amount": 100.5})
    assert r.status_code == 422, r.text


def test_calculate_bad_payer_422(client):
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "non-property", "payer": "company"})
    assert r.status_code == 422, r.text


def test_gosposhlina_public_no_auth(client):
    # Публичный эндпоинт: без куки/токена список и расчёт доступны.
    assert client.get("/api/gosposhlina").status_code == 200
    r = client.post("/api/gosposhlina/calculate",
                    json={"kind": "appeal", "payer": "legal"})
    assert r.status_code == 200, r.text
    assert r.json()["fee"] == 15_000


def test_all_kinds_calculate_without_error(client):
    for k in GOSPOSHLINA_KINDS:
        body = {"kind": k.id}
        if k.needs_amount:
            body["amount"] = 250_000
        if k.payers:
            body["payer"] = "legal"
        r = client.post("/api/gosposhlina/calculate", json=body)
        assert r.status_code == 200, (k.id, r.text)
        assert r.json()["fee"] > 0
