"""Калькулятор процессуальных сроков (идея #13).

Чистая логика на stdlib, без зависимостей и без БД: пользователь
вводит дату события (например, дату изготовления решения суда
в окончательной форме) и вид срока — и получает точный последний
день для совершения действия с указанием нормы права.

Правила:
- Месяцы/годы прибавляются календарно, с усечением до последнего
  дня целевого месяца (31.01 + 1 мес. = 28.02; 29.02.2024 + 3 года =
  28.02.2027).
- Сроки в днях считаются со дня, СЛЕДУЮЩЕГО за датой события
  (день события в срок не засчитывается).
- Если последний день срока выпадает на выходной или официальный
  нерабочий праздничный день — срок переносится на следующий
  рабочий день (ГПК РФ ст. 108; ГК РФ ст. 193).
"""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta

# --- Официальные нерабочие дни (ст. 112 ТК РФ + переносы Правительства) ---
# Три слоя, в порядке применения:
# 1. Фиксированные праздники ст. 112 ТК РФ ч. 1 — действуют КАЖДЫЙ год,
#    без привязки к таблице по годам: 1–8 января (новогодние каникулы
#    и Рождество), 23 февраля, 8 марта, 1 мая, 9 мая, 12 июня, 4 ноября.
# 2. Автоперенос ч. 2 ст. 112 ТК РФ: если праздник (кроме 1–8 января)
#    выпадает на субботу/воскресенье, выходной переносится на следующий
#    рабочий день. Для 1–8 января это правило НЕ действует (абз. 2–3
#    ч. 1 ст. 112 исключены из автопереноса) — их переносит только
#    Правительство отдельным постановлением.
# 3. Постановления Правительства о переносе выходных (TRANSFERS_BY_YEAR):
#    переносы январских выходных и «мостики» вроде рабочей субботы.
#
# Источники (сверено 2026-11-29 с текстами постановлений и номерами
# официальных публикаций на pravo.gov.ru):
# - Постановление Правительства РФ от 24.09.2025 № 1466 «О переносе
#   выходных дней в 2026 году» (опубл. pravo.gov.ru 24.09.2025,
#   № 0001202509240023): 3 янв (сб) → 9 янв (пт); 4 янв (вс) → 31 дек (чт).
#   В постановлении ТОЛЬКО эти два переноса: 8 марта → 9 марта и
#   9 мая → 11 мая — не из постановления, а автоперенос по ч. 2 ст. 112 ТК РФ.
# - Постановление Правительства РФ от 17.09.2026 № 1187 «О переносе
#   выходных дней в 2027 году» (опубл. pravo.gov.ru 18.09.2026,
#   № 0001202609180037): 2 янв (сб) → 5 ноя (пт); 3 янв (вс) → 31 дек (пт);
#   20 фев (сб) → 22 фев (пн). 20 февраля 2027 — РАБОЧАЯ суббота.
#
# КАК ОБНОВЛЯТЬ: постановление на следующий год выходит в сентябре–
# октябре. После публикации добавьте год в TRANSFERS_BY_YEAR
# ("off" — дни, ставшие выходными по переносу; "working" — субботы/
# воскресенья, ставшие рабочими) и обновите TRANSFERS_VERIFIED.
# Тест test_transfers_table_covers_current_year в test_deadlines.py
# упадёт, если текущий год отсутствует в таблице, а с 1 ноября —
# если отсутствует следующий год: калькулятор не должен молча
# считать по устаревшей таблице.
TRANSFERS_VERIFIED = "2026-11-29"  # дата сверки таблицы с pravo.gov.ru

# Фиксированные нерабочие праздничные дни, ст. 112 ТК РФ ч. 1.
FIXED_HOLIDAYS = frozenset({
    (1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7), (1, 8),
    (2, 23),
    (3, 8),
    (5, 1), (5, 9),
    (6, 12),
    (11, 4),
})

# Январские праздники (абз. 2–3 ч. 1 ст. 112 ТК РФ): автоперенос
# ч. 2 ст. 112 на них НЕ распространяется, их переносит только
# Правительство (поэтому они исключены из _auto_transfer_days).
JANUARY_HOLIDAYS = frozenset({
    (1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7), (1, 8),
})

# Переносы выходных по постановлениям Правительства РФ, по годам.
# "off": (месяц, день), ставшие выходными; "working": субботы/
# воскресенья, ставшие рабочими днями (например, 20.02.2027).
TRANSFERS_BY_YEAR = {
    # № 1466 от 24.09.2025: 3 янв (сб) → 9 янв (пт); 4 янв (вс) → 31 дек (чт).
    2026: {
        "off": frozenset({(1, 9), (12, 31)}),
        "working": frozenset(),
    },
    # № 1187 от 17.09.2026: 2 янв (сб) → 5 ноя (пт); 3 янв (вс) → 31 дек (пт);
    # 20 фев (сб) → 22 фев (пн), т. е. 20.02.2027 — рабочая суббота,
    # а 22.02.2027 — выходной день.
    2027: {
        "off": frozenset({(2, 22), (11, 5), (12, 31)}),
        "working": frozenset({(2, 20)}),
    },
}


@dataclass(frozen=True)
class DeadlineKind:
    """Один вид процессуального срока."""
    id: str
    title: str
    article: str
    unit: str  # "months" | "days" | "years"
    value: int
    description: str
    note: str = ""


DEADLINE_KINDS = (
    DeadlineKind(
        id="appeal-civil",
        title="Апелляционная жалоба, гражданское дело",
        article="ГПК РФ, ст. 321",
        unit="months", value=1,
        description="Срок подачи апелляционной жалобы на решение суда первой инстанции по гражданскому делу.",
        note="Срок исчисляется со дня принятия решения суда в окончательной форме.",
    ),
    DeadlineKind(
        id="appeal-arbitration",
        title="Апелляционная жалоба, арбитраж",
        article="АПК РФ, ст. 259",
        unit="months", value=1,
        description="Срок подачи апелляционной жалобы на решение арбитражного суда первой инстанции.",
        note="Срок исчисляется со дня принятия решения арбитражным судом первой инстанции.",
    ),
    DeadlineKind(
        id="cassation-civil",
        title="Кассационная жалоба, гражданское дело",
        article="ГПК РФ, ст. 376.1",
        unit="months", value=3,
        description="Срок подачи кассационной жалобы на вступившие в законную силу судебные постановления по гражданскому делу.",
        note="Срок исчисляется со дня вступления судебного постановления в законную силу.",
    ),
    DeadlineKind(
        id="cassation-arbitration",
        title="Кассационная жалоба, арбитраж",
        article="АПК РФ, ст. 276",
        unit="months", value=2,
        description="Срок подачи кассационной жалобы на вступившее в законную силу решение арбитражного суда.",
        note="Срок исчисляется со дня вступления решения в законную силу.",
    ),
    DeadlineKind(
        id="appeal-admin-offence",
        title="Жалоба на постановление по делу об административном правонарушении",
        article="КоАП РФ, ст. 30.3",
        unit="days", value=10,
        description="Срок обжалования постановления по делу об административном правонарушении.",
        note="Срок исчисляется со дня вручения или получения копии постановления.",
    ),
    DeadlineKind(
        id="appeal-criminal",
        title="Апелляционная жалоба, уголовное дело",
        article="УПК РФ, ст. 389.4",
        unit="days", value=10,
        description="Срок подачи апелляционной жалобы на приговор или иное решение суда по уголовному делу.",
        note="Срок исчисляется со дня провозглашения приговора; для осуждённого, содержащегося под стражей, — со дня вручения ему копии приговора.",
    ),
    DeadlineKind(
        id="appeal-administrative",
        title="Апелляционная жалоба, административное дело",
        article="КАС РФ, ст. 295",
        unit="months", value=1,
        description="Срок подачи апелляционной жалобы на решение суда по административному делу.",
        note="Срок исчисляется со дня принятия решения суда в окончательной форме.",
    ),
    DeadlineKind(
        id="complaint-bailiff",
        title="Жалоба на действия судебного пристава",
        article="ФЗ № 229-ФЗ, ст. 122",
        unit="days", value=10,
        description="Срок подачи жалобы на постановление судебного пристава-исполнителя, его действия (бездействие).",
        note="Срок исчисляется со дня вынесения постановления, совершения действия либо со дня, когда стало известно о нарушении прав.",
    ),
    DeadlineKind(
        id="consumer-return",
        title="Возврат товара надлежащего качества",
        article="Закон о защите прав потребителей, ст. 25",
        unit="days", value=14,
        description="Срок, в течение которого покупатель вправе обменять непродовольственный товар надлежащего качества.",
        note="День покупки в срок не засчитывается: 14 дней отсчитываются со следующего дня.",
    ),
    DeadlineKind(
        id="limitation-general",
        title="Общий срок исковой давности",
        article="ГК РФ, ст. 196",
        unit="years", value=3,
        description="Общий срок исковой давности для защиты нарушенного права.",
        note="Срок исчисляется со дня, когда лицо узнало или должно было узнать о нарушении своего права.",
    ),
)

KINDS_BY_ID = {k.id: k for k in DEADLINE_KINDS}


def kind_to_dict(kind: DeadlineKind) -> dict:
    return {
        "id": kind.id,
        "title": kind.title,
        "article": kind.article,
        "unit": kind.unit,
        "value": kind.value,
        "description": kind.description,
        "note": kind.note,
    }


def add_months(d: date, months: int) -> date:
    """Календарное прибавление месяцев с усечением до последнего дня месяца."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def add_years(d: date, years: int) -> date:
    """Календарное прибавление лет (29.02 -> 28.02 в невисокосном году)."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        # 29 февраля в невисокосном году: последний день февраля.
        return date(d.year + years, 2, 28)


def _auto_transfer_days(year: int) -> set[tuple[int, int]]:
    """Дни, ставшие выходными по автопереносу ч. 2 ст. 112 ТК РФ.

    Если нерабочий праздничный день (кроме 1–8 января) выпадает на
    субботу/воскресенье, выходной переносится на следующий рабочий
    день. Январские праздники исключены: их переносит только
    Правительство (см. TRANSFERS_BY_YEAR).
    """
    transfers = TRANSFERS_BY_YEAR.get(year, {})
    off = transfers.get("off", frozenset())
    out: set[tuple[int, int]] = set()
    for month, day in FIXED_HOLIDAYS:
        if (month, day) in JANUARY_HOLIDAYS:
            continue
        d = date(year, month, day)
        if d.weekday() < 5:
            continue
        nxt = d + timedelta(days=1)
        while (
            nxt.weekday() >= 5
            or (nxt.month, nxt.day) in FIXED_HOLIDAYS
            or (nxt.month, nxt.day) in off
        ):
            nxt += timedelta(days=1)
        out.add((nxt.month, nxt.day))
    return out


def non_working_days(year: int) -> set[tuple[int, int]]:
    """Все нерабочие дни года (кроме обычных суббот/воскресений):
    фиксированные праздники ст. 112 ТК РФ + переносы Правительства
    + автопереносы ч. 2 ст. 112 ТК РФ."""
    days = set(FIXED_HOLIDAYS)
    days |= set(TRANSFERS_BY_YEAR.get(year, {}).get("off", frozenset()))
    days |= _auto_transfer_days(year)
    return days


def is_non_working(d: date) -> bool:
    """Выходной (сб/вс) или официальный нерабочий день.

    Фиксированные праздники ст. 112 ТК РФ действуют в ЛЮБОМ году
    (раньше годы вне таблицы не получали праздников вовсе); поверх
    них — переносы Правительства для этого года и автопереносы
    ч. 2 ст. 112 ТК РФ. Рабочая суббота по постановлению (например,
    20.02.2027) — рабочий день, несмотря на субботу.
    """
    md = (d.month, d.day)
    if md in FIXED_HOLIDAYS:
        return True
    transfers = TRANSFERS_BY_YEAR.get(d.year, {})
    if md in transfers.get("working", frozenset()):
        return False
    if d.weekday() >= 5:
        return True
    if md in transfers.get("off", frozenset()):
        return True
    return md in _auto_transfer_days(d.year)


def shift_to_working_day(d: date) -> tuple[date, bool, str | None]:
    """Перенос даты на следующий рабочий день (ГПК РФ ст. 108, ГК РФ ст. 193).

    Возвращает (дата, был_ли_перенос, причина_переноса).
    """
    cur = d
    reasons = []
    while is_non_working(cur):
        md = (cur.month, cur.day)
        if md in FIXED_HOLIDAYS:
            reasons.append("нерабочий праздничный день")
        elif cur.weekday() >= 5:
            reasons.append("выходной день")
        else:
            reasons.append("перенесённый выходной день")
        cur += timedelta(days=1)
    if cur == d:
        return cur, False, None
    # Человекочитаемая причина: перечисляем только уникальные причины.
    uniq = []
    for r in reasons:
        if r not in uniq:
            uniq.append(r)
    reason = (
        f"Последний день срока выпадает на {' и '.join(uniq)}, "
        f"срок переносится на следующий рабочий день "
        f"(ГПК РФ, ст. 108; ГК РФ, ст. 193)."
    )
    return cur, True, reason


def calculate(kind_id: str, event_date: date) -> dict:
    """Точный последний день действия для вида срока и даты события.

    Raises KeyError, если вид срока неизвестен.
    """
    kind = KINDS_BY_ID[kind_id]  # KeyError -> 404/422 на уровне роутера
    if kind.unit == "months":
        raw = add_months(event_date, kind.value)
    elif kind.unit == "years":
        raw = add_years(event_date, kind.value)
    else:  # days: отсчёт со дня, следующего за датой события
        raw = event_date + timedelta(days=kind.value)
    deadline, shifted, shift_reason = shift_to_working_day(raw)
    return {
        "kind": kind.id,
        "title": kind.title,
        "article": kind.article,
        "event_date": event_date.isoformat(),
        "raw_deadline": raw.isoformat(),
        "deadline": deadline.isoformat(),
        "shifted": shifted,
        "shift_reason": shift_reason,
        "note": kind.note,
    }
