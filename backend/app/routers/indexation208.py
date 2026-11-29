"""Калькулятор индексации присуждённых денежных сумм (идея #17).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..indexation208 import MAX_AMOUNT, MAX_CPI, calculate, info

router = APIRouter(tags=["indexation208"])


@router.get("/indexation-208")
def indexation_info():
    """Статья, метод расчёта и источники индексации."""
    return info()


def _money_field(value, label: str) -> Decimal:
    """Валидация денежной суммы (как в zpp_penalty, M-C3): конечность
    и максимум проверяются ДО Decimal-валидации Pydantic, иначе
    не-конечный Decimal роняет уже 422-ответ в 500."""
    if isinstance(value, bool):
        raise ValueError(f"{label} должна быть числом рублей")
    if isinstance(value, (int, float, str)):
        try:
            # Через str, чтобы float 100000.5 не дал 100000.4999...
            d = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            raise ValueError(f"{label} должна быть числом рублей")
        if not d.is_finite():
            raise ValueError(f"{label} должна быть конечным числом")
        if d > MAX_AMOUNT:
            raise ValueError(
                f"{label} не может превышать 1 000 000 000 000 ₽")
        return d
    raise ValueError(f"{label} должна быть числом рублей")


def _cpi_field(value, month: str) -> Decimal:
    """Валидация ИПЦ месяца: число, конечное, (0, 200]."""
    if isinstance(value, bool):
        raise ValueError(f"ИПЦ за {month} должен быть числом")
    if isinstance(value, (int, float, str)):
        try:
            d = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            raise ValueError(f"ИПЦ за {month} должен быть числом")
        if not d.is_finite():
            raise ValueError(
                f"ИПЦ за {month} должен быть конечным числом")
        if d <= 0:
            raise ValueError(
                f"ИПЦ за {month} должен быть больше 0")
        if d > MAX_CPI:
            raise ValueError(
                f"ИПЦ за {month} не может превышать 200%")
        return d
    raise ValueError(f"ИПЦ за {month} должен быть числом")


class MonthCPI(BaseModel):
    month: str  # "YYYY-MM"
    cpi: Decimal  # ИПЦ в процентах к предыдущему месяцу

    @field_validator("cpi", mode="before")
    @classmethod
    def cpi_must_be_number(cls, v):
        # Месяц ещё не известен на этом этапе — сообщение без месяца.
        return _cpi_field(v, "месяц")


class CalculateRequest(BaseModel):
    amount: Decimal  # сумма по решению суда
    decision_date: date  # дата вынесения решения
    execution_date: date  # день исполнения (день поступления денег)
    months: list[MonthCPI]  # ИПЦ за каждый месяц периода

    @field_validator("amount", mode="before")
    @classmethod
    def amount_must_be_money(cls, v):
        return _money_field(v, "сумма (amount)")

    @field_validator("months")
    @classmethod
    def months_must_not_be_empty(cls, v):
        if not v:
            raise ValueError(
                "список месяцев (months) не может быть пустым")
        return v


@router.post("/indexation-208/calculate", status_code=200)
def calculate_indexation(body: CalculateRequest):
    """Индексация присуждённой суммы по ст. 208 ГПК РФ.

    Неверная сумма, неверный ИПЦ, execution_date раньше
    decision_date, пропуск/дубликат/лишний месяц в months или
    плохой формат даты → 422.
    """
    try:
        return calculate(
            body.amount, body.decision_date, body.execution_date,
            [{"month": m.month, "cpi": m.cpi} for m in body.months])
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
