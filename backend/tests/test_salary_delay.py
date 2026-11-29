"""Калькулятор компенсации за задержку зарплаты (идея #20).

Проверяются: ручной пересчёт одного сегмента и периода через смену
ставки, граничные даты (день смены ставки, 02.10.2016, выплата в срок
и раньше срока), округление до копейки (вниз, ровно полкопейки —
вверх), валидация (422) и сквозной расчёт через API.

Все ожидаемые суммы посчитаны вручную по формуле
компенсация = сумма × ключевая ставка / 150 × число дней задержки,
первый день задержки — день после установленного срока выплаты,
день фактического расчёта включается (ст. 236 ТК РФ).
"""
from datetime import date
from decimal import Decimal

import pytest

from app.salary_delay import DIVISOR, MIN_DUE_DATE, calculate, info, rate_on

D = Decimal


# --- Один сегмент, одна ставка ---

def test_single_segment_one_month():
    # 100 000 × 14% / 150 × 30 = 2 800,00 ровно.
    r = calculate(D("100000"), date(2026, 8, 1), date(2026, 8, 31))
    assert r["total_compensation"] == D("2800.00")
    assert r["total_due"] == D("102800.00")
    assert r["days"] == 30
    assert len(r["segments"]) == 1
    seg = r["segments"][0]
    assert seg["from"] == "2026-08-02"  # первый день задержки
    assert seg["to"] == "2026-08-31"  # день расчёта включается
    assert seg["days"] == 30
    assert seg["rate"] == D("14")
    assert seg["compensation"] == D("2800.00")


def test_single_segment_kopecks_amount():
    # 123 456,78 × 14% / 150 × 30 = 3 456,78984 -> 3 456,79.
    r = calculate(D("123456.78"), date(2026, 10, 1), date(2026, 10, 31))
    assert r["total_compensation"] == D("3456.79")
    assert r["total_due"] == D("126913.57")
    assert r["days"] == 30


def test_single_day():
    # 100 000 × 14% / 150 × 1 = 93,3333 -> 93,33 (округление вниз).
    r = calculate(D("100000"), date(2026, 8, 1), date(2026, 8, 2))
    assert r["days"] == 1
    assert r["total_compensation"] == D("93.33")


def test_half_kopeck_rounds_up():
    # 125 × 15% / 150 × 1 = 0,125 ровно -> 0,13 (полкопейки вверх).
    # 15% — ставка с 23.03.2026: срок выплаты 22.03.2026, расчёт 23.03.2026.
    r = calculate(D("125"), date(2026, 3, 22), date(2026, 3, 23))
    assert r["segments"][0]["rate"] == D("15")
    assert r["total_compensation"] == D("0.13")


# --- Смена ставки внутри периода ---

def test_rate_change_splits_segments():
    # Срок 15.06.2026, расчёт 31.07.2026: 46 дней задержки.
    # 16–21.06: 6 дн. × 14,5% = 580,00;
    # 22.06–26.07: 35 дн. × 14,25% = 3 325,00;
    # 27–31.07: 5 дн. × 14% = 466,67. Итого 4 371,67.
    r = calculate(D("100000"), date(2026, 6, 15), date(2026, 7, 31))
    assert r["days"] == 46
    assert len(r["segments"]) == 3
    assert r["segments"][0] == {
        "from": "2026-06-16", "to": "2026-06-21", "days": 6,
        "rate": D("14.5"), "compensation": D("580.00"),
    }
    assert r["segments"][1] == {
        "from": "2026-06-22", "to": "2026-07-26", "days": 35,
        "rate": D("14.25"), "compensation": D("3325.00"),
    }
    assert r["segments"][2] == {
        "from": "2026-07-27", "to": "2026-07-31", "days": 5,
        "rate": D("14"), "compensation": D("466.67"),
    }
    assert r["total_compensation"] == D("4371.67")
    assert r["total_due"] == D("104371.67")
    # Разбивка в сумме даёт ровно итог.
    assert sum(s["compensation"] for s in r["segments"]) == r["total_compensation"]


def test_rate_change_day_uses_new_rate():
    # День смены ставки (27.07.2026) считается уже по новой ставке 14%.
    assert rate_on(date(2026, 7, 26)) == D("14.25")
    assert rate_on(date(2026, 7, 27)) == D("14")
    r = calculate(D("100000"), date(2026, 7, 25), date(2026, 7, 27))
    assert r["days"] == 2
    assert len(r["segments"]) == 2
    assert r["segments"][0]["rate"] == D("14.25")
    assert r["segments"][1]["rate"] == D("14")


# --- Граница 03.10.2016 (1/150 вместо 1/300) ---

def test_min_due_date_boundary():
    # Срок выплаты 02.10.2016: первый день задержки — 03.10.2016,
    # уже новый порядок. Ставка тогда 10% (с 19.09.2016).
    # 100 000 × 10% / 150 × 29 = 1 933,3333 -> 1 933,33.
    r = calculate(D("100000"), date(2016, 10, 2), date(2016, 10, 31))
    assert r["days"] == 29
    assert r["segments"][0]["rate"] == D("10")
    assert r["total_compensation"] == D("1933.33")


def test_due_before_new_regime_rejected():
    # Срок выплаты 01.10.2016: первый день задержки — 02.10.2016,
    # ещё старый порядок 1/300.
    with pytest.raises(ValueError, match="1/300"):
        calculate(D("100000"), date(2016, 10, 1), date(2016, 10, 31))
    assert MIN_DUE_DATE == date(2016, 10, 2)


# --- Задержки нет ---

def test_paid_on_due_date_no_compensation():
    r = calculate(D("100000"), date(2026, 8, 1), date(2026, 8, 1))
    assert r["days"] == 0
    assert r["segments"] == []
    assert r["total_compensation"] == D("0.00")
    assert r["total_due"] == D("100000")


def test_paid_before_due_date_no_compensation():
    # Выплата раньше срока — тоже не задержка.
    r = calculate(D("100000"), date(2026, 8, 10), date(2026, 8, 1))
    assert r["days"] == 0
    assert r["total_compensation"] == D("0.00")


# --- Валидация сумм ---

def test_zero_amount_rejected():
    with pytest.raises(ValueError, match="больше 0"):
        calculate(D("0"), date(2026, 8, 1), date(2026, 8, 31))


def test_negative_amount_rejected():
    with pytest.raises(ValueError, match="больше 0"):
        calculate(D("-100"), date(2026, 8, 1), date(2026, 8, 31))


def test_three_decimal_places_rejected():
    with pytest.raises(ValueError, match="не более 2 знаков"):
        calculate(D("100.001"), date(2026, 8, 1), date(2026, 8, 31))


def test_nan_amount_rejected():
    with pytest.raises(ValueError, match="конечным числом"):
        calculate(D("NaN"), date(2026, 8, 1), date(2026, 8, 31))


def test_inf_amount_rejected():
    with pytest.raises(ValueError, match="конечным числом"):
        calculate(D("Infinity"), date(2026, 8, 1), date(2026, 8, 31))


def test_huge_amount_rejected():
    with pytest.raises(ValueError, match="не может превышать"):
        calculate(D("1000000000000.01"), date(2026, 8, 1), date(2026, 8, 31))


def test_divisor_is_150():
    assert DIVISOR == D("150")


# --- info() ---

def test_info():
    data = info()
    assert "236" in data["article"]
    assert "150" in data["formula"]
    assert data["min_due_date"] == "2016-10-02"
    assert data["current_rate"] == D("14")
    assert data["current_rate_since"] == "2026-07-27"
    assert data["rates_verified"] == "2026-11-29"
    assert len(data["rates"]) > 50
    assert data["rates"][0]["from"] == "2016-06-14"


# --- API ---

def test_get_salary_delay_info(client):
    r = client.get("/api/salary-delay")
    assert r.status_code == 200
    data = r.json()
    assert "236" in data["article"]
    assert data["current_rate"] == 14


def test_calculate_e2e_single_segment(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 100000,
        "due_date": "2026-08-01",
        "pay_date": "2026-08-31",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["total_compensation"] == 2800.0
    assert data["total_due"] == 102800.0
    assert data["days"] == 30


def test_calculate_e2e_rate_change(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 100000,
        "due_date": "2026-06-15",
        "pay_date": "2026-07-31",
    })
    assert r.status_code == 200
    data = r.json()
    assert data["total_compensation"] == 4371.67
    assert len(data["segments"]) == 3


def test_calculate_e2e_no_delay(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 100000,
        "due_date": "2026-08-01",
        "pay_date": "2026-08-01",
    })
    assert r.status_code == 200
    assert r.json()["total_compensation"] == 0.0


def test_calculate_e2e_kopecks_amount(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 123456.78,
        "due_date": "2026-10-01",
        "pay_date": "2026-10-31",
    })
    assert r.status_code == 200
    assert r.json()["total_compensation"] == 3456.79


def test_calculate_old_regime_422(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 100000,
        "due_date": "2016-10-01",
        "pay_date": "2016-10-31",
    })
    assert r.status_code == 422


def test_calculate_zero_amount_422(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 0,
        "due_date": "2026-08-01",
        "pay_date": "2026-08-31",
    })
    assert r.status_code == 422


def test_calculate_bad_amount_422(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": "abc",
        "due_date": "2026-08-01",
        "pay_date": "2026-08-31",
    })
    assert r.status_code == 422


def test_calculate_bool_amount_422(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": True,
        "due_date": "2026-08-01",
        "pay_date": "2026-08-31",
    })
    assert r.status_code == 422


def test_calculate_bad_date_422(client):
    r = client.post("/api/salary-delay/calculate", json={
        "amount": 100000,
        "due_date": "01.08.2026",
        "pay_date": "2026-08-31",
    })
    assert r.status_code == 422
