"""Tariffs and limits (plan section 15, API contract)."""
TARIFFS = {
    "free": {
        "id": "free", "name": "Бесплатный", "price": 0, "currency": "RUB",
        "lawyer_per_day": 10, "general_per_day": 20, "docs_per_month": 1,
        "max_file_mb": 5, "review": False, "deep_search": False,
        "description": "Попробовать оба чата и один договор.",
        "features": ["10 запросов чата Юрист в день", "20 запросов обычного чата в день", "1 документ в месяц", "Файлы до 5 МБ"],
    },
    "standard": {
        "id": "standard", "name": "Стандарт", "price": 990, "currency": "RUB",
        "lawyer_per_day": 200, "general_per_day": 200, "docs_per_month": 30,
        "max_file_mb": 20, "review": False, "deep_search": True,
        "description": "Полный чат Юрист и каталог шаблонов для частных лиц и ИП.",
        "features": ["200 запросов чата Юрист в день", "200 запросов обычного чата в день", "30 документов в месяц", "Файлы до 20 МБ", "Глубокий поиск"],
    },
    "pro": {
        "id": "pro", "name": "Профи", "price": 2990, "currency": "RUB",
        "lawyer_per_day": 1000, "general_per_day": 1000, "docs_per_month": -1,
        "max_file_mb": 50, "review": True, "deep_search": True,
        "description": "Повышенные лимиты, проверка договора, глубокий поиск.",
        "features": ["1000 запросов чата Юрист в день", "1000 запросов обычного чата в день", "Документы без лимита", "Файлы до 50 МБ", "Проверка договора", "Глубокий поиск"],
    },
    "team": {
        "id": "team", "name": "Команда", "price": 4990, "currency": "RUB",
        "lawyer_per_day": 1000, "general_per_day": 1000, "docs_per_month": -1,
        "max_file_mb": 50, "review": True, "deep_search": True, "per_seat": True,
        "description": "Рабочее пространство: цена за участника, общие шаблоны и биллинг.",
        "features": ["1000 запросов чата Юрист в день", "1000 запросов обычного чата в день", "Документы без лимита", "Файлы до 50 МБ", "Проверка договора", "Глубокий поиск", "Общие шаблоны и биллинг"],
    },
}


def get_tariff(name: str) -> dict:
    tariff = TARIFFS.get(name or "free", TARIFFS["free"])
    return {**tariff, "price_kopecks": tariff["price"] * 100}


def limit_exceeded_response(tariff: dict, kind: str) -> dict:
    """Body for 402 responses when a limit is exhausted (plan 15).

    The message always states the actual limit number, e.g.
    «исчерпан лимит документов: 1 в месяц», never a bare kind name.
    """
    if kind == "docs":
        limit = tariff["docs_per_month"]
        what = f"документов: {limit} в месяц" if limit >= 0 else "документов"
        when = "Лимит обновится в следующем месяце."
    elif kind == "lawyer":
        what = f"запросов чата Юрист: {tariff['lawyer_per_day']} в день"
        when = "Лимит обновится завтра."
    elif kind == "general":
        what = f"запросов обычного чата: {tariff['general_per_day']} в день"
        when = "Лимит обновится завтра."
    else:
        what = kind
        when = "Лимит обновится завтра."
    return {
        "detail": "limit_exceeded",
        "message": f"Лимит тарифа «{tariff['name']}» исчерпан: {what}. "
                   f"{when} Следующий тариф даёт больше.",
        "tariff": tariff["id"],
        "kind": kind,
    }
