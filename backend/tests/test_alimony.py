"""Калькулятор алиментов и неустойки за их просрочку (идея #21).

Проверяются: доли по ст. 81 СК РФ (1/4, 1/3, 1/2 — в том числе
сверка с примером «зарплата 80 000 ₽ после НДФЛ — 69 600 ₽»:
17 400 / 23 200 / 34 800 ₽), округление до копейки (вниз, ровно
полкопейки — вверх), неустойка 0,1% в день по ст. 115 СК РФ
(примеры из разборов: 15 000 ₽ × 0,1% × 200 дней = 3 000 ₽;
60 000 ₽ × 0,1% × 30 дней = 1 800 ₽), граница 10.08.2018
(до этой даты ставка была 0,5%), отсутствие просрочки,
валидация (422) и сквозной расчёт через API.

Все ожидаемые суммы посчитаны вручную по формулам:
алименты = доход после НДФЛ × доля; неустойка = сумма платежа
× 0,001 × число дней просрочки, первый день просрочки — день
после даты платежа, день расчёта включается (Пленум ВС № 56,
п. 64).
"""
from datetime import date
from decimal import Decimal

import pytest

from app.alimony import (
    MAX_CHILDREN,
    MIN_PENALTY_DATE,
    PENALTY_RATE,
    calculate,
    info,
    share_for,
)

D = Decimal


# --- Доли по ст. 81 СК РФ ---

def test_shares():
    assert str(share_for(1)) == "1/4"
    assert str(share_for(2)) == "1/3"
    assert str(share_for(3)) == "1/2"
    assert str(share_for(10)) == "1/2"


def test_one_child_after_ndfl():
    # 80 000 ₽ зарплаты после НДФЛ — 69 600 ₽; 1/4 = 17 400,00.
    r = calculate(D("69600"), 1)
    assert r["share"] == "1/4"
    assert r["monthly_amount"] == D("17400.00")
    assert r["per_child"] == D("17400.00")
    assert r["total_penalty"] == D("0.00")
    assert r["total_debt"] == D("0.00")
    assert r["total_due"] == D("0.00")
    assert r["arrears"] == []


def test_two_children_after_ndfl():
    # 69 600 / 3 = 23 200,00; на ребёнка — 11 600,00.
    r = calculate(D("69600"), 2)
    assert r["share"] == "1/3"
    assert r["monthly_amount"] == D("23200.00")
    assert r["per_child"] == D("11600.00")


def test_three_children_after_ndfl():
    # 69 600 / 2 = 34 800,00; на ребёнка — 11 600,00.
    r = calculate(D("69600"), 3)
    assert r["share"] == "1/2"
    assert r["monthly_amount"] == D("34800.00")
    assert r["per_child"] == D("11600.00")


def test_four_children_same_share_as_three():
    # Доля больше не растёт: 4+ детей — тоже 1/2.
    r = calculate(D("69600"), 4)
    assert r["share"] == "1/2"
    assert r["monthly_amount"] == D("34800.00")
    assert r["per_child"] == D("8700.00")


def test_two_children_rounding_down():
    # 100 000 / 3 = 33 333,3333 -> 33 333,33; на ребёнка
    # 33 333,33 / 2 = 16 666,665 -> 16 666,67 (полкопейки вверх).
    r = calculate(D("100000"), 2)
    assert r["monthly_amount"] == D("33333.33")
    assert r["per_child"] == D("16666.67")


def test_half_kopeck_rounds_up():
    # 100 000,50 / 4 = 25 000,125 -> 25 000,13.
    r = calculate(D("100000.50"), 1)
    assert r["monthly_amount"] == D("25000.13")
    # 0,10 / 3 = 0,0333 -> 0,03; 0,03 / 2 = 0,015 -> 0,02.
    r = calculate(D("0.10"), 2)
    assert r["monthly_amount"] == D("0.03")
    assert r["per_child"] == D("0.02")


# --- Неустойка 0,1% в день по ст. 115 СК РФ ---

def test_penalty_published_example_200_days():
    # 15 000 × 0,1% × 200 = 3 000,00 (пример из разбора advokat39).
    # 01.01.2026 -> 19.07.2026: (19.07 - 01.01).days + 1 = 200.
    r = calculate(D("69600"), 1, [
        {"amount": D("15000"), "start_date": date(2026, 1, 1),
         "end_date": date(2026, 7, 19)},
    ])
    assert len(r["arrears"]) == 1
    item = r["arrears"][0]
    assert item["days"] == 200
    assert item["penalty_rate"] == D("0.001")
    assert item["penalty"] == D("3000.00")
    assert r["total_penalty"] == D("3000.00")
    assert r["total_debt"] == D("15000")
    assert r["total_due"] == D("18000.00")


def test_penalty_published_example_30_days():
    # 60 000 × 0,1% × 30 = 1 800,00.
    r = calculate(D("69600"), 1, [
        {"amount": D("60000"), "start_date": date(2026, 8, 1),
         "end_date": date(2026, 8, 30)},
    ])
    assert r["arrears"][0]["days"] == 30
    assert r["arrears"][0]["penalty"] == D("1800.00")


def test_penalty_single_day():
    # 10 000 × 0,1% × 1 = 10,00.
    r = calculate(D("50000"), 1, [
        {"amount": D("10000"), "start_date": date(2026, 8, 15),
         "end_date": date(2026, 8, 15)},
    ])
    assert r["arrears"][0]["days"] == 1
    assert r["arrears"][0]["penalty"] == D("10.00")


def test_penalty_half_kopeck_rounds_up():
    # 5 × 0,1% × 1 = 0,005 -> 0,01; 15 × 0,1% × 1 = 0,015 -> 0,02.
    r = calculate(D("50000"), 1, [
        {"amount": D("5"), "start_date": date(2026, 8, 15),
         "end_date": date(2026, 8, 15)},
        {"amount": D("15"), "start_date": date(2026, 8, 15),
         "end_date": date(2026, 8, 15)},
    ])
    assert r["arrears"][0]["penalty"] == D("0.01")
    assert r["arrears"][1]["penalty"] == D("0.02")
    assert r["total_penalty"] == D("0.03")


def test_penalty_multiple_arrears_sum():
    # 10 000 × 0,1% × 10 = 100,00; 20 000 × 0,1% × 31 = 620,00.
    r = calculate(D("50000"), 2, [
        {"amount": D("10000"), "start_date": date(2026, 8, 1),
         "end_date": date(2026, 8, 10)},
        {"amount": D("20000"), "start_date": date(2026, 8, 1),
         "end_date": date(2026, 8, 31)},
    ])
    assert r["arrears"][0]["penalty"] == D("100.00")
    assert r["arrears"][1]["penalty"] == D("620.00")
    assert r["total_penalty"] == D("720.00")
    assert r["total_debt"] == D("30000")
    assert r["total_due"] == D("30720.00")
    # Разбивка в сумме даёт ровно итог.
    assert sum(i["penalty"] for i in r["arrears"]) == r["total_penalty"]


def test_penalty_no_delay_when_end_before_start():
    # День расчёта раньше первого дня просрочки — не ошибка.
    r = calculate(D("50000"), 1, [
        {"amount": D("10000"), "start_date": date(2026, 8, 10),
         "end_date": date(2026, 8, 9)},
    ])
    assert r["arrears"][0]["days"] == 0
    assert r["arrears"][0]["penalty"] == D("0.00")
    assert r["total_penalty"] == D("0.00")
    assert r["total_due"] == D("10000")


# --- Граница 10.08.2018 (0,5% вместо 0,1%) ---

def test_min_penalty_date_boundary():
    # Первый день просрочки 10.08.2018: уже новый порядок 0,1%.
    r = calculate(D("50000"), 1, [
        {"amount": D("10000"), "start_date": date(2018, 8, 10),
         "end_date": date(2018, 8, 10)},
    ])
    assert r["arrears"][0]["penalty"] == D("10.00")


def test_penalty_before_new_regime_rejected():
    # Первый день просрочки 09.08.2018: ещё старый порядок 0,5%.
    with pytest.raises(ValueError, match="0,5%"):
        calculate(D("50000"), 1, [
            {"amount": D("10000"), "start_date": date(2018, 8, 9),
             "end_date": date(2018, 8, 31)},
        ])
    assert MIN_PENALTY_DATE == date(2018, 8, 10)
    assert PENALTY_RATE == D("0.001")


# --- Валидация ---

def test_zero_income_rejected():
    with pytest.raises(ValueError, match="больше 0"):
        calculate(D("0"), 1)


def test_negative_income_rejected():
    with pytest.raises(ValueError, match="больше 0"):
        calculate(D("-100"), 1)


def test_three_decimal_places_rejected():
    with pytest.raises(ValueError, match="не более 2 знаков"):
        calculate(D("100.001"), 1)


def test_nan_income_rejected():
    with pytest.raises(ValueError, match="конечным числом"):
        calculate(D("NaN"), 1)


def test_inf_income_rejected():
    with pytest.raises(ValueError, match="конечным числом"):
        calculate(D("Infinity"), 1)


def test_huge_income_rejected():
    with pytest.raises(ValueError, match="не может превышать"):
        calculate(D("1000000000000.01"), 1)


def test_zero_children_rejected():
    with pytest.raises(ValueError, match="от 1 до"):
        calculate(D("50000"), 0)


def test_too_many_children_rejected():
    with pytest.raises(ValueError, match="от 1 до"):
        calculate(D("50000"), MAX_CHILDREN + 1)


def test_bool_children_rejected():
    with pytest.raises(ValueError, match="целым числом"):
        calculate(D("50000"), True)


def test_zero_arrears_amount_rejected():
    with pytest.raises(ValueError, match="больше 0"):
        calculate(D("50000"), 1, [
            {"amount": D("0"), "start_date": date(2026, 8, 1),
             "end_date": date(2026, 8, 31)},
        ])


# --- info() ---

def test_info():
    data = info()
    assert "81" in data["article"]
    assert "115" in data["article"]
    assert "56" in data["plenum"]
    assert data["penalty_rate"] == D("0.001")
    assert data["min_penalty_date"] == "2018-08-10"
    assert data["shares"] == [
        {"children_count": 1, "share": "1/4", "percent": 25},
        {"children_count": 2, "share": "1/3", "percent": 33.33},
        {"children_count": 3, "share": "1/2", "percent": 50},
    ]


# --- API ---

def test_get_alimony_info(client):
    r = client.get("/api/alimony")
    assert r.status_code == 200
    data = r.json()
    assert "81" in data["article"]
    assert data["penalty_rate"] == 0.001
    assert data["shares"][1]["share"] == "1/3"


def test_calculate_e2e_shares(client):
    r = client.post("/api/alimony/calculate", json={
        "income": 69600, "children_count": 2,
    })
    assert r.status_code == 200
    data = r.json()
    assert data["monthly_amount"] == 23200.0
    assert data["per_child"] == 11600.0
    assert data["share"] == "1/3"
    assert data["total_penalty"] == 0.0


def test_calculate_e2e_with_arrears(client):
    r = client.post("/api/alimony/calculate", json={
        "income": 69600, "children_count": 1,
        "arrears": [{"amount": 15000, "start_date": "2026-01-01",
                     "end_date": "2026-07-19"}],
    })
    assert r.status_code == 200
    data = r.json()
    assert data["arrears"][0]["days"] == 200
    assert data["total_penalty"] == 3000.0
    assert data["total_due"] == 18000.0


def test_calculate_old_regime_422(client):
    r = client.post("/api/alimony/calculate", json={
        "income": 50000, "children_count": 1,
        "arrears": [{"amount": 10000, "start_date": "2018-08-09",
                     "end_date": "2018-08-31"}],
    })
    assert r.status_code == 422


def test_calculate_zero_income_422(client):
    r = client.post("/api/alimony/calculate", json={
        "income": 0, "children_count": 1,
    })
    assert r.status_code == 422


def test_calculate_zero_children_422(client):
    r = client.post("/api/alimony/calculate", json={
        "income": 50000, "children_count": 0,
    })
    assert r.status_code == 422


def test_calculate_bad_income_422(client):
    r = client.post("/api/alimony/calculate", json={
        "income": "abc", "children_count": 1,
    })
    assert r.status_code == 422


def test_calculate_bool_income_422(client):
    r = client.post("/api/alimony/calculate", json={
        "income": True, "children_count": 1,
    })
    assert r.status_code == 422


def test_calculate_bad_date_422(client):
    r = client.post("/api/alimony/calculate", json={
        "income": 50000, "children_count": 1,
        "arrears": [{"amount": 10000, "start_date": "2026-13-01",
                     "end_date": "2026-08-31"}],
    })
    assert r.status_code == 422
