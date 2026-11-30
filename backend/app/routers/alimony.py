"""Калькулятор алиментов и неустойки за их просрочку (идея #21).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..alimony import MAX_AMOUNT, calculate, info

router = APIRouter(tags=["alimony"])


@router.get("/alimony")
def alimony_info():
    """Статьи, доли по числу детей, ставка неустойки."""
    return info()


def _money_validator(v, name: str) -> Decimal:
    # bool — подкласс int, но суммой быть не может.
    if isinstance(v, bool):
        raise ValueError(f"сумма ({name}) должна быть числом рублей")
    if isinstance(v, (int, float, str)):
        try:
            # Через str, чтобы float 100000.5 не дал 100000.4999...
            d = Decimal(str(v).strip())
        except (InvalidOperation, ValueError):
            raise ValueError(f"сумма ({name}) должна быть числом рублей")
        # M-C3: finite + max проверяются ЗДЕСЬ, до Decimal-валидации
        # Pydantic: сам Pydantic отклоняет не-конечные Decimal
        # ошибкой finite_number, в которой лежит несериализуемый
        # Decimal('NaN') — и Starlette роняет уже 422-ответ в 500.
        if not d.is_finite():
            raise ValueError(f"сумма ({name}) должна быть конечным числом")
        if d > MAX_AMOUNT:
            raise ValueError(
                f"сумма ({name}) не может превышать 1 000 000 000 000 ₽"
            )
        return d
    raise ValueError(f"сумма ({name}) должна быть числом рублей")


class ArrearsItem(BaseModel):
    amount: Decimal  # сумма просроченного ежемесячного платежа в рублях
    start_date: date  # первый день просрочки
    end_date: date  # день расчёта, включается в расчёт

    @field_validator("amount", mode="before")
    @classmethod
    def amount_must_be_money(cls, v):
        return _money_validator(v, "arrears.amount")


class CalculateRequest(BaseModel):
    income: Decimal  # ежемесячный доход после удержания НДФЛ
    children_count: int  # число несовершеннолетних детей, 1..10
    arrears: list[ArrearsItem] = []  # просроченные платежи (необязательно)

    @field_validator("income", mode="before")
    @classmethod
    def income_must_be_money(cls, v):
        return _money_validator(v, "income")

    @field_validator("children_count", mode="before")
    @classmethod
    def children_must_be_int(cls, v):
        # bool — подкласс int, но числом детей быть не может; float
        # с дробной частью и строки с мусором — тоже нет.
        if isinstance(v, bool):
            raise ValueError(
                "число детей (children_count) должно быть целым числом"
            )
        if isinstance(v, int):
            return v
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, str):
            s = v.strip()
            if s.lstrip("-").isdigit():
                return int(s)
        raise ValueError(
            "число детей (children_count) должно быть целым числом"
        )


@router.post("/alimony/calculate", status_code=200)
def calculate_alimony(body: CalculateRequest):
    """Алименты по ст. 81 СК РФ и неустойка по ст. 115 СК РФ.

    Неверные суммы, число детей вне 1..10, первый день просрочки
    раньше 10.08.2018 (другая ставка неустойки, 0,5%) -> 422.
    Неверный формат даты -> 422 (валидация pydantic). День расчёта
    раньше первого дня просрочки — не ошибка: неустойка 0.
    """
    try:
        return calculate(
            body.income,
            body.children_count,
            [
                {
                    "amount": item.amount,
                    "start_date": item.start_date,
                    "end_date": item.end_date,
                }
                for item in body.arrears
            ],
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
