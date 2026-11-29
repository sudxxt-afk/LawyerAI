"""Калькулятор госпошлины (идея #14).

Чистая логика на stdlib, без зависимостей и без БД: пользователь
выбирает вид обращения в суд и (для имущественных исков) цену иска —
и получает сумму госпошлины с пошаговым расчётом и нормой права.

Источник ставок: НК РФ ст. 333.19 (суды общей юрисдикции) и ст. 333.21
(арбитражные суды) в редакции Федерального закона от 08.08.2024
№ 259-ФЗ, действуют с 09.09.2024. Ставки сверены 2026-11-29 с
несколькими независимыми источниками, которые сходятся между собой:
calcal.ru («Калькулятор госпошлины в суд 2026», ревизия 17.11.2026),
harant.ru («Как рассчитать цену иска и госпошлину в 2026 году»),
aterp.vip («Госпошлина в суд общей юрисдикции в 2026 году»),
calculatorov.ru (арбитражная шкала). Открытый текст на pravo.gov.ru /
consultant.ru напрямую в этот раз не открывался — при изменении
ставок сверьте шкалу с официальным текстом НК РФ.

ВАЖНО: первоначальный бриф содержал ошибочные ставки в верхних
ступенях шкал — взяты ставки из источников, а не из брифа:
- СОЮ 3–8 млн: 45 000 + 0,7% (в брифе было 0,5%);
- СОЮ 8–24 млн: 80 000 + 0,35% (в брифе было 70 000 + 0,4%);
- СОЮ 24–50 млн: 136 000 + 0,3% (в брифе было 134 000);
- СОЮ 50–100 млн: 214 000 + 0,2% (в брифе было 212 000);
- СОЮ свыше 100 млн: 314 000 + 0,15% (в брифе было 312 000);
- арбитраж 10–50 млн: 325 000 + 1% (в брифе было 2%);
- арбитраж свыше 50 млн: 725 000 + 0,5% (в брифе было 1 125 000 + 1%);
- апелляционная жалоба — ст. 333.19 п. 1 пп. 19 (в брифе было пп. 9);
- развод 5 000 ₽ действует с 09.09.2024 (259-ФЗ), а не с 01.01.2025.
Шкалы из источников непрерывны: базовая сумма каждой ступени равна
пошлине на верхней границе предыдущей ступени — это подтверждает,
что ставки верны.

Правила расчёта:
- Все деньги — целые рубли (int), без float: проценты считаются
  точной рациональной арифметикой (fractions.Fraction).
- Пошлина исчисляется в полных рублях: сумма менее 50 копеек
  отбрасывается, 50 копеек и более округляется до полного рубля
  (п. 6 ст. 52 НК РФ).
- Границы ступеней включительные: «до 100 000 ₽» означает
  цена иска <= 100 000; следующая ступень начинается со 100 001 ₽.
"""
from dataclasses import dataclass
from fractions import Fraction

LAW_EDITION = "НК РФ, ст. 333.19 и 333.21 в ред. ФЗ № 259-ФЗ от 08.08.2024 (с 09.09.2024)"

# Процент как точная дробь: 3% = Fraction(3, 100), 2,5% = Fraction(25, 1000).


@dataclass(frozen=True)
class ScaleRung:
    """Одна ступень шкалы имущественного иска."""

    upper: int | None  # включительная верхняя граница цены иска; None = без предела
    base: int  # базовая сумма пошлины в рублях
    rate: Fraction | None  # процент от суммы свыше threshold; None = фикс
    threshold: int  # нижняя граница ступени: процент берётся от суммы свыше неё


# ст. 333.19 п. 1 пп. 1 НК РФ — суды общей юрисдикции, максимум 900 000 ₽.
GENERAL_SCALE: tuple[ScaleRung, ...] = (
    ScaleRung(100_000, 4_000, None, 0),
    ScaleRung(300_000, 4_000, Fraction(3, 100), 100_000),
    ScaleRung(500_000, 10_000, Fraction(25, 1000), 300_000),
    ScaleRung(1_000_000, 15_000, Fraction(2, 100), 500_000),
    ScaleRung(3_000_000, 25_000, Fraction(1, 100), 1_000_000),
    ScaleRung(8_000_000, 45_000, Fraction(7, 1000), 3_000_000),
    ScaleRung(24_000_000, 80_000, Fraction(35, 10000), 8_000_000),
    ScaleRung(50_000_000, 136_000, Fraction(3, 1000), 24_000_000),
    ScaleRung(100_000_000, 214_000, Fraction(2, 1000), 50_000_000),
    ScaleRung(None, 314_000, Fraction(15, 10000), 100_000_000),
)
GENERAL_MAX_FEE = 900_000

# ст. 333.21 п. 1 пп. 1 НК РФ — арбитражные суды, максимум 10 000 000 ₽.
ARBITRATION_SCALE: tuple[ScaleRung, ...] = (
    ScaleRung(100_000, 10_000, None, 0),
    ScaleRung(1_000_000, 10_000, Fraction(5, 100), 100_000),
    ScaleRung(10_000_000, 55_000, Fraction(3, 100), 1_000_000),
    ScaleRung(50_000_000, 325_000, Fraction(1, 100), 10_000_000),
    ScaleRung(None, 725_000, Fraction(5, 1000), 50_000_000),
)
ARBITRATION_MAX_FEE = 10_000_000

PAYERS = ("individual", "legal")
PAYER_LABELS = {"individual": "физическое лицо", "legal": "юридическое лицо"}


@dataclass(frozen=True)
class GosposhlinaKind:
    """Один вид расчёта госпошлины."""

    id: str
    title: str
    article: str
    needs_amount: bool  # нужна ли цена иска
    # плательщики, для которых ставка различается; None = ставка одна для всех
    payers: tuple[str, ...] | None
    description: str
    note: str = ""


GOSPOSHLINA_KINDS: tuple[GosposhlinaKind, ...] = (
    GosposhlinaKind(
        id="property-general",
        title="Имущественный иск в суд общей юрисдикции",
        article="НК РФ, ст. 333.19 п. 1 пп. 1",
        needs_amount=True,
        payers=None,
        description="Иск имущественного характера, подлежащий оценке: взыскание долга, возмещение ущерба, раздел имущества. Пошлина — по прогрессивной шкале от цены иска, максимум 900 000 ₽.",
    ),
    GosposhlinaKind(
        id="property-arbitration",
        title="Имущественный иск в арбитражный суд",
        article="НК РФ, ст. 333.21 п. 1 пп. 1",
        needs_amount=True,
        payers=None,
        description="Иск имущественного характера в арбитражный суд (споры компаний и предпринимателей). Пошлина — по своей шкале от цены иска, максимум 10 000 000 ₽.",
    ),
    GosposhlinaKind(
        id="non-property",
        title="Неимущественный иск (суд общей юрисдикции)",
        article="НК РФ, ст. 333.19 п. 1 пп. 3",
        needs_amount=False,
        payers=PAYERS,
        description="Иск, не подлежащий оценке: признание права, расторжение договора, защита чести и достоинства. Сумма зависит от того, кто подаёт иск.",
    ),
    GosposhlinaKind(
        id="divorce",
        title="Расторжение брака через суд",
        article="НК РФ, ст. 333.19 п. 1 пп. 5",
        needs_amount=False,
        payers=None,
        description="Иск о расторжении брака. Пошлина — 5 000 ₽ с каждого из супругов.",
        note="Пошлина 5 000 ₽ уплачивается каждым из супругов.",
    ),
    GosposhlinaKind(
        id="appeal",
        title="Апелляционная жалоба (суд общей юрисдикции)",
        article="НК РФ, ст. 333.19 п. 1 пп. 19",
        needs_amount=False,
        payers=PAYERS,
        description="Жалоба на не вступившее в силу решение суда первой инстанции. Сумма зависит от того, кто подаёт жалобу.",
    ),
    GosposhlinaKind(
        id="cassation",
        title="Кассационная жалоба (суд общей юрисдикции)",
        article="НК РФ, ст. 333.19 п. 1 пп. 20",
        needs_amount=False,
        payers=PAYERS,
        description="Жалоба на вступившее в силу судебное постановление в кассационный суд общей юрисдикции. Сумма зависит от того, кто подаёт жалобу.",
    ),
)

_KINDS_BY_ID = {k.id: k for k in GOSPOSHLINA_KINDS}

# Фиксированные пошлины (руб.): вид -> плательщик -> сумма.
# Для развода плательщик не различается: ключ None.
_FIXED_FEES: dict[str, dict[str | None, int]] = {
    "non-property": {"individual": 3_000, "legal": 20_000},
    "divorce": {None: 5_000},
    "appeal": {"individual": 3_000, "legal": 15_000},
    "cassation": {"individual": 5_000, "legal": 20_000},
}

# Вид -> (шкала, максимум) для имущественных исков.
_PROPERTY: dict[str, tuple[tuple[ScaleRung, ...], int]] = {
    "property-general": (GENERAL_SCALE, GENERAL_MAX_FEE),
    "property-arbitration": (ARBITRATION_SCALE, ARBITRATION_MAX_FEE),
}


def _format_rate(rate: Fraction) -> str:
    """Процент строкой с запятой: 3% -> '3%', 2,5% -> '2,5%', 0,35% -> '0,35%'."""
    pct = rate * 100
    if pct.denominator == 1:
        return f"{pct.numerator}%"
    # Знаменатель процента — только простые множители 2 и 5, поэтому
    # точная десятичная запись существует: ищем минимальную степень 10,
    # кратную знаменателю.
    digits = 0
    while (10 ** digits) % pct.denominator != 0:
        digits += 1
    scale = 10 ** digits
    scaled = pct.numerator * (scale // pct.denominator)
    whole, rest = divmod(scaled, scale)
    frac = str(rest).rjust(digits, "0").rstrip("0")
    return f"{whole},{frac}%"


def _round_to_rubles(fee_kopecks: Fraction) -> int:
    """В полные рубли (п. 6 ст. 52 НК РФ): <50 коп. отбрасывается, >=50 коп. — вверх."""
    return int((fee_kopecks + 50) // 100)


def _fmt(n: int) -> str:
    """Число с пробелами-разделителями тысяч: 1000000 -> '1 000 000'."""
    return f"{n:,}".replace(",", " ")


def _calculate_property(amount: int, scale: tuple[ScaleRung, ...], max_fee: int):
    """Расчёт по шкале. Возвращает (fee, breakdown, capped, had_kopecks)."""
    rung = next(r for r in scale if r.upper is None or amount <= r.upper)
    if rung.rate is None:
        breakdown = [
            {
                "label": f"Цена иска до {_fmt(rung.upper)} ₽ — фиксированная пошлина",
                "value": rung.base,
            }
        ]
        return rung.base, breakdown, False, False
    excess = amount - rung.threshold
    # Точная сумма в копейках: база + процент от превышения.
    fee_kop = Fraction(rung.base * 100) + Fraction(excess * 100) * rung.rate
    fee = _round_to_rubles(fee_kop)
    had_kopecks = fee_kop % 100 != 0
    # Процентная часть — остаток до итоговой суммы, чтобы breakdown
    # в сумме всегда давал ровно fee (с учётом округления до рубля).
    breakdown = [
        {"label": f"Базовая часть — {_fmt(rung.base)} ₽", "value": rung.base},
        {
            "label": (
                f"{_format_rate(rung.rate)} от {_fmt(excess)} ₽ "
                f"свыше {_fmt(rung.threshold)} ₽"
            ),
            "value": fee - rung.base,
        },
    ]
    capped = fee > max_fee
    if capped:
        breakdown.append(
            {
                "label": f"Ограничение максимальным размером — {_fmt(max_fee)} ₽",
                "value": max_fee - fee,
            }
        )
        return max_fee, breakdown, True, had_kopecks
    return fee, breakdown, False, had_kopecks


def kind_to_dict(kind: GosposhlinaKind) -> dict:
    """Вид расчёта для GET /api/gosposhlina."""
    return {
        "id": kind.id,
        "title": kind.title,
        "article": kind.article,
        "needs_amount": kind.needs_amount,
        "payers": list(kind.payers) if kind.payers else None,
        "description": kind.description,
        "note": kind.note,
    }


def calculate(kind_id: str, amount: int | None = None,
              payer: str | None = None) -> dict:
    """Посчитать госпошлину.

    kind_id — один из GOSPOSHLINA_KINDS (иначе KeyError);
    amount — цена иска в целых рублях, обязательна для имущественных
    исков (иначе ValueError); payer — 'individual' | 'legal', для
    видов с различающейся ставкой по умолчанию 'individual'.
    """
    kind = _KINDS_BY_ID[kind_id]  # KeyError -> неизвестный вид
    note = kind.note

    if kind_id in _PROPERTY:
        if amount is None:
            raise ValueError("для этого вида расчёта нужна цена иска (amount)")
        if amount <= 0:
            raise ValueError("цена иска должна быть больше 0")
        scale, max_fee = _PROPERTY[kind_id]
        fee, breakdown, capped, had_kopecks = _calculate_property(amount, scale, max_fee)
        if capped:
            note = (
                f"Пошлина ограничена максимальным размером {_fmt(max_fee)} ₽. "
                + note
            ).strip()
        elif had_kopecks:
            note = (
                "Сумма округлена до полных рублей (п. 6 ст. 52 НК РФ). " + note
            ).strip()
        return {
            "kind": kind.id,
            "title": kind.title,
            "article": kind.article,
            "amount": amount,
            "fee": fee,
            "breakdown": breakdown,
            "max_fee": max_fee,
            "note": note,
        }

    payer_key = payer if kind.payers else None
    if payer_key is None:
        payer_key = "individual" if kind.payers else None
    fee = _FIXED_FEES[kind_id][payer_key]  # KeyError невозможен: payer проверен в роутере
    label = (
        f"Фиксированная пошлина — {_fmt(fee)} ₽"
        + (
            f" ({PAYER_LABELS[payer_key]})"
            if payer_key is not None
            else ""
        )
    )
    return {
        "kind": kind.id,
        "title": kind.title,
        "article": kind.article,
        "amount": None,
        "fee": fee,
        "breakdown": [{"label": label, "value": fee}],
        "note": note,
    }
