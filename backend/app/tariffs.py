"""Tariffs and limits (plan section 15, API contract)."""
TARIFFS = {
    "free": {
        "id": "free", "name": "Бесплатный", "price": 0, "currency": "RUB",
        "lawyer_per_day": 10, "general_per_day": 20, "docs_per_month": 1,
        "max_file_mb": 5, "review": False, "deep_search": False,
        "description": "Попробовать оба чата и один договор.",
    },
    "standard": {
        "id": "standard", "name": "Стандарт", "price": 990, "currency": "RUB",
        "lawyer_per_day": 200, "general_per_day": 200, "docs_per_month": 30,
        "max_file_mb": 20, "review": False, "deep_search": True,
        "description": "Полный чат Юрист и каталог шаблонов для частных лиц и ИП.",
    },
    "pro": {
        "id": "pro", "name": "Профи", "price": 2990, "currency": "RUB",
        "lawyer_per_day": 1000, "general_per_day": 1000, "docs_per_month": -1,
        "max_file_mb": 50, "review": True, "deep_search": True,
        "description": "Повышенные лимиты, проверка договора, глубокий поиск.",
    },
    "team": {
        "id": "team", "name": "Команда", "price": 4990, "currency": "RUB",
        "lawyer_per_day": 1000, "general_per_day": 1000, "docs_per_month": -1,
        "max_file_mb": 50, "review": True, "deep_search": True, "per_seat": True,
        "description": "Рабочее пространство: цена за участника, общие шаблоны и биллинг.",
    },
}


def get_tariff(name: str) -> dict:
    tariff = TARIFFS.get(name or "free", TARIFFS["free"])
    return {**tariff, "price_kopecks": tariff["price"] * 100}


def limit_exceeded_response(tariff: dict, kind: str) -> dict:
    """Body for 402 responses when a limit is exhausted (plan 15)."""
    names = {"lawyer": "запросов чата Юрист", "general": "запросов обычного чата",
             "docs": "документов"}
    return {
        "detail": "limit_exceeded",
        "message": f"Лимит тарифа «{tariff['name']}» исчерпан: {names.get(kind, kind)}. "
                   "Лимит обновится завтра (документы — в следующем месяце). "
                   "Следующий тариф даёт больше.",
        "tariff": tariff["id"],
        "kind": kind,
    }
