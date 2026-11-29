"""Калькулятор процентов по ст. 395 ГК РФ (идея #15).

Чистая логика на stdlib, без зависимостей и без БД: пользователь
вводит сумму долга и период просрочки — и получает проценты за
пользование чужими денежными средствами по ключевой ставке ЦБ РФ
с разбивкой по периодам действия ставок.

Правовая база:
- ГК РФ ст. 395 п. 1 (в ред. ФЗ № 315-ФЗ от 03.07.2016, действует
  с 01.08.2016): размер процентов определяется ключевой ставкой
  Банка России, действовавшей в соответствующие периоды просрочки.
- Постановление Пленума ВС РФ от 24.03.2016 № 7, п. 39: за периоды
  просрочки после 31.07.2016 проценты считаются по ключевой ставке;
  за более ранние периоды брались средние ставки Банка России по
  вкладам физических лиц — такие периоды калькулятор НЕ считает
  (start_date раньше 01.08.2016 отклоняется с 422).
- Постановление Пленума ВС РФ от 24.03.2016 № 7, п. 48: проценты
  начисляются по день фактического исполнения обязательства
  включительно — дата окончания (день оплаты) входит в расчёт.
- Правило «360 дней в году» из постановления Пленумов ВС и ВАС
  № 13/14 от 08.10.1998 больше не применяется (п. 84 Пленума № 7):
  годовая ставка делится на фактическое число дней в году.

Конвенции расчёта (зафиксированы здесь и в API/IDEAS):
- start_date — ПЕРВЫЙ день просрочки (день, следующий за последним
  днём срока исполнения обязательства); end_date — день оплаты,
  ВКЛЮЧАЕТСЯ в расчёт. Число дней = (end - start).days + 1.
- Делитель — фактическое число дней в году: 365, в високосном
  году 366. Период разбивается не только по датам изменения
  ключевой ставки, но и по границе года, чтобы каждый отрезок
  считался со своим делителем.
- Новая ставка действует с даты её вступления в силу: день смены
  ставки считается уже по новой ставке.
- Проценты каждого отрезка округляются до копейки (полкопейки
  и более — вверх, ROUND_HALF_UP); итог — сумма округлённых
  отрезков, чтобы разбивка в сумме всегда давала ровно итог.

Источник таблицы ставок: Банк России, раздел «Ключевая ставка»
(cbr.ru/hd_base/KeyRate); таблица сверена 2026-11-29 с первоисточником
через шаблон «КлючеваяСтавкаЦБ» (ru.wikipedia.org, первоисточник —
сайт Банка России) и независимыми агрегаторами altecopro.ru
(«данные сверены с сайтом Банка России 13 ноября 2026») и
russiaeconomy.org (источник: Bank of Russia) — все три сходятся.
Текущая ставка на 2026-11-29: 14% годовых с 27.07.2026 (заседание
23.10.2026 сохранило ставку без изменений; следующее — 18.12.2026).
После каждого решения Совета директоров ЦБ таблицу нужно обновлять:
добавить новую запись в KEY_RATES и обновить RATES_VERIFIED.
"""
import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

LAW = "ГК РФ, ст. 395 (в ред. ФЗ № 315-ФЗ от 03.07.2016, с 01.08.2016)"
PLENUM = "Постановление Пленума ВС РФ от 24.03.2016 № 7, пп. 39, 48, 84"
MIN_START_DATE = date(2016, 8, 1)  # раньше — средние ставки по вкладам
RATES_VERIFIED = "2026-11-29"  # дата сверки таблицы с cbr.ru
# Максимальная сумма долга: 10^12 ₽ (та же граница, что и в
# validation.validate_sum). Больше — отклоняется с ValueError (422):
# без верхней границы Decimal("1E+308") ронял расчёт с
# InvalidOperation/TypeError вместо 422 (M-C3).
MAX_AMOUNT = Decimal("1000000000000")

# Ставка — проценты годовых. Дата — первый день действия ставки.
# Таблица покрывает весь период с 01.08.2016; последняя запись
# открытая (действует по настоящее время).


@dataclass(frozen=True)
class KeyRate:
    """Ключевая ставка ЦБ РФ с даты вступления в силу."""

    effective_from: date
    rate: Decimal  # % годовых


KEY_RATES: tuple[KeyRate, ...] = (
    KeyRate(date(2016, 6, 14), Decimal("10.5")),
    KeyRate(date(2016, 9, 19), Decimal("10")),
    KeyRate(date(2017, 3, 27), Decimal("9.75")),
    KeyRate(date(2017, 5, 2), Decimal("9.25")),
    KeyRate(date(2017, 6, 19), Decimal("9")),
    KeyRate(date(2017, 9, 18), Decimal("8.5")),
    KeyRate(date(2017, 10, 30), Decimal("8.25")),
    KeyRate(date(2017, 12, 18), Decimal("7.75")),
    KeyRate(date(2018, 2, 12), Decimal("7.5")),
    KeyRate(date(2018, 3, 26), Decimal("7.25")),
    KeyRate(date(2018, 9, 17), Decimal("7.5")),
    KeyRate(date(2018, 12, 17), Decimal("7.75")),
    KeyRate(date(2019, 6, 17), Decimal("7.5")),
    KeyRate(date(2019, 7, 29), Decimal("7.25")),
    KeyRate(date(2019, 9, 9), Decimal("7")),
    KeyRate(date(2019, 10, 28), Decimal("6.5")),
    KeyRate(date(2019, 12, 16), Decimal("6.25")),
    KeyRate(date(2020, 2, 10), Decimal("6")),
    KeyRate(date(2020, 4, 27), Decimal("5.5")),
    KeyRate(date(2020, 6, 22), Decimal("4.5")),
    KeyRate(date(2020, 7, 27), Decimal("4.25")),
    KeyRate(date(2021, 3, 22), Decimal("4.5")),
    KeyRate(date(2021, 4, 26), Decimal("5")),
    KeyRate(date(2021, 6, 15), Decimal("5.5")),
    KeyRate(date(2021, 7, 26), Decimal("6.5")),
    KeyRate(date(2021, 9, 13), Decimal("6.75")),
    KeyRate(date(2021, 10, 25), Decimal("7.5")),
    KeyRate(date(2021, 12, 20), Decimal("8.5")),
    KeyRate(date(2022, 2, 14), Decimal("9.5")),
    KeyRate(date(2022, 2, 28), Decimal("20")),
    KeyRate(date(2022, 4, 11), Decimal("17")),
    KeyRate(date(2022, 5, 4), Decimal("14")),
    KeyRate(date(2022, 5, 27), Decimal("11")),
    KeyRate(date(2022, 6, 14), Decimal("9.5")),
    KeyRate(date(2022, 7, 25), Decimal("8")),
    KeyRate(date(2022, 9, 19), Decimal("7.5")),
    KeyRate(date(2023, 7, 24), Decimal("8.5")),
    KeyRate(date(2023, 8, 15), Decimal("12")),
    KeyRate(date(2023, 9, 18), Decimal("13")),
    KeyRate(date(2023, 10, 30), Decimal("15")),
    KeyRate(date(2023, 12, 18), Decimal("16")),
    KeyRate(date(2024, 7, 29), Decimal("18")),
    KeyRate(date(2024, 9, 16), Decimal("19")),
    KeyRate(date(2024, 10, 28), Decimal("21")),
    KeyRate(date(2025, 6, 9), Decimal("20")),
    KeyRate(date(2025, 7, 28), Decimal("18")),
    KeyRate(date(2025, 9, 15), Decimal("17")),
    KeyRate(date(2025, 10, 27), Decimal("16.5")),
    KeyRate(date(2025, 12, 22), Decimal("16")),
    KeyRate(date(2026, 2, 16), Decimal("15.5")),
    KeyRate(date(2026, 3, 23), Decimal("15")),
    KeyRate(date(2026, 4, 27), Decimal("14.5")),
    KeyRate(date(2026, 6, 22), Decimal("14.25")),
    KeyRate(date(2026, 7, 27), Decimal("14")),
)


def _days_in_year(year: int) -> int:
    """Фактическое число дней в году: 366 в високосном, иначе 365."""
    return 366 if calendar.isleap(year) else 365


def _round_kopecks(value: Decimal) -> Decimal:
    """До копейки: 0,5 копейки и более — вверх (ROUND_HALF_UP)."""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rate_on(day: date) -> Decimal:
    """Ключевая ставка, действовавшая в день `day` (% годовых)."""
    current = KEY_RATES[0].rate
    for entry in KEY_RATES:
        if entry.effective_from <= day:
            current = entry.rate
        else:
            break
    return current


def current_rate() -> KeyRate:
    """Действующая сейчас ставка (последняя запись таблицы)."""
    return KEY_RATES[-1]


def _boundaries(start: date, end: date) -> list[date]:
    """Границы отрезков внутри [start, end]: даты смены ставки и 1 января.

    Возвращает отсортированный список начал отрезков; каждый отрезок
    идёт до следующего начала минус день (или до end).
    """
    cuts = {start}
    for entry in KEY_RATES:
        if start < entry.effective_from <= end:
            cuts.add(entry.effective_from)
    year = start.year + 1
    while year <= end.year:
        jan1 = date(year, 1, 1)
        if start < jan1 <= end:
            cuts.add(jan1)
        year += 1
    return sorted(cuts)


def calculate(amount: Decimal, start: date, end: date) -> dict:
    """Посчитать проценты по ст. 395 ГК РФ.

    amount — сумма долга в рублях (Decimal, не более 2 знаков после
    запятой, > 0); start — первый день просрочки; end — день оплаты
    (включительно). Периоды до 01.08.2016, end < start и неверные
    суммы — ValueError. Не-конечные суммы (NaN/Infinity) и суммы
    больше MAX_AMOUNT — тоже ValueError: раньше NaN давал
    InvalidOperation, Infinity — TypeError, а 1E+308 — InvalidOperation
    в _round_kopecks (M-C3); все они доходили до 500 вместо 422.
    """
    if not isinstance(amount, Decimal):
        amount = Decimal(str(amount))
    if not amount.is_finite():
        raise ValueError("сумма долга (amount) должна быть конечным числом")
    if amount > MAX_AMOUNT:
        raise ValueError(
            "сумма долга (amount) не может превышать "
            "1 000 000 000 000 ₽"
        )
    if amount <= 0:
        raise ValueError("сумма долга (amount) должна быть больше 0")
    if -amount.as_tuple().exponent > 2:
        raise ValueError(
            "сумма долга (amount) — рубли с копейками, не более 2 знаков "
            "после запятой"
        )
    if start < MIN_START_DATE:
        raise ValueError(
            "периоды просрочки до 01.08.2016 считаются не по ключевой "
            "ставке, а по средним ставкам Банка России по вкладам "
            "физических лиц (п. 39 Пленума ВС РФ № 7 от 24.03.2016); "
            "калькулятор такие периоды не считает"
        )
    if end < start:
        raise ValueError(
            "дата окончания (end_date) не может быть раньше даты начала "
            "(start_date)"
        )

    segments = []
    total = Decimal("0")
    bounds = _boundaries(start, end)
    for i, seg_start in enumerate(bounds):
        seg_end = (
            bounds[i + 1] - timedelta(days=1)
            if i + 1 < len(bounds)
            else end
        )
        days = (seg_end - seg_start).days + 1
        rate = rate_on(seg_start)
        divisor = _days_in_year(seg_start.year)
        # Точный расчёт: долг × ставка × дни / дней в году.
        interest = _round_kopecks(amount * rate / 100 * days / divisor)
        total += interest
        segments.append(
            {
                "from": seg_start.isoformat(),
                "to": seg_end.isoformat(),
                "days": days,
                "rate": rate,
                "days_in_year": divisor,
                "interest": interest,
            }
        )

    return {
        "amount": amount,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days": (end - start).days + 1,
        "segments": segments,
        "total_interest": total,
        "total_due": amount + total,
        "note": (
            "Дата начала — первый день просрочки, дата окончания "
            "(день оплаты) включается в расчёт (п. 48 Пленума ВС РФ "
            "№ 7). Проценты = долг × ключевая ставка × дни / 365 "
            "(366 в високосном году); каждый отрезок округлён до "
            "копейки. Калькулятор не учитывает частичные платежи, "
            "договорную неустойку (п. 4 ст. 395 ГК РФ) и моратории — "
            "при их наличии расчёт нужно делать отдельно."
        ),
    }


def info() -> dict:
    """Справка для GET /api/interest-395: статья, формула, ставки."""
    latest = current_rate()
    return {
        "article": LAW,
        "plenum": PLENUM,
        "formula": (
            "проценты = сумма долга × ключевая ставка ЦБ / "
            "365 (366 в високосном году) × число дней просрочки"
        ),
        "min_start_date": MIN_START_DATE.isoformat(),
        "current_rate": latest.rate,
        "current_rate_since": latest.effective_from.isoformat(),
        "rates_verified": RATES_VERIFIED,
        "rates": [
            {"from": r.effective_from.isoformat(), "rate": r.rate}
            for r in KEY_RATES
        ],
        "note": (
            "Дата начала — первый день просрочки, дата окончания "
            "(день оплаты) включается в расчёт (п. 48 Пленума ВС РФ "
            "№ 7). Период разбивается по датам изменения ключевой "
            "ставки и по границе года. Периоды до 01.08.2016 "
            "калькулятор не считает (средние ставки по вкладам)."
        ),
    }
