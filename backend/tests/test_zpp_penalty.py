"""Калькулятор неустойки по ЗоЗПП (идея #16).

Проверяются: ручной пересчёт обоих режимов (ст. 23 — 1% цены
товара, ст. 23.1 — 0,5% предоплаты), потолок суммы неустойки
(ФЗ № 500-ФЗ от 28.12.2025, с 01.02.2026 — только для ст. 23;
для ст. 23.1 потолок равен предоплате и действует всегда),
переходный период (период целиком до 01.02.2026 — без потолка),
округление до копейки (вниз, вверх, ровно полкопейки),
валидация (422) и сквозной расчёт через API.

Все ожидаемые суммы посчитаны вручную по формуле
неустойка = база × ставка × дни, день начала и день исполнения
включаются в расчёт. Текст закона сверен 2026-11-29 с официальным
текстом ФЗ № 500-ФЗ на kremlin.ru (acts/bank/52788) и разборами
moluch.ru, pgplaw.ru, belgorod-r31.gosweb.gosuslugi.ru.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.zpp_penalty import (
    CAP_EFFECTIVE_FROM,
    MODES,
    _round_kopecks,
    calculate,
)

D = Decimal


# --- Ст. 23: 1% цены товара ---

def test_article23_one_month():
    # 100 000 × 1% × 31 = 31 000,00. Потолок (уплачено = цене) не задет.
    r = calculate("article23", D("100000"), date(2026, 8, 1),
                  date(2026, 8, 31))
    assert r["total_penalty"] == D("31000.00")
    assert r["raw_penalty"] == D("31000.00")
    assert r["cap"] == D("100000")
    assert r["cap_applied"] is False
    assert r["total_with_refund"] == D("131000.00")
    assert r["days"] == 31
    assert r["rate"] == D("1")
    assert r["paid"] == D("100000")


def test_article23_single_day():
    # 100 000 × 1% × 1 = 1 000,00.
    r = calculate("article23", D("100000"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["days"] == 1
    assert r["total_penalty"] == D("1000.00")
    assert r["total_with_refund"] == D("101000.00")


def test_article23_cap_binds():
    # 100 000, 01.08–28.12.2026 (150 дней): без потолка 150 000,
    # но с 01.02.2026 неустойка не может превышать уплаченное
    # (ФЗ № 500-ФЗ) — итог 100 000.
    r = calculate("article23", D("100000"), date(2026, 8, 1),
                  date(2026, 12, 28))
    assert r["days"] == 150
    assert r["raw_penalty"] == D("150000.00")
    assert r["cap"] == D("100000")
    assert r["cap_applied"] is True
    assert r["total_penalty"] == D("100000.00")
    assert r["total_with_refund"] == D("200000.00")


def test_article23_cap_uses_paid_not_price():
    # Цена 200 000, уплачено 50 000, 31 день: без потолка 62 000,
    # потолок — уплаченные 50 000.
    r = calculate("article23", D("200000"), date(2026, 8, 1),
                  date(2026, 8, 31), paid=D("50000"))
    assert r["raw_penalty"] == D("62000.00")
    assert r["cap"] == D("50000")
    assert r["cap_applied"] is True
    assert r["total_penalty"] == D("50000.00")
    assert r["total_with_refund"] == D("100000.00")


def test_article23_period_before_cap_no_cap():
    # Период целиком до 01.02.2026: 100 000, 01.08–28.12.2025
    # (150 дней) — потолка тогда не было, итог 150 000.
    r = calculate("article23", D("100000"), date(2025, 8, 1),
                  date(2025, 12, 28))
    assert r["days"] == 150
    assert r["raw_penalty"] == D("150000.00")
    assert r["cap"] is None
    assert r["cap_applied"] is False
    assert r["total_penalty"] == D("150000.00")


def test_article23_straddling_period_cap_applies():
    # Период через 01.02.2026: 01.12.2025–29.04.2026 (150 дней),
    # без потолка 150 000 — потолок применяется, итог 100 000.
    r = calculate("article23", D("100000"), date(2025, 12, 1),
                  date(2026, 4, 29))
    assert r["days"] == 150
    assert r["raw_penalty"] == D("150000.00")
    assert r["cap"] == D("100000")
    assert r["cap_applied"] is True
    assert r["total_penalty"] == D("100000.00")


def test_article23_exactly_100_days_no_cap_bind():
    # 100 дней — ровно цена товара: 100 000 × 1% × 100 = 100 000,
    # потолок не задет (равенство — не превышение).
    r = calculate("article23", D("100000"), date(2026, 8, 1),
                  date(2026, 11, 8))
    assert r["days"] == 100
    assert r["total_penalty"] == D("100000.00")
    assert r["cap_applied"] is False


# --- Ст. 23.1: 0,5% предоплаты ---

def test_article231_one_month():
    # 100 000 × 0,5% × 31 = 15 500,00.
    r = calculate("article23-1", D("100000"), date(2026, 8, 1),
                  date(2026, 8, 31))
    assert r["total_penalty"] == D("15500.00")
    assert r["raw_penalty"] == D("15500.00")
    assert r["cap"] == D("100000")
    assert r["cap_applied"] is False
    assert r["total_with_refund"] == D("115500.00")
    assert r["days"] == 31
    assert r["rate"] == D("0.5")
    assert r["paid"] is None


def test_article231_single_day():
    # 100 000 × 0,5% × 1 = 500,00.
    r = calculate("article23-1", D("100000"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["days"] == 1
    assert r["total_penalty"] == D("500.00")


def test_article231_cap_binds():
    # 100 000, 01.08.2026–07.04.2027 (250 дней): без потолка
    # 125 000, но неустойка не может превышать предоплату.
    r = calculate("article23-1", D("100000"), date(2026, 8, 1),
                  date(2027, 4, 7))
    assert r["days"] == 250
    assert r["raw_penalty"] == D("125000.00")
    assert r["cap"] == D("100000")
    assert r["cap_applied"] is True
    assert r["total_penalty"] == D("100000.00")
    assert r["total_with_refund"] == D("200000.00")


def test_article231_exactly_200_days_no_cap_bind():
    # 200 дней — ровно предоплата: 100 000 × 0,5% × 200 = 100 000.
    r = calculate("article23-1", D("100000"), date(2026, 8, 1),
                  date(2027, 2, 16))
    assert r["days"] == 200
    assert r["total_penalty"] == D("100000.00")
    assert r["cap_applied"] is False


# --- Округление ---

def test_rounding_half_kopeck_up():
    # 100,50 × 1% × 1 = 1,005 ровно: полкопейки — вверх.
    assert _round_kopecks(D("1.005")) == D("1.01")
    assert _round_kopecks(D("1.004")) == D("1.00")
    r = calculate("article23", D("100.50"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["total_penalty"] == D("1.01")


def test_rounding_down():
    # 100,49 × 1% × 1 = 1,0049 -> 1,00.
    r = calculate("article23", D("100.49"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["total_penalty"] == D("1.00")


def test_rounding_article231_half_kopeck():
    # 101 × 0,5% × 1 = 0,505 ровно -> 0,51; 100,50 × 0,5% = 0,5025
    # -> 0,50.
    r = calculate("article23-1", D("101"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["total_penalty"] == D("0.51")
    r = calculate("article23-1", D("100.50"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["total_penalty"] == D("0.50")


def test_amount_with_kopecks():
    # 100 000,50 × 1% × 1 = 1 000,005 -> 1 000,01.
    r = calculate("article23", D("100000.50"), date(2026, 8, 3),
                  date(2026, 8, 3))
    assert r["total_penalty"] == D("1000.01")
    assert r["total_with_refund"] == D("101000.51")


# --- Метаданные режимов ---

def test_modes_metadata():
    assert set(MODES) == {"article23", "article23-1"}
    assert MODES["article23"]["rate"] == D("1")
    assert MODES["article23-1"]["rate"] == D("0.5")
    assert CAP_EFFECTIVE_FROM == date(2026, 2, 1)


# --- Ошибки на уровне чистой логики ---

def test_unknown_mode_raises():
    with pytest.raises(ValueError, match="mode"):
        calculate("article99", D("100000"), date(2026, 8, 1),
                  date(2026, 8, 31))


def test_zero_or_negative_amount_raises():
    for bad in (D("0"), D("-100")):
        with pytest.raises(ValueError):
            calculate("article23", bad, date(2026, 8, 1),
                      date(2026, 8, 31))
        with pytest.raises(ValueError):
            calculate("article23-1", bad, date(2026, 8, 1),
                      date(2026, 8, 31))


def test_more_than_two_decimal_places_raises():
    with pytest.raises(ValueError):
        calculate("article23", D("100.005"), date(2026, 8, 1),
                  date(2026, 8, 31))


def test_end_before_start_raises():
    # 0 дней не существует: end < start — ошибка, минимум — 1 день.
    with pytest.raises(ValueError):
        calculate("article23", D("100000"), date(2026, 8, 31),
                  date(2026, 8, 1))


def test_non_finite_amount_raises_value_error():
    """M-C3 (как в interest395): NaN/Infinity — ValueError, т.е. 422,
    а не 500."""
    for bad in (D("NaN"), D("Infinity"), D("-Infinity")):
        with pytest.raises(ValueError):
            calculate("article23", bad, date(2026, 8, 1),
                      date(2026, 8, 31))


def test_huge_amount_raises_value_error():
    with pytest.raises(ValueError):
        calculate("article23", D("1E+308"), date(2026, 8, 1),
                  date(2026, 8, 31))
    with pytest.raises(ValueError):
        calculate("article23", D("1000000000001"), date(2026, 8, 1),
                  date(2026, 8, 31))
    # Ровно на границе считается.
    r = calculate("article23", D("1000000000000"), date(2026, 8, 1),
                  date(2026, 8, 1))
    assert r["total_penalty"] > 0


def test_bad_paid_raises():
    with pytest.raises(ValueError):
        calculate("article23", D("100000"), date(2026, 8, 1),
                  date(2026, 8, 31), paid=D("0"))
    with pytest.raises(ValueError):
        calculate("article23", D("100000"), date(2026, 8, 1),
                  date(2026, 8, 31), paid=D("-5000"))


# --- API ---

def test_get_zpp_penalty_info(client):
    r = client.get("/api/zpp-penalty")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "2300-1" in data["article"]
    assert "500-ФЗ" in data["amendment"]
    assert "17" in data["plenum"]
    assert data["verified"] == "2026-11-29"
    assert data["cap_effective_from"] == "2026-02-01"
    assert [m["id"] for m in data["modes"]] == [
        "article23", "article23-1"]
    assert [m["rate"] for m in data["modes"]] == [1, 0.5]
    assert "1%" in data["modes"][0]["formula"]
    assert "0,5%" in data["modes"][1]["formula"]


def test_calculate_e2e_article23(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100000,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_penalty"] == 31000
    assert data["raw_penalty"] == 31000
    assert data["cap_applied"] is False
    assert data["total_with_refund"] == 131000
    assert data["days"] == 31
    assert "500-ФЗ" in data["note"]


def test_calculate_e2e_article23_cap(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100000,
        "start_date": "2026-08-01", "end_date": "2026-12-28",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["raw_penalty"] == 150000
    assert data["total_penalty"] == 100000
    assert data["cap_applied"] is True


def test_calculate_e2e_article23_paid(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 200000, "paid": 50000,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_penalty"] == 50000
    assert data["total_with_refund"] == 100000


def test_calculate_e2e_article231(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23-1", "amount": 100000,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_penalty"] == 15500
    assert data["total_with_refund"] == 115500
    assert data["days"] == 31
    assert "23.1" in data["note"]


def test_calculate_e2e_mode_aliases(client):
    # "23" и "23.1", разный регистр — тот же режим.
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "23", "amount": 100000,
        "start_date": "2026-08-03", "end_date": "2026-08-03",
    })
    assert r.status_code == 200, r.text
    assert r.json()["total_penalty"] == 1000
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": " ARTICLE23-1 ", "amount": 100000,
        "start_date": "2026-08-03", "end_date": "2026-08-03",
    })
    assert r.status_code == 200, r.text
    assert r.json()["total_penalty"] == 500


def test_calculate_unknown_mode_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article99", "amount": 100000,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_negative_amount_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": -100,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_zero_amount_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 0,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_bool_amount_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": True,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_too_many_decimals_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100.005,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_end_before_start_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100000,
        "start_date": "2026-08-31", "end_date": "2026-08-01",
    })
    assert r.status_code == 422, r.text


def test_calculate_bad_date_format_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100000,
        "start_date": "01.08.2026", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_missing_field_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100000,
        "start_date": "2026-08-01",
    })
    assert r.status_code == 422, r.text


def test_calculate_nan_amount_422(client):
    """M-C3 end-to-end: NaN / Infinity / huge amounts are 422, not 500."""
    for bad in ("NaN", "Infinity", "1E+308"):
        r = client.post("/api/zpp-penalty/calculate", json={
            "mode": "article23", "amount": bad,
            "start_date": "2026-08-01", "end_date": "2026-08-31"})
        assert r.status_code == 422, (bad, r.text)


def test_calculate_bad_paid_422(client):
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 100000, "paid": 0,
        "start_date": "2026-08-01", "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_zpp_penalty_public_no_auth(client):
    # Публичный эндпоинт: без куки/токена справка и расчёт доступны.
    assert client.get("/api/zpp-penalty").status_code == 200
    r = client.post("/api/zpp-penalty/calculate", json={
        "mode": "article23", "amount": 50000,
        "start_date": "2026-08-01", "end_date": "2026-08-10",
    })
    assert r.status_code == 200, r.text
    # 50 000 × 1% × 10 = 5 000,00.
    assert r.json()["total_penalty"] == 5000
