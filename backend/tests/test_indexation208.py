"""Калькулятор индексации присуждённых денежных сумм (идея #17).

Проверяются: ручной пересчёт по ст. 208 ГПК РФ (помесячные ИПЦ
Росстата перемножаются; неполный месяц — пропорционально дням
неисполнения; дефляция учитывается и уменьшает сумму),
округление до копейки (полкопейки — вверх), граница года,
високосный февраль, валидация (422) и сквозной расчёт через API.

Все ожидаемые суммы посчитаны вручную по формуле
множитель месяца = 1 + (ИПЦ/100 − 1) × дни/дней_в_месяце,
коэффициент = произведение множителей,
сумма с индексацией = сумма × коэффициент.
Флагманский пример сверен с опубликованным расчётом
mylawyer.club: решение 15.01.2025, исполнение 20.03.2025,
ИПЦ 101,23 / 100,81 / 100,65 → индексация 1 915,58 ₽.
Текст ст. 208 сверен 2026-11-29 с actrf.ru (ред. ФЗ № 98-ФЗ
от 16.04.2022, с изм. ФЗ № 255-ФЗ от 08.08.2024 и ФЗ № 54-ФЗ
от 01.04.2025); метод — Обзор практики ВС РФ от 18.12.2024.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.indexation208 import (
    MAX_AMOUNT,
    _months_in_period,
    calculate,
    info,
)

D = Decimal


def months(*pairs):
    """Удобный конструктор: months(('2025-01', '101.23'), ...)."""
    return [{"month": m, "cpi": D(c)} for m, c in pairs]


# --- Ручной пересчёт ---

def test_flagship_published_example():
    # Опубликованный пример: 100 000 ₽, решение 15.01.2025,
    # исполнение 20.03.2025. Январь: 17 из 31 дня при ИПЦ 101,23 →
    # множитель 1,006745; февраль полный: 1,008100; март: 20 из 31
    # дня при ИПЦ 100,65 → 1,004194. Коэффициент 1,019156.
    r = calculate(D("100000"), date(2025, 1, 15), date(2025, 3, 20),
                  months(("2025-01", "101.23"), ("2025-02", "100.81"),
                         ("2025-03", "100.65")))
    assert r["coefficient"] == D("1.019156")
    assert r["indexed_amount"] == D("101915.58")
    assert r["indexation"] == D("1915.58")
    assert r["days"] == 65  # 17 + 28 + 20
    assert r["months"][0]["multiplier"] == D("1.006745")
    assert r["months"][0]["running_total"] == D("100674.52")
    assert r["months"][1]["multiplier"] == D("1.008100")
    assert r["months"][1]["running_total"] == D("101489.98")
    assert r["months"][2]["multiplier"] == D("1.004194")
    assert r["months"][2]["running_total"] == D("101915.58")
    assert r["months"][0]["days"] == 17
    assert r["months"][0]["days_in_month"] == 31
    assert r["months"][1]["days"] == 28
    assert r["months"][2]["days"] == 20


def test_single_full_month():
    # 100 000 × 100,81% = 100 810,00.
    r = calculate(D("100000"), date(2025, 2, 1), date(2025, 2, 28),
                  months(("2025-02", "100.81")))
    assert r["coefficient"] == D("1.008100")
    assert r["indexed_amount"] == D("100810.00")
    assert r["indexation"] == D("810.00")
    assert r["days"] == 28


def test_single_partial_month():
    # 100 000 × (1 + 0,0123 × 17/31) = 100 674,52.
    r = calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  months(("2025-01", "101.23")))
    assert r["coefficient"] == D("1.006745")
    assert r["indexed_amount"] == D("100674.52")
    assert r["indexation"] == D("674.52")
    assert r["days"] == 17


def test_same_day_decision_and_execution():
    # Один день: 1 + 0,0065 × 1/31 = 1,000210; 100 000 → 100 020,97.
    r = calculate(D("100000"), date(2025, 3, 10), date(2025, 3, 10),
                  months(("2025-03", "100.65")))
    assert r["coefficient"] == D("1.000210")
    assert r["indexed_amount"] == D("100020.97")
    assert r["indexation"] == D("20.97")
    assert r["days"] == 1
    assert r["months"][0]["days"] == 1


def test_deflation_month_reduces_amount():
    # Дефляция учитывается (п. 24 Обзора ВС РФ): 100 000 × 99,80%
    # = 99 800,00; индексация отрицательная — это нормально.
    r = calculate(D("100000"), date(2025, 8, 1), date(2025, 8, 31),
                  months(("2025-08", "99.80")))
    assert r["coefficient"] == D("0.998000")
    assert r["indexed_amount"] == D("99800.00")
    assert r["indexation"] == D("-200.00")


def test_zero_cpi_month_no_change():
    # ИПЦ ровно 100: множитель 1, сумма не меняется.
    r = calculate(D("50000"), date(2025, 5, 1), date(2025, 5, 31),
                  months(("2025-05", "100")))
    assert r["coefficient"] == D("1.000000")
    assert r["indexed_amount"] == D("50000.00")
    assert r["indexation"] == D("0.00")


def test_leap_year_february():
    # Високосный февраль: 29 дней в месяце, все 29 — в периоде.
    r = calculate(D("100000"), date(2024, 2, 1), date(2024, 2, 29),
                  months(("2024-02", "100.50")))
    assert r["months"][0]["days"] == 29
    assert r["months"][0]["days_in_month"] == 29
    assert r["indexed_amount"] == D("100500.00")


def test_year_boundary():
    # 200 000 ₽, 15.12.2025 → 20.01.2026. Декабрь: 17/31 при
    # ИПЦ 100,32 → 1,001755; январь: 20/31 при ИПЦ 101,62 →
    # 1,010452. Коэффициент 1,012225; сумма 202 444,96.
    r = calculate(D("200000"), date(2025, 12, 15), date(2026, 1, 20),
                  months(("2025-12", "100.32"), ("2026-01", "101.62")))
    assert r["coefficient"] == D("1.012225")
    assert r["indexed_amount"] == D("202444.96")
    assert r["indexation"] == D("2444.96")
    assert r["days"] == 37
    assert r["months"][0]["running_total"] == D("200350.97")
    assert r["months"][1]["running_total"] == D("202444.96")


def test_rounding_half_up():
    # 100 × 1,00005 = 100,005 → 100,01 (полкопейки — вверх).
    r = calculate(D("100"), date(2025, 2, 1), date(2025, 2, 28),
                  months(("2025-02", "100.005")))
    assert r["indexed_amount"] == D("100.01")
    assert r["indexation"] == D("0.01")


def test_kopecks_amount():
    # Сумма с копейками: 100 000,50 × 100,81% = 100 810,50
    # (100 000,50 + 810,00405 → 100 810,50405 → до копейки 100 810,50).
    r = calculate(D("100000.50"), date(2025, 2, 1), date(2025, 2, 28),
                  months(("2025-02", "100.81")))
    assert r["indexed_amount"] == D("100810.50")
    assert r["indexation"] == D("810.00")


def test_long_period_many_months():
    # Год целиком: 12 полных месяцев, ИПЦ 100,50 каждый.
    # Коэффициент 1,005^12 = 1,0616778118... → 1,061678.
    r = calculate(D("100000"), date(2025, 1, 1), date(2025, 12, 31),
                  months(*[(f"2025-{m:02d}", "100.50")
                           for m in range(1, 13)]))
    assert r["coefficient"] == D("1.061678")
    assert r["indexed_amount"] == D("106167.78")
    assert r["indexation"] == D("6167.78")
    assert r["days"] == 365
    assert len(r["months"]) == 12


def test_note_mentions_key_rules():
    r = calculate(D("100000"), date(2025, 1, 15), date(2025, 3, 20),
                  months(("2025-01", "101.23"), ("2025-02", "100.81"),
                         ("2025-03", "100.65")))
    assert "208" in r["note"]
    assert "пропорционально дням" in r["note"]
    assert "года со дня исполнения" in r["note"]
    assert "ч. 4 ст. 208" in r["note"]


def test_info_contents():
    data = info()
    assert "208" in data["article"]
    assert "98-ФЗ" in data["editions"]
    assert "35-П" in data["ks_decision"]
    assert "18.12.2024" in data["vs_review"]
    assert data["verified"] == "2026-11-29"
    assert "перемножаются" in data["method"] or "произведение" in data["method"]


def test_months_in_period_helper():
    assert _months_in_period(date(2025, 1, 15), date(2025, 3, 20)) == \
        ["2025-01", "2025-02", "2025-03"]
    assert _months_in_period(date(2025, 12, 15), date(2026, 1, 20)) == \
        ["2025-12", "2026-01"]
    assert _months_in_period(date(2025, 3, 10), date(2025, 3, 10)) == \
        ["2025-03"]


# --- Валидация (логика) ---

def test_execution_before_decision():
    with pytest.raises(ValueError, match="не может быть раньше"):
        calculate(D("100000"), date(2025, 3, 20), date(2025, 1, 15),
                  months(("2025-01", "101.23")))


def test_empty_months():
    with pytest.raises(ValueError, match="не может быть пустым"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31), [])


def test_gap_month():
    # Пропущен февраль.
    with pytest.raises(ValueError, match="ровно календарными месяцами"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 3, 20),
                  months(("2025-01", "101.23"), ("2025-03", "100.65")))


def test_duplicate_month():
    with pytest.raises(ValueError, match="указан дважды"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 2, 10),
                  months(("2025-01", "101.23"), ("2025-01", "101.23"),
                         ("2025-02", "100.81")))


def test_extra_month_outside_period():
    with pytest.raises(ValueError, match="ровно календарными месяцами"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  months(("2025-01", "101.23"), ("2025-02", "100.81")))


def test_unsorted_months():
    with pytest.raises(ValueError, match="ровно календарными месяцами"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 3, 20),
                  months(("2025-02", "100.81"), ("2025-01", "101.23"),
                         ("2025-03", "100.65")))


def test_bad_month_format():
    with pytest.raises(ValueError, match="формате YYYY-MM"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  [{"month": "2025-1", "cpi": D("101.23")}])
    with pytest.raises(ValueError, match="формате YYYY-MM"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  [{"month": "01.2025", "cpi": D("101.23")}])


def test_missing_cpi():
    with pytest.raises(ValueError, match="не указан ИПЦ"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  [{"month": "2025-01"}])


def test_non_dict_month_entry():
    with pytest.raises(ValueError, match="объект"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  ["2025-01"])


@pytest.mark.parametrize("bad_cpi", ["0", "-5", "250"])
def test_bad_cpi_values(bad_cpi):
    with pytest.raises(ValueError, match="ИПЦ"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  months(("2025-01", bad_cpi)))


def test_cpi_too_many_decimals():
    with pytest.raises(ValueError, match="ИПЦ"):
        calculate(D("100000"), date(2025, 1, 15), date(2025, 1, 31),
                  months(("2025-01", "100.12345")))


@pytest.mark.parametrize("bad_amount", ["0", "-100", "1000000000001",
                                        "100.005"])
def test_bad_amounts(bad_amount):
    with pytest.raises(ValueError):
        calculate(D(bad_amount), date(2025, 1, 15), date(2025, 1, 31),
                  months(("2025-01", "101.23")))


def test_max_amount_ok():
    r = calculate(MAX_AMOUNT, date(2025, 2, 1), date(2025, 2, 28),
                  months(("2025-02", "100.00")))
    assert r["indexed_amount"] == MAX_AMOUNT


# --- API (TestClient) ---

def test_api_info_public(client):
    r = client.get("/api/indexation-208")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "208" in data["article"]
    assert data["verified"] == "2026-11-29"


def test_api_calculate_flagship(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "2025-01-15",
        "execution_date": "2025-03-20",
        "months": [
            {"month": "2025-01", "cpi": 101.23},
            {"month": "2025-02", "cpi": 100.81},
            {"month": "2025-03", "cpi": 100.65},
        ],
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["coefficient"] == 1.019156
    assert data["indexed_amount"] == 101915.58
    assert data["indexation"] == 1915.58
    assert data["days"] == 65
    assert len(data["months"]) == 3


def test_api_calculate_string_cpi(client):
    # ИПЦ строкой "101,23" не принимаем — только число; а "101.23"
    # строкой Pydantic приводит к Decimal.
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "2025-02-01",
        "execution_date": "2025-02-28",
        "months": [{"month": "2025-02", "cpi": "100.81"}],
    })
    assert r.status_code == 200, r.text
    assert r.json()["indexed_amount"] == 100810.0


def test_api_public_no_auth(client):
    # Публичный эндпоинт: без куки/токена справка и расчёт доступны.
    assert client.get("/api/indexation-208").status_code == 200
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 50000, "decision_date": "2025-02-01",
        "execution_date": "2025-02-28",
        "months": [{"month": "2025-02", "cpi": 100.81}],
    })
    assert r.status_code == 200, r.text
    # 50 000 × 1,0081 = 50 405,00.
    assert r.json()["indexed_amount"] == 50405.0


def test_api_gap_month_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "2025-01-15",
        "execution_date": "2025-03-20",
        "months": [
            {"month": "2025-01", "cpi": 101.23},
            {"month": "2025-03", "cpi": 100.65},
        ],
    })
    assert r.status_code == 422, r.text


def test_api_bad_cpi_422(client):
    for bad in (0, -5, 250, "abc"):
        r = client.post("/api/indexation-208/calculate", json={
            "amount": 100000, "decision_date": "2025-02-01",
            "execution_date": "2025-02-28",
            "months": [{"month": "2025-02", "cpi": bad}],
        })
        assert r.status_code == 422, (bad, r.text)


def test_api_bool_amount_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": True, "decision_date": "2025-02-01",
        "execution_date": "2025-02-28",
        "months": [{"month": "2025-02", "cpi": 100.81}],
    })
    assert r.status_code == 422, r.text


def test_api_zero_amount_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 0, "decision_date": "2025-02-01",
        "execution_date": "2025-02-28",
        "months": [{"month": "2025-02", "cpi": 100.81}],
    })
    assert r.status_code == 422, r.text


def test_api_end_before_start_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "2025-03-20",
        "execution_date": "2025-01-15",
        "months": [{"month": "2025-01", "cpi": 101.23}],
    })
    assert r.status_code == 422, r.text


def test_api_empty_months_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "2025-02-01",
        "execution_date": "2025-02-28", "months": [],
    })
    assert r.status_code == 422, r.text


def test_api_bad_date_format_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "15.01.2025",
        "execution_date": "2025-03-20",
        "months": [{"month": "2025-01", "cpi": 101.23}],
    })
    assert r.status_code == 422, r.text


def test_api_missing_field_422(client):
    r = client.post("/api/indexation-208/calculate", json={
        "amount": 100000, "decision_date": "2025-02-01",
        "execution_date": "2025-02-28",
    })
    assert r.status_code == 422, r.text
