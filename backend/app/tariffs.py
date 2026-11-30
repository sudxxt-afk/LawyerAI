"""Tariffs and limits (plan section 15, API contract).

The built-in table below is the default. The Admin UI saves tariff
overrides (price / lawyer_per_day / docs_per_month) into the "admin"
settings row — :func:`get_effective_tariffs` merges them over the
defaults, so an admin price/limit change takes effect immediately,
without a restart and without editing code. Invalid stored values are
ignored (fail-closed to the built-in table).
"""
import copy
import json
import logging

logger = logging.getLogger(__name__)

# Admin-editable fields per tariff (the Admin UI edits exactly these)
# with their minimum allowed values: price and lawyer_per_day >= 0,
# docs_per_month >= -1 (-1 = unlimited).
_TARIFF_OVERRIDE_FIELDS = {
    "price": 0,
    "lawyer_per_day": 0,
    "docs_per_month": -1,
}


def _coerce_override(key: str, value) -> int | None:
    """Validate one admin override value; return the int or None to ignore it.

    Only real ints count — floats (1.5 -> int() would silently become 1),
    bools and strings are ignored, exactly like the PUT /settings/admin
    validation (422) enforces up front."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < _TARIFF_OVERRIDE_FIELDS[key]:
        return None
    return value


def get_effective_tariffs(db=None) -> dict:
    """Built-in tariffs merged with the admin-settings overrides (if any)."""
    merged = copy.deepcopy(TARIFFS)
    if db is None:
        return merged
    try:
        from .models import Setting

        row = db.get(Setting, "admin")
        if not row:
            return merged
        stored = json.loads(row.value_json or "{}")
        overrides = stored.get("tariffs") or {}
        if not isinstance(overrides, dict):
            return merged
        for tariff_id, patch in overrides.items():
            if tariff_id not in merged or not isinstance(patch, dict):
                continue
            for key in _TARIFF_OVERRIDE_FIELDS:
                if key in patch:
                    n = _coerce_override(key, patch[key])
                    if n is not None:
                        merged[tariff_id][key] = n
    except Exception:
        logger.warning("tariffs: failed to read admin overrides, "
                       "using defaults", exc_info=True)
    return merged


def get_tariff(name: str, db=None) -> dict:
    tariffs = get_effective_tariffs(db)
    tariff = tariffs.get(name or "free", tariffs["free"])
    return {**tariff, "price_kopecks": tariff["price"] * 100}


TARIFFS = {
    # max_cost_usd_per_day — дневной лимит РАСХОДОВ на модель (идея #24).
    # Счётчик запросов (lawyer_per_day) никогда не ограничивал траты:
    # 10 сообщений по 20 000 символов с глубоким поиском стоят в разы
    # дороже 10 коротких. Реальная цена — costs.py: deepseek-chat-v3.1
    # $0.25/1M вход, $0.95/1M выход; тяжёлый ответ юриста (~8k prompt +
    # ~2k completion) ≈ $0.004, обычный ≈ $0.0015. Капы — предохранитель
    # от неконтролируемых трат, а не второй счётчик запросов: у каждого
    # тарифа запас ~3–7x над обычными тратами его дневного лимита
    # запросов; срабатывают только при злоупотреблении (максимальные
    # входные тексты, глубокий поиск каждый раз, длинные ответы подряд).
    # None = без лимита. В мок-режиме траты 0.0, кап не срабатывает.
    "free": {
        "id": "free", "name": "Бесплатный", "price": 0, "currency": "RUB",
        "lawyer_per_day": 10, "general_per_day": 20, "docs_per_month": 1,
        "max_cost_usd_per_day": 0.15,
        "max_file_mb": 5, "review": False, "deep_search": False,
        "description": "Попробовать оба чата и один договор.",
        "features": ["10 запросов чата Юрист в день", "20 запросов обычного чата в день", "1 документ в месяц", "Файлы до 5 МБ"],
    },
    "standard": {
        "id": "standard", "name": "Стандарт", "price": 990, "currency": "RUB",
        "lawyer_per_day": 200, "general_per_day": 200, "docs_per_month": 30,
        "max_cost_usd_per_day": 2.0,
        "max_file_mb": 20, "review": False, "deep_search": True,
        "description": "Полный чат Юрист и каталог шаблонов для частных лиц и ИП.",
        "features": ["200 запросов чата Юрист в день", "200 запросов обычного чата в день", "30 документов в месяц", "Файлы до 20 МБ", "Глубокий поиск"],
    },
    "pro": {
        "id": "pro", "name": "Профи", "price": 2990, "currency": "RUB",
        "lawyer_per_day": 1000, "general_per_day": 1000, "docs_per_month": -1,
        "max_cost_usd_per_day": 5.0,
        "max_file_mb": 50, "review": True, "deep_search": True,
        "description": "Повышенные лимиты, проверка договора, глубокий поиск.",
        "features": ["1000 запросов чата Юрист в день", "1000 запросов обычного чата в день", "Документы без лимита", "Файлы до 50 МБ", "Проверка договора", "Глубокий поиск"],
    },
    "team": {
        "id": "team", "name": "Команда", "price": 4990, "currency": "RUB",
        "lawyer_per_day": 1000, "general_per_day": 1000, "docs_per_month": -1,
        "max_cost_usd_per_day": 5.0,
        "max_file_mb": 50, "review": True, "deep_search": True, "per_seat": True,
        "description": "Рабочее пространство: цена за участника, общие шаблоны и биллинг.",
        "features": ["1000 запросов чата Юрист в день", "1000 запросов обычного чата в день", "Документы без лимита", "Файлы до 50 МБ", "Проверка договора", "Глубокий поиск", "Общие шаблоны и биллинг"],
    },
}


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
    elif kind == "cost":
        # Идея #24: дневной лимит расходов на модель. Формат суммы —
        # доллары с двумя знаками, как в биллинге (cost_usd).
        cap = tariff.get("max_cost_usd_per_day")
        what = f"расходов на модель: ${cap:.2f} в день" if cap is not None else "расходов на модель"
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
