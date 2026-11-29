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
    # праздник) -> 10.05 вс -> 11.05 пн, но 11.05 — тоже выходной:
    # автоперенос по ч. 2 ст. 112 ТК РФ (9 мая, выпавшее на субботу,
    # переносится на следующий рабочий день) -> вт 12.05.2026.
    # Старое ожидание 11.05 было неверным: 11.05.2026 — перенесённый
    # выходной день, а не рабочий (review H1, 2026-11-29).
    r = calculate("appeal-civil", date(2026, 4, 9))
    assert r["raw_deadline"] == "2026-05-09"
    assert r["deadline"] == "2026-05-12"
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


# --- Переносы выходных (review H1, 2026-11-29) ---
# Источники: Постановление Правительства РФ от 24.09.2025 № 1466
# (2026 год) и от 17.09.2026 № 1187 (2027 год); автопереносы —
# ч. 2 ст. 112 ТК РФ.

from app.deadlines import (  # noqa: E402 — тесты переносов рядом с тестами дат
    TRANSFERS_BY_YEAR,
    TRANSFERS_VERIFIED,
    _auto_transfer_days,
    non_working_days,
)


def test_review_examples_transfer_decrees():
    # Четыре примера из ревью H1: было неверно, стало верно.
    # 1. Апелляция, событие 09.12.2025 + 1 мес. = 09.01.2026 (пт):
    #    9 января — выходной по переносу № 1466 (3 янв → 9 янв) ->
    #    10–11 янв выходные -> пн 12.01.2026.
    r = calculate("appeal-civil", date(2025, 12, 9))
    assert r["raw_deadline"] == "2026-01-09"
    assert r["deadline"] == "2026-01-12"
    # 2. Возврат товара, покупка 17.12.2026 + 14 дней = 31.12.2026 (чт):
    #    31 декабря — выходной по переносу № 1466 (4 янв → 31 дек) ->
    #    01–08.01.2027 новогодние каникулы, 09–10 янв выходные ->
    #    пн 11.01.2027.
    r = calculate("consumer-return", date(2026, 12, 17))
    assert r["raw_deadline"] == "2026-12-31"
    assert r["deadline"] == "2027-01-11"
    # 3. Апелляция, событие 08.02.2026 + 1 мес. = 08.03.2026 (вс):
    #    8 марта — праздник, автоперенос ч. 2 ст. 112 ТК РФ на пн 09.03 ->
    #    вт 10.03.2026.
    r = calculate("appeal-civil", date(2026, 2, 8))
    assert r["raw_deadline"] == "2026-03-08"
    assert r["deadline"] == "2026-03-10"
    # 4. Апелляция, событие 09.04.2026 + 1 мес. = 09.05.2026 (сб):
    #    см. test_holiday_shift_9_may выше -> вт 12.05.2026.
    r = calculate("appeal-civil", date(2026, 4, 9))
    assert r["deadline"] == "2026-05-12"


def test_transferred_days_off_are_non_working():
    # Постановление № 1466 (2026): 9 января и 31 декабря.
    assert is_non_working(date(2026, 1, 9)) is True
    assert is_non_working(date(2026, 12, 31)) is True
    # Автоперенос ч. 2 ст. 112 ТК РФ (2026): 9 марта, 11 мая.
    assert is_non_working(date(2026, 3, 9)) is True
    assert is_non_working(date(2026, 5, 11)) is True
    # Постановление № 1187 (2027): 22 февраля, 5 ноября, 31 декабря.
    assert is_non_working(date(2027, 2, 22)) is True
    assert is_non_working(date(2027, 11, 5)) is True
    assert is_non_working(date(2027, 12, 31)) is True
    # Автоперенос ч. 2 ст. 112 ТК РФ (2027): 3 мая, 10 мая, 14 июня.
    assert is_non_working(date(2027, 5, 3)) is True
    assert is_non_working(date(2027, 5, 10)) is True
    assert is_non_working(date(2027, 6, 14)) is True


def test_working_saturday_2027():
    # Постановление № 1187: суббота 20.02.2027 — РАБОЧИЙ день
    # (выходной перенесён на пн 22.02.2027).
    assert is_non_working(date(2027, 2, 20)) is False
    assert is_non_working(date(2027, 2, 22)) is True


def test_fixed_holidays_apply_beyond_transfer_table():
    # Раньше годы вне таблицы не получали праздников вовсе
    # (.get(year, set()) -> пусто): 7 января 2028 считалось рабочим.
    # Фиксированные праздники ст. 112 ТК РФ действуют в любом году.
    assert is_non_working(date(2028, 1, 7)) is True   # Рождество
    assert is_non_working(date(2028, 1, 1)) is True
    assert is_non_working(date(2028, 2, 23)) is True
    assert is_non_working(date(2028, 5, 9)) is True
    assert is_non_working(date(2029, 11, 4)) is True
    # Автоперенос тоже работает вне таблицы: 4 ноября 2028 — суббота,
    # переносится на пн 6 ноября 2028.
    assert _auto_transfer_days(2028) == {(11, 6)}
    assert is_non_working(date(2028, 11, 6)) is True
    # Обычный рабочий день вне таблицы — рабочий.
    assert is_non_working(date(2028, 3, 15)) is False


def test_auto_transfer_days():
    assert _auto_transfer_days(2026) == {(3, 9), (5, 11)}
    assert _auto_transfer_days(2027) == {(5, 3), (5, 10), (6, 14)}
    # Январские праздники в автоперенос не попадают — их переносит
    # только Правительство (ч. 2 ст. 112 ТК РФ).
    assert (1, 9) not in _auto_transfer_days(2026)
    assert non_working_days(2026) >= {
        (1, 1), (1, 7), (2, 23), (3, 8), (5, 1), (5, 9), (6, 12), (11, 4),
        (1, 9), (12, 31), (3, 9), (5, 11),
    }


def test_transfers_table_covers_current_year():
    # Страж от молчаливого устаревания таблицы (та же проблема, что
    # M-T7 для таблицы ставок ЦБ в interest395): постановление на
    # следующий год публикуется в сентябре–октябре, поэтому с 1 ноября
    # в таблице должен быть уже и следующий год. Если этот тест упал —
    # сверьте TRANSFERS_BY_YEAR с очередным постановлением
    # Правительства на pravo.gov.ru и обновите TRANSFERS_VERIFIED.
    today = date.today()
    assert today.year in TRANSFERS_BY_YEAR, (
        f"в TRANSFERS_BY_YEAR нет {today.year} года: сверьте переносы "
        "с постановлением Правительства на pravo.gov.ru"
    )
    if today.month >= 11:
        assert today.year + 1 in TRANSFERS_BY_YEAR, (
            f"в TRANSFERS_BY_YEAR нет {today.year + 1} года: постановление "
            "на следующий год выходит в сентябре–октябре, добавьте его"
        )
    # Дата сверки — валидная дата, не из будущего.
    verified = date.fromisoformat(TRANSFERS_VERIFIED)
    assert verified <= today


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
