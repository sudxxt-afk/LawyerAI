"""Калькулятор процессуальных сроков (идея #13).

Проверяются: календарное прибавление месяцев/лет с усечением,
отсчёт дней со следующего дня, перенос на следующий рабочий день
при выходном и праздничном дне, 422 на неверные входные данные,
список видов сроков и сквозной расчёт через API.
"""
from datetime import date

import pytest

from app.deadlines import (
    DEADLINE_KINDS,
    add_months,
    add_years,
    calculate,
    is_non_working,
)


def test_month_clamp_31_jan_plus_1_month():
    # 31.01.2026 + 1 мес. = 28.02.2026 (суббота) -> перенос на пн 02.03.2026.
    r = calculate("appeal-civil", date(2026, 1, 31))
    assert r["raw_deadline"] == "2026-02-28"
    assert r["deadline"] == "2026-03-02"
    assert r["shifted"] is True
    assert r["shift_reason"]
    assert r["article"] == "ГПК РФ, ст. 321"


def test_leap_year_clamp_31_jan_2028():
    # 31.01.2028 + 1 мес. = 29.02.2028 (вторник, високосный год) — без переноса.
    r = calculate("appeal-civil", date(2028, 1, 31))
    assert r["raw_deadline"] == "2028-02-29"
    assert r["deadline"] == "2028-02-29"
    assert r["shifted"] is False
    assert r["shift_reason"] is None


def test_add_months_clamps_to_last_day():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months(date(2026, 3, 31), 1) == date(2026, 4, 30)
    assert add_months(date(2026, 12, 15), 2) == date(2027, 2, 15)


def test_weekend_shift_day_based():
    # Жалоба по КоАП: событие 01.01.2026, +10 дней со следующего дня =
    # 11.01.2026 (воскресенье) -> перенос на пн 12.01.2026.
    r = calculate("appeal-admin-offence", date(2026, 1, 1))
    assert r["raw_deadline"] == "2026-01-11"
    assert r["deadline"] == "2026-01-12"
    assert r["shifted"] is True
    assert "выходной" in r["shift_reason"]


def test_holiday_shift_1_may():
    # Апелляция ГПК: событие 01.04.2026 + 1 мес. = 01.05.2026 (пятница,
    # праздник) -> 02.05 сб, 03.05 вс -> пн 04.05.2026.
    r = calculate("appeal-civil", date(2026, 4, 1))
    assert r["raw_deadline"] == "2026-05-01"
    assert r["deadline"] == "2026-05-04"
    assert r["shifted"] is True
    assert "праздничный" in r["shift_reason"]


def test_holiday_shift_9_may():
    # Апелляция ГПК: событие 09.04.2026 + 1 мес. = 09.05.2026 (суббота,
    # праздник) -> 10.05 вс -> пн 11.05.2026.
    r = calculate("appeal-civil", date(2026, 4, 9))
    assert r["raw_deadline"] == "2026-05-09"
    assert r["deadline"] == "2026-05-11"
    assert r["shifted"] is True


def test_10_day_count_from_day_after_event():
    # Жалоба на пристава: событие 06.03.2026 (пятница), +10 дней со
    # следующего дня (07.03 — день 1) = 16.03.2026 (понедельник).
    r = calculate("complaint-bailiff", date(2026, 3, 6))
    assert r["raw_deadline"] == "2026-03-16"
    assert r["deadline"] == "2026-03-16"
    assert r["shifted"] is False


def test_14_day_consumer_return():
    # Покупка 01.01.2026, день покупки не считается: 02.01 — день 1,
    # 14-й день = 15.01.2026 (четверг).
    r = calculate("consumer-return", date(2026, 1, 1))
    assert r["raw_deadline"] == "2026-01-15"
    assert r["deadline"] == "2026-01-15"
    assert r["shifted"] is False
    assert r["article"] == "Закон о защите прав потребителей, ст. 25"


def test_3_year_limitation_leap_day():
    # 29.02.2024 + 3 года = 28.02.2027 (воскресенье) -> пн 01.03.2027.
    r = calculate("limitation-general", date(2024, 2, 29))
    assert r["raw_deadline"] == "2027-02-28"
    assert r["deadline"] == "2027-03-01"
    assert r["shifted"] is True
    assert add_years(date(2024, 2, 29), 3) == date(2027, 2, 28)


def test_no_shift_on_working_day():
    r = calculate("appeal-arbitration", date(2026, 3, 10))
    assert r["raw_deadline"] == "2026-04-10"
    assert r["deadline"] == "2026-04-10"
    assert r["shifted"] is False


def test_is_non_working():
    assert is_non_working(date(2026, 1, 1)) is True   # праздник
    assert is_non_working(date(2026, 1, 3)) is True   # суббота
    assert is_non_working(date(2026, 1, 4)) is True   # воскресенье
    assert is_non_working(date(2026, 1, 12)) is False  # понедельник
    assert is_non_working(date(2026, 11, 4)) is True  # праздник
    assert is_non_working(date(2027, 5, 9)) is True   # праздник 2027


def test_unknown_kind_raises():
    with pytest.raises(KeyError):
        calculate("no-such-kind", date(2026, 1, 1))


# --- API (TestClient) ---


def test_get_deadlines_list_returns_all_10_kinds(client):
    r = client.get("/api/deadlines")
    assert r.status_code == 200, r.text
    kinds = r.json()
    assert len(kinds) == 10
    assert {k["id"] for k in kinds} == {
        "appeal-civil", "appeal-arbitration", "cassation-civil",
        "cassation-arbitration", "appeal-admin-offence", "appeal-criminal",
        "appeal-administrative", "complaint-bailiff", "consumer-return",
        "limitation-general",
    }
    for k in kinds:
        assert k["title"] and k["article"] and k["unit"] in ("days", "months", "years")
        assert k["value"] > 0 and k["description"]


def test_calculate_e2e_appeal_civil(client):
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "appeal-civil", "event_date": "2026-01-31"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deadline"] == "2026-03-02"
    assert body["raw_deadline"] == "2026-02-28"
    assert body["event_date"] == "2026-01-31"
    assert body["shifted"] is True
    assert body["article"] == "ГПК РФ, ст. 321"


def test_calculate_e2e_cassation_arbitration(client):
    # 15.03.2026 + 2 мес. = 15.05.2026 (пятница) — без переноса.
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "cassation-arbitration",
                          "event_date": "2026-03-15"})
    assert r.status_code == 200, r.text
    assert r.json()["deadline"] == "2026-05-15"
    assert r.json()["shifted"] is False


def test_calculate_e2e_consumer_return(client):
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "consumer-return",
                          "event_date": "2026-01-01"})
    assert r.status_code == 200, r.text
    assert r.json()["deadline"] == "2026-01-15"


def test_calculate_e2e_holiday_shift(client):
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "appeal-civil", "event_date": "2026-04-01"})
    assert r.status_code == 200, r.text
    assert r.json()["deadline"] == "2026-05-04"
    assert r.json()["shifted"] is True


def test_calculate_invalid_kind_422(client):
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "appeal-mars", "event_date": "2026-01-01"})
    assert r.status_code == 422, r.text
    assert "appeal-mars" in r.text


def test_calculate_bad_date_422(client):
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "appeal-civil", "event_date": "31.01.2026"})
    assert r.status_code == 422, r.text


def test_calculate_missing_kind_422(client):
    r = client.post("/api/deadlines/calculate",
                    json={"event_date": "2026-01-01"})
    assert r.status_code == 422, r.text


def test_deadlines_public_no_auth(client):
    # Публичный эндпоинт: без куки/токена список и расчёт доступны.
    assert client.get("/api/deadlines").status_code == 200
    r = client.post("/api/deadlines/calculate",
                    json={"kind": "appeal-criminal", "event_date": "2026-03-06"})
    assert r.status_code == 200, r.text
    assert r.json()["deadline"] == "2026-03-16"


def test_all_kinds_calculate_without_error(client):
    for k in DEADLINE_KINDS:
        r = client.post("/api/deadlines/calculate",
                        json={"kind": k.id, "event_date": "2026-06-10"})
        assert r.status_code == 200, (k.id, r.text)
        assert r.json()["deadline"] >= "2026-06-10"
