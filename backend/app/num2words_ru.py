"""Russian sum-in-words (сумма прописью) with correct grammar.

Supports amounts 0 .. 999_999_999_999_999.99 (rubles + kopecks).
Grammar: рубль/рубля/рублей, копейка/копейки/копеек, тысяча/тысячи/тысяч
(feminine), миллион/миллиона/миллионов, миллиард/миллиарда/миллиардов,
триллион/триллиона/триллионов.
"""

_ONES_M = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь",
           "восемь", "девять"]
_ONES_F = ["", "одна", "две", "три", "четыре", "пять", "шесть", "семь",
           "восемь", "девять"]
_TEENS = ["десять", "одиннадцать", "двенадцать", "тринадцать",
          "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать",
          "восемнадцать", "девятнадцать"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят",
         "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот",
             "шестьсот", "семьсот", "восемьсот", "девятьсот"]

# (singular, genitive-singular 2-4, genitive-plural 5+)
_FORMS = {
    "ruble": ("рубль", "рубля", "рублей"),
    "kopeck": ("копейка", "копейки", "копеек"),
    "thousand": ("тысяча", "тысячи", "тысяч"),
    "million": ("миллион", "миллиона", "миллионов"),
    "billion": ("миллиард", "миллиарда", "миллиардов"),
    "trillion": ("триллион", "триллиона", "триллионов"),
}


def plural_form(n: int, forms) -> str:
    """Pick correct plural form for n (Russian 1/2-4/5-0 rule)."""
    n = abs(n) % 100
    if 11 <= n <= 14:
        return forms[2]
    n %= 10
    if n == 1:
        return forms[0]
    if 2 <= n <= 4:
        return forms[1]
    return forms[2]


def _triad_words(n: int, feminine: bool) -> list:
    """Words for a 0..999 triad."""
    ones = _ONES_F if feminine else _ONES_M
    out = []
    h, rest = divmod(n, 100)
    if h:
        out.append(_HUNDREDS[h])
    if 10 <= rest <= 19:
        out.append(_TEENS[rest - 10])
    else:
        t, o = divmod(rest, 10)
        if t:
            out.append(_TENS[t])
        if o:
            out.append(ones[o])
    return out


def number_to_words(n: int) -> str:
    """Integer 0..999_999_999_999_999 in words (no currency).

    Negative numbers get a «минус» prefix; >= 10^15 raises ValueError
    instead of silently dropping the top triad («один триллион» for a
    quadrillion) — the docstring promises only up to 999 trillion.
    """
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + number_to_words(-n)
    if n >= 10 ** 15:
        raise ValueError(
            "сумма прописью поддерживается до 999 999 999 999 999,99 ₽")
    scales = [
        (10 ** 12, "trillion", False),
        (10 ** 9, "billion", False),
        (10 ** 6, "million", False),
        (10 ** 3, "thousand", True),
    ]
    parts = []
    for value, key, feminine in scales:
        triad, n = divmod(n, value)
        if triad:
            parts.extend(_triad_words(triad, feminine))
            parts.append(plural_form(triad, _FORMS[key]))
    if n:
        parts.extend(_triad_words(n, False))
    return " ".join(parts)


def sum_to_words(amount) -> str:
    """Amount (float/Decimal/str/int) -> 'сто двадцать три рубля 45 копеек'.

    Capitalised first letter. Kopecks always present as two digits in words.
    Negative amounts («Минус пять рублей пятьдесят копеек») work: the
    sign is taken before splitting rubles/kopecks, so kopecks can never
    go negative and index the word tables from the end (the old code
    turned -5.50 into «…девятьсот пятьдесят копеек»). Amounts >= 10^15
    raise ValueError (see number_to_words); non-finite amounts too.
    The documents router converts any exception here to 422.
    """
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

    try:
        raw = Decimal(str(amount))
    except (InvalidOperation, ValueError):
        raise ValueError("сумма прописью: некорректная сумма")
    if not raw.is_finite():
        raise ValueError("сумма прописью: сумма должна быть конечным числом")
    if abs(raw) >= Decimal(10 ** 15):
        raise ValueError(
            "сумма прописью поддерживается до 999 999 999 999 999,99 ₽")
    dec = raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = dec < 0
    dec = abs(dec)
    rubles = int(dec)
    kopecks = int((dec - rubles) * 100)
    rub_words = number_to_words(rubles)
    result = f"{rub_words} {plural_form(rubles, _FORMS['ruble'])}"
    # Kopecks are feminine: «одна/две копейки», not «один/два».
    # Kopecks are always 0..99, so only the last triad matters.
    kop_words = " ".join(_triad_words(kopecks, feminine=True)) or "ноль"
    result += f" {kop_words} {plural_form(kopecks, _FORMS['kopeck'])}"
    if negative:
        result = "минус " + result
    return result[0].upper() + result[1:]
