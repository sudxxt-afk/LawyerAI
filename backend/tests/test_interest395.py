"""Калькулятор процентов по ст. 395 ГК РФ (идея #15).

Проверяются: ручной пересчёт одного сегмента и периодов через
смену ставки и границу года, граничные даты (день смены ставки,
01.08.2016, високосный год), округление до копейки (вниз, вверх,
ровно полкопейки), валидация (422) и сквозной расчёт через API.

Все ожидаемые суммы посчитаны вручную по формуле
проценты = долг × ставка × дни / 365 (366 в високосном году),
день начала — первый день просрочки, день оплаты включается
(п. 48 Пленума ВС РФ № 7). Два значения дополнительно сверены
с независимым источником (fondbiz.ru, примеры расчёта по ст. 395).
"""
from datetime import date
from decimal import Decimal

import pytest

from app.interest395 import (
    KEY_RATES,
    MIN_START_DATE,
    _days_in_year,
    _round_kopecks,
    calculate,
    current_rate,
    rate_on,
)

D = Decimal


# --- Один сегмент, одна ставка ---

def test_single_segment_one_month():
    # 100 000 × 14% × 31 / 365 = 434 000 / 365 = 1 189,0410 -> 1 189,04.
    r = calculate(D("100000"), date(2026, 8, 1), date(2026, 8, 31))
    assert r["total_interest"] == D("1189.04")
    assert r["total_due"] == D("101189.04")
    assert r["days"] == 31
    assert len(r["segments"]) == 1
    seg = r["segments"][0]
    assert seg["from"] == "2026-08-01" and seg["to"] == "2026-08-31"
    assert seg["days"] == 31 and seg["rate"] == D("14")
    assert seg["days_in_year"] == 365
    assert seg["interest"] == D("1189.04")


def test_single_day():
    # 100 000 × 14% × 1 / 365 = 14 000 / 365 = 38,3561 -> 38,36.
    r = calculate(D("100000"), date(2026, 8, 3), date(2026, 8, 3))
    assert r["days"] == 1
    assert r["total_interest"] == D("38.36")
    assert r["total_due"] == D("100038.36")


def test_earliest_date_2016_08_01():
    # 100 000 × 10,5% × 31 / 366 (2016 високосный) = 325 500 / 366
    # = 889,3442 -> 889,34. Ставка 10,5% действовала с 14.06.2016.
    r = calculate(D("100000"), date(2016, 8, 1), date(2016, 8, 31))
    assert r["segments"][0]["rate"] == D("10.5")
    assert r["segments"][0]["days_in_year"] == 366
    assert r["total_interest"] == D("889.34")


def test_peak_rate_20_percent_march_2022():
    # 500 000 × 20% × 31 / 365 = 3 100 000 / 365 = 8 493,1506 -> 8 493,15.
    r = calculate(D("500000"), date(2022, 3, 1), date(2022, 3, 31))
    assert r["total_interest"] == D("8493.15")
    assert r["segments"][0]["rate"] == D("20")


def test_amount_with_kopecks():
    # 100 000,50 × 14% × 1 / 365 = 14 000,07 / 365 = 38,3563 -> 38,36.
    r = calculate(D("100000.50"), date(2026, 8, 3), date(2026, 8, 3))
    assert r["total_interest"] == D("38.36")
    assert r["total_due"] == D("100038.86")


# --- Период через смену ставки ---

def test_rate_change_three_segments_2025():
    # 1 000 000, 01.06–31.07.2025: 21% до 08.06, 20% с 09.06, 18% с 28.07.
    # 210 000×8/365 = 4 602,7397 -> 4 602,74;
    # 200 000×49/365 = 26 849,3150 -> 26 849,32;
    # 180 000×4/365 = 1 972,6027 -> 1 972,60. Итого 33 424,66.
    r = calculate(D("1000000"), date(2025, 6, 1), date(2025, 7, 31))
    assert r["days"] == 61
    assert len(r["segments"]) == 3
    assert [(s["days"], s["rate"]) for s in r["segments"]] == [
        (8, D("21")), (49, D("20")), (4, D("18")),
    ]
    assert [s["interest"] for s in r["segments"]] == [
        D("4602.74"), D("26849.32"), D("1972.60"),
    ]
    assert r["total_interest"] == D("33424.66")
    assert r["total_due"] == D("1033424.66")
    # Разбивка в сумме всегда даёт ровно итог.
    assert sum(s["interest"] for s in r["segments"]) == r["total_interest"]


def test_rate_change_day_boundary():
    # 27.07.2025 — последний день ставки 20%, 28.07.2025 — первый день 18%.
    # 365 000×20%×1/365 = 200,00; 365 000×18%×1/365 = 180,00.
    r = calculate(D("365000"), date(2025, 7, 27), date(2025, 7, 28))
    assert len(r["segments"]) == 2
    assert r["segments"][0] == {
        "from": "2025-07-27", "to": "2025-07-27", "days": 1,
        "rate": D("20"), "days_in_year": 365, "interest": D("200.00"),
    }
    assert r["segments"][1]["rate"] == D("18")
    assert r["segments"][1]["interest"] == D("180.00")
    assert r["total_interest"] == D("380.00")


def test_full_leap_year_four_segments_2024():
    # 365 000, весь 2024 (366 дней): 16% 01.01–28.07 (210 дн.),
    # 18% 29.07–15.09 (49 дн.), 19% 16.09–27.10 (42 дн.),
    # 21% 28.10–31.12 (65 дн.).
    # 58 400×210/366 = 33 508,1967 -> 33 508,20;
    # 65 700×49/366 = 8 795,9016 -> 8 795,90;
    # 69 350×42/366 = 7 958,1967 -> 7 958,20;
    # 76 650×65/366 = 13 612,7049 -> 13 612,70. Итого 63 875,00.
    r = calculate(D("365000"), date(2024, 1, 1), date(2024, 12, 31))
    assert r["days"] == 366
    assert len(r["segments"]) == 4
    assert [s["interest"] for s in r["segments"]] == [
        D("33508.20"), D("8795.90"), D("7958.20"), D("13612.70"),
    ]
    assert all(s["days_in_year"] == 366 for s in r["segments"])
    assert r["total_interest"] == D("63875.00")


def test_year_boundary_split():
    # 100 000, 30.12.2023–02.01.2024, ставка 16% весь период, но
    # делитель разный: 2023 — /365, 2024 (високосный) — /366.
    # 16 000×2/365 = 87,6712 -> 87,67; 16 000×2/366 = 87,4316 -> 87,43.
    r = calculate(D("100000"), date(2023, 12, 30), date(2024, 1, 2))
    assert r["days"] == 4
    assert len(r["segments"]) == 2
    assert r["segments"][0]["days_in_year"] == 365
    assert r["segments"][0]["interest"] == D("87.67")
    assert r["segments"][1]["days_in_year"] == 366
    assert r["segments"][1]["interest"] == D("87.43")
    assert r["total_interest"] == D("175.10")


# --- Независимая сверка с опубликованными примерами ---

def test_cross_check_fondbiz_first_period():
    # fondbiz.ru: 300 000 × 7,75% / 365 × 116 = 7 389,04
    # (21.02–16.06.2019, 116 дней включительно).
    r = calculate(D("300000"), date(2019, 2, 21), date(2019, 6, 16))
    assert r["days"] == 116
    assert r["total_interest"] == D("7389.04")


def test_cross_check_fondbiz_second_period():
    # fondbiz.ru: 300 000 × 7,5% / 365 × 34 = 2 095,89
    # (17.06–20.07.2019, 34 дня включительно).
    r = calculate(D("300000"), date(2019, 6, 17), date(2019, 7, 20))
    assert r["days"] == 34
    assert r["total_interest"] == D("2095.89")


# --- Округление ---

def test_rounding_down_below_half_kopeck():
    # 1 000 × 14% × 1 / 365 = 140 / 365 = 0,3835 -> 0,38.
    assert calculate(D("1000"), date(2026, 8, 3), date(2026, 8, 3))[
        "total_interest"] == D("0.38")


def test_rounding_exactly_half_kopeck_rounds_up():
    # 70 445 × 14,25% × 2 / 365 = 20 076,825 / 365 = 55,005 ровно:
    # полкопейки — вверх, а не к чётному (ROUND_HALF_UP).
    assert _round_kopecks(D("55.005")) == D("55.01")
    assert _round_kopecks(D("55.004")) == D("55.00")
    r = calculate(D("70445"), date(2026, 6, 22), date(2026, 6, 23))
    assert r["segments"][0]["rate"] == D("14.25")
    assert r["total_interest"] == D("55.01")


# --- Таблица ставок ---

def test_key_rates_table_covers_period():
    assert len(KEY_RATES) == 54
    assert KEY_RATES[0].effective_from == date(2016, 6, 14)
    assert KEY_RATES[-1] == current_rate()
    # Даты строго возрастают.
    assert all(a.effective_from < b.effective_from
               for a, b in zip(KEY_RATES, KEY_RATES[1:]))
    # Первая запись покрывает 01.08.2016 — начало нового порядка.
    assert KEY_RATES[0].effective_from <= MIN_START_DATE


def test_rate_on_boundaries():
    assert rate_on(date(2016, 8, 1)) == D("10.5")
    assert rate_on(date(2016, 9, 18)) == D("10.5")  # последний день 10,5%
    assert rate_on(date(2016, 9, 19)) == D("10")  # день смены — новая ставка
    assert rate_on(date(2022, 2, 27)) == D("9.5")
    assert rate_on(date(2022, 2, 28)) == D("20")
    assert rate_on(date(2026, 7, 26)) == D("14.25")
    assert rate_on(date(2026, 7, 27)) == D("14")
    assert rate_on(date(2026, 11, 29)) == D("14")


def test_days_in_year():
    assert _days_in_year(2024) == 366
    assert _days_in_year(2020) == 366
    assert _days_in_year(2016) == 366
    assert _days_in_year(2023) == 365
    assert _days_in_year(2025) == 365
    assert _days_in_year(2100) == 365  # вековой невисокосный год


# --- Ошибки на уровне чистой логики ---

def test_zero_or_negative_amount_raises():
    with pytest.raises(ValueError):
        calculate(D("0"), date(2026, 8, 1), date(2026, 8, 31))
    with pytest.raises(ValueError):
        calculate(D("-100"), date(2026, 8, 1), date(2026, 8, 31))


def test_more_than_two_decimal_places_raises():
    with pytest.raises(ValueError):
        calculate(D("100.005"), date(2026, 8, 1), date(2026, 8, 31))


def test_end_before_start_raises():
    with pytest.raises(ValueError):
        calculate(D("100000"), date(2026, 8, 31), date(2026, 8, 1))


def test_start_before_2016_08_01_raises():
    # 31.07.2016 — последний день старого порядка (средние ставки
    # по вкладам): калькулятор такие периоды не считает.
    with pytest.raises(ValueError, match="01.08.2016"):
        calculate(D("100000"), date(2016, 7, 31), date(2016, 8, 31))


def test_start_on_2016_08_01_ok():
    r = calculate(D("100000"), date(2016, 8, 1), date(2016, 8, 1))
    assert r["days"] == 1
    assert r["total_interest"] == D("28.69")  # 10 500 / 366 = 28,6885


def test_non_finite_amount_raises_value_error():
    """M-C3: NaN/Infinity used to raise InvalidOperation/TypeError
    (HTTP 500) — the router only catches ValueError. They are
    ValueError now, i.e. 422."""
    for bad in (D("NaN"), D("Infinity"), D("-Infinity")):
        with pytest.raises(ValueError):
            calculate(bad, date(2026, 8, 1), date(2026, 8, 31))


def test_huge_amount_raises_value_error():
    """M-C3: Decimal("1E+308") used to die in _round_kopecks quantize
    (default context precision 28). Amounts above MAX_AMOUNT are a
    plain ValueError now."""
    with pytest.raises(ValueError):
        calculate(D("1E+308"), date(2026, 8, 1), date(2026, 8, 31))
    with pytest.raises(ValueError):
        calculate(D("1000000000001"), date(2026, 8, 1), date(2026, 8, 31))
    # Exactly at the cap still computes.
    r = calculate(D("1000000000000"), date(2026, 8, 1), date(2026, 8, 1))
    assert r["total_interest"] > 0


def test_calculate_nan_amount_422(client):
    """M-C3 end-to-end: NaN / Infinity / huge amounts are 422, not 500."""
    for bad in ("NaN", "Infinity", "1E+308"):
        r = client.post("/api/interest-395/calculate", json={
            "amount": bad, "start_date": "2026-08-01",
            "end_date": "2026-08-31"})
        assert r.status_code == 422, (bad, r.text)


def test_key_rate_table_is_current():
    """M-T7 staleness guard: the key-rate table must be re-verified
    after every CBR decision, or the calculator silently computes
    with an outdated rate while every other test still passes.

    - RATES_VERIFIED must be recent (60 days): the next CBR meeting
      after the 2026-11-29 verification is 18.12.2026, so this fails
      in late January 2027 if nobody re-checked the table.
    - The last table entry must cover today and be at most 200 days
      old (CBR meets ~8 times a year; a longer gap means the table
      was abandoned).
    - The table must start before MIN_START_DATE, so rate_on() never
      falls back to a rate from before the calculator's range.
    """
    from datetime import date as _date

    from app.interest395 import KEY_RATES, MIN_START_DATE, RATES_VERIFIED

    today = _date.today()
    verified = _date.fromisoformat(RATES_VERIFIED)
    assert (today - verified).days <= 60, (
        f"key-rate table last verified {RATES_VERIFIED} — re-check it "
        "against cbr.ru after the latest CBR decision and update "
        "KEY_RATES + RATES_VERIFIED")
    assert KEY_RATES[0].effective_from <= MIN_START_DATE
    assert KEY_RATES[-1].effective_from <= today
    assert (today - KEY_RATES[-1].effective_from).days <= 200, (
        "key-rate table has no entry from the last 200 days — it is "
        "stale; add the latest CBR decision to KEY_RATES")


# --- API ---

def test_get_interest_395_info(client):
    r = client.get("/api/interest-395")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "395" in data["article"]
    assert "Пленума" in data["plenum"]
    assert data["min_start_date"] == "2016-08-01"
    assert data["current_rate"] == 14
    assert data["current_rate_since"] == "2026-07-27"
    assert len(data["rates"]) == len(KEY_RATES) == 54
    assert data["rates"][0] == {"from": "2016-06-14", "rate": 10.5}
    assert data["rates"][-1] == {"from": "2026-07-27", "rate": 14}
    assert "365" in data["formula"]


def test_calculate_e2e_single_segment(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000, "start_date": "2026-08-01",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_interest"] == 1189.04
    assert data["total_due"] == 101189.04
    assert data["days"] == 31
    assert len(data["segments"]) == 1
    assert "Пленума" in data["note"]


def test_calculate_e2e_rate_change(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 1000000, "start_date": "2025-06-01",
        "end_date": "2025-07-31",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total_interest"] == 33424.66
    assert len(data["segments"]) == 3
    assert [s["rate"] for s in data["segments"]] == [21, 20, 18]


def test_calculate_e2e_kopecks_amount(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000.5, "start_date": "2026-08-03",
        "end_date": "2026-08-03",
    })
    assert r.status_code == 200, r.text
    assert r.json()["total_interest"] == 38.36


def test_calculate_negative_amount_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": -100, "start_date": "2026-08-01",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_zero_amount_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 0, "start_date": "2026-08-01",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_bool_amount_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": True, "start_date": "2026-08-01",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_too_many_decimals_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100.005, "start_date": "2026-08-01",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_end_before_start_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000, "start_date": "2026-08-31",
        "end_date": "2026-08-01",
    })
    assert r.status_code == 422, r.text


def test_calculate_start_before_2016_08_01_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000, "start_date": "2016-07-31",
        "end_date": "2016-08-31",
    })
    assert r.status_code == 422, r.text
    assert "01.08.2016" in r.json()["detail"]


def test_calculate_bad_date_format_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000, "start_date": "01.08.2026",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000, "start_date": "2026-13-01",
        "end_date": "2026-08-31",
    })
    assert r.status_code == 422, r.text


def test_calculate_missing_field_422(client):
    r = client.post("/api/interest-395/calculate", json={
        "amount": 100000, "start_date": "2026-08-01",
    })
    assert r.status_code == 422, r.text


def test_interest_395_public_no_auth(client):
    # Публичный эндпоинт: без куки/токена справка и расчёт доступны.
    assert client.get("/api/interest-395").status_code == 200
    r = client.post("/api/interest-395/calculate", json={
        "amount": 50000, "start_date": "2026-08-01",
        "end_date": "2026-08-10",
    })
    assert r.status_code == 200, r.text
    # 50 000 × 14% × 10 / 365 = 70 000 / 365 = 191,7808 -> 191,78.
    assert r.json()["total_interest"] == 191.78
