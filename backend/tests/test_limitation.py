"""Калькулятор срока исковой давности (идея #19).

Проверяются: базовый 3-летний срок (ст. 196 п. 1, ст. 200 п. 1),
високосный год и перенос на рабочий день (ст. 193), перерыв
(ст. 203) с перезапуском срока, приостановка (ст. 202) и обращение
в суд (ст. 204) со сдвигом дедлайна и удлинением остатка до
6 месяцев, 10-летний предел (ст. 196 п. 2) и освобождение от него
(п. 8 ПП № 43), слияние пересекающихся пауз, игнорирование
событий после истечения срока (п. 21 ПП № 43), валидация (422)
и сквозной расчёт через API.

Все ожидаемые даты посчитаны вручную и сверены с прототипом
алгоритма (/tmp/limitation_proto2.py): 2024-03-15 + 3 года =
2027-03-15 (пн); 2024-02-29 + 3 года = 2027-02-28 (вс) ->
2027-03-01; пауза 11 дн. сдвигает дедлайн на 11 дней;
пауза у дедлайна удлиняет остаток до 6 месяцев от её конца.
Текст закона сверен 2026-11-30 с ГК РФ (fininform.ru, actrf.ru)
и Постановлением Пленума ВС РФ № 43 (rsnmo.ru, slideshare.net).
"""
from datetime import date

import pytest

from app.limitation import calculate, info

D = date


def _base(**over):
    kw = {"start_date": D(2024, 3, 15), "violation_date": D(2024, 3, 10),
          "events": []}
    kw.update(over)
    return calculate(**kw)


# --- Базовый срок ---

def test_base_three_years():
    r = _base()
    assert r["deadline"] == "2027-03-15"
    assert r["base_deadline"] == "2027-03-15"
    assert r["raw_deadline"] == "2027-03-15"
    assert r["cap_date"] == "2034-03-10"
    assert r["cap_applied"] is False
    assert r["cap_exempt"] is False
    assert r["shifted"] is False
    assert r["expired"] is False
    assert r["days_left"] == (D(2027, 3, 15) - date.today()).days
    assert r["as_of"] == date.today().isoformat()
    assert any("ст. 196 п. 1" in s for s in r["steps"])


def test_violation_defaults_to_start():
    r = calculate(D(2024, 3, 15), None, [])
    assert r["violation_date"] == "2024-03-15"
    assert r["cap_date"] == "2034-03-15"


def test_leap_year_and_working_day_shift():
    # 2024-02-29 + 3 года = 2027-02-28 (воскресенье) -> 2027-03-01.
    r = _base(start_date=D(2024, 2, 29), violation_date=D(2024, 2, 29))
    assert r["raw_deadline"] == "2027-02-28"
    assert r["deadline"] == "2027-03-01"
    assert r["shifted"] is True
    assert r["shift_reason"] is not None
    assert "193" in r["shift_reason"]


def test_expired():
    r = _base(start_date=D(2020, 1, 15), violation_date=D(2020, 1, 10))
    assert r["deadline"] == "2023-01-16"  # 2023-01-15 — воскресенье
    assert r["expired"] is True
    assert r["days_left"] < 0


# --- Перерыв (ст. 203) ---

def test_interruption_restarts():
    # Признание долга 2026-06-10 -> новый срок до 2029-06-10 (вс) -> 06-11.
    r = _base(events=[{"type": "interruption", "date": D(2026, 6, 10)}])
    assert r["deadline"] == "2029-06-11"
    assert r["effective_start"] == "2026-06-10"
    assert r["cap_exempt"] is True
    assert r["shifted"] is True


def test_two_interruptions_last_wins():
    r = _base(events=[
        {"type": "interruption", "date": D(2025, 1, 10)},
        {"type": "interruption", "date": D(2026, 5, 5)},
    ])
    # 2026-05-05 + 3 года = 2029-05-05 (сб) -> 2029-05-07 (пн).
    assert r["deadline"] == "2029-05-07"
    assert r["effective_start"] == "2026-05-05"


def test_interruption_after_expiry_ignored():
    r = _base(events=[{"type": "interruption", "date": D(2028, 1, 1)}])
    assert r["deadline"] == "2027-03-15"
    assert r["cap_exempt"] is False
    assert any("п. 21" in s for s in r["steps"])


# --- Приостановка (ст. 202) и суд (ст. 204) ---

def test_suspension_shifts_by_days():
    r = _base(events=[{"type": "suspension", "kind": "mediation",
                       "start": D(2026, 1, 10), "end": D(2026, 1, 20)}])
    # 11 дней паузы: 2027-03-15 -> 2027-03-26.
    assert r["deadline"] == "2027-03-26"


def test_suspension_near_deadline_extends_to_six_months():
    r = _base(events=[{"type": "suspension", "kind": "force_majeure",
                       "start": D(2027, 2, 1), "end": D(2027, 3, 10)}])
    # +38 дн. -> 2027-04-22; остаток после 2027-03-10 меньше 6 мес. ->
    # удлинение до 2027-03-10 + 6 мес. = 2027-09-10.
    assert r["deadline"] == "2027-09-10"


def test_court_pause():
    r = _base(events=[{"type": "court",
                       "start": D(2026, 5, 1), "end": D(2026, 11, 30)}])
    # 214 дней паузы: 2027-03-15 -> 2027-10-15.
    assert r["deadline"] == "2027-10-15"
    assert r["cap_exempt"] is True


def test_overlapping_suspensions_merged():
    r = _base(events=[
        {"type": "suspension", "kind": "mediation",
         "start": D(2026, 1, 10), "end": D(2026, 1, 20)},
        {"type": "suspension", "kind": "moratorium",
         "start": D(2026, 1, 15), "end": D(2026, 1, 25)},
    ])
    # Объединённая пауза 2026-01-10..25 = 16 дней: 2027-03-15 -> 03-31.
    assert r["deadline"] == "2027-03-31"


def test_pause_before_start_ignored():
    r = _base(events=[{"type": "suspension", "kind": "moratorium",
                       "start": D(2023, 1, 1), "end": D(2023, 2, 1)}])
    assert r["deadline"] == "2027-03-15"


# --- 10-летний предел (ст. 196 п. 2) ---

def test_cap_applies():
    # Узнали в 2027-м о нарушении 2020 года: база 2030-06-01, но
    # предел 2020-01-15 + 10 лет = 2030-01-15.
    r = _base(start_date=D(2027, 6, 1), violation_date=D(2020, 1, 15))
    assert r["deadline"] == "2030-01-15"
    assert r["cap_applied"] is True
    assert r["cap_date"] == "2030-01-15"


def test_cap_exempt_after_interruption():
    r = _base(start_date=D(2026, 1, 10), violation_date=D(2020, 1, 15),
              events=[{"type": "interruption", "date": D(2028, 6, 1)}])
    # 2028-06-01 + 3 года = 2031-06-01 (вс) -> 2031-06-02; предел
    # 2030-01-15 не применяется (п. 8 ПП № 43).
    assert r["deadline"] == "2031-06-02"
    assert r["cap_applied"] is False
    assert r["cap_exempt"] is True


# --- Валидация ---

def test_violation_after_start_rejected():
    with pytest.raises(ValueError):
        _base(start_date=D(2024, 3, 15), violation_date=D(2024, 3, 16))


def test_interruption_before_start_rejected():
    with pytest.raises(ValueError):
        _base(events=[{"type": "interruption", "date": D(2024, 3, 14)}])


def test_too_many_events_rejected():
    with pytest.raises(ValueError):
        _base(events=[{"type": "interruption", "date": D(2024, 3, 16)}
                      ] * 51)


# --- info() ---

def test_info():
    data = info()
    assert "196" in data["article"]
    assert "43" in data["plenum"]
    assert data["verified"] == "2026-11-30"
    assert data["general_years"] == 3
    assert data["cap_years"] == 10
    assert [t["id"] for t in data["event_types"]] == [
        "interruption", "suspension", "court"]
    assert len(data["article_208_exceptions"]) == 5
    assert "вкладчиков" in data["article_208_exceptions"][1]


# --- API ---

def test_get_limitation_info(client):
    r = client.get("/api/limitation-period")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "196" in data["article"]
    assert data["verified"] == "2026-11-30"
    assert [t["id"] for t in data["event_types"]] == [
        "interruption", "suspension", "court"]
    assert len(data["article_208_exceptions"]) == 5


def test_calculate_e2e_base(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15", "violation_date": "2024-03-10",
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["deadline"] == "2027-03-15"
    assert data["cap_date"] == "2034-03-10"
    assert data["cap_applied"] is False
    assert data["expired"] is False
    assert len(data["steps"]) >= 2


def test_calculate_e2e_with_events(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15", "violation_date": "2024-03-10",
        "events": [
            {"type": "interruption", "date": "2026-06-10"},
            {"type": "suspension", "kind": "mediation",
             "start": "2027-01-10", "end": "2027-01-20"},
        ],
    })
    assert r.status_code == 200, r.text
    data = r.json()
    # Перерыв 2026-06-10 -> база 2029-06-10; пауза 11 дн. -> 2029-06-21.
    assert data["deadline"] == "2029-06-21"
    assert data["effective_start"] == "2026-06-10"
    assert data["cap_exempt"] is True


def test_calculate_unknown_type_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15",
        "events": [{"type": "pause", "start": "2025-01-01",
                    "end": "2025-01-10"}],
    })
    assert r.status_code == 422, r.text


def test_calculate_bad_kind_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15",
        "events": [{"type": "suspension", "kind": "vacation",
                    "start": "2025-01-01", "end": "2025-01-10"}],
    })
    assert r.status_code == 422, r.text


def test_calculate_end_before_start_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15",
        "events": [{"type": "suspension", "kind": "moratorium",
                    "start": "2025-01-10", "end": "2025-01-01"}],
    })
    assert r.status_code == 422, r.text


def test_calculate_interruption_before_start_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15",
        "events": [{"type": "interruption", "date": "2024-03-14"}],
    })
    assert r.status_code == 422, r.text


def test_calculate_violation_after_start_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15", "violation_date": "2024-03-16",
    })
    assert r.status_code == 422, r.text


def test_calculate_interruption_needs_date_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15",
        "events": [{"type": "interruption"}],
    })
    assert r.status_code == 422, r.text


def test_calculate_suspension_needs_kind_422(client):
    r = client.post("/api/limitation-period/calculate", json={
        "start_date": "2024-03-15",
        "events": [{"type": "suspension",
                    "start": "2025-01-01", "end": "2025-01-10"}],
    })
    assert r.status_code == 422, r.text
