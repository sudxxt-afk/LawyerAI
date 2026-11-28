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
    """Integer 0..999_999_999_999_999 in words (no currency)."""
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + number_to_words(-n)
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
    """
    from decimal import Decimal, ROUND_HALF_UP

    dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rubles = int(dec)
    kopecks = int((dec - rubles) * 100)
    rub_words = number_to_words(rubles)
    result = f"{rub_words} {plural_form(rubles, _FORMS['ruble'])}"
    # Kopecks are feminine: «одна/две копейки», not «один/два».
    # Kopecks are always 0..99, so only the last triad matters.
    kop_words = " ".join(_triad_words(kopecks, feminine=True)) or "ноль"
    result += f" {kop_words} {plural_form(kopecks, _FORMS['kopeck'])}"
    return result[0].upper() + result[1:]
