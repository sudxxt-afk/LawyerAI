from app.num2words_ru import number_to_words, sum_to_words


def test_zero():
    assert sum_to_words(0) == "Ноль рублей ноль копеек"


def test_thousand():
    assert sum_to_words(1000) == "Одна тысяча рублей ноль копеек"


def test_123456_78():
    assert sum_to_words(123456.78) == (
        "Сто двадцать три тысячи четыреста пятьдесят шесть рублей "
        "семьдесят восемь копеек")


def test_one_ruble():
    assert sum_to_words(1) == "Один рубль ноль копеек"


def test_two_rubles_five_kopecks():
    assert sum_to_words(2.05) == "Два рубля пять копеек"


def test_five_rubles():
    assert sum_to_words(5) == "Пять рублей ноль копеек"


def test_million():
    assert sum_to_words(1000000) == "Один миллион рублей ноль копеек"


def test_number_to_words():
    assert number_to_words(0) == "ноль"
    assert number_to_words(21) == "двадцать один"
    assert number_to_words(1002) == "одна тысяча два"
    assert number_to_words(2000000) == "два миллиона"
