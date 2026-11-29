"""Калькулятор процентов по ст. 395 ГК РФ (идея #15).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..interest395 import calculate, info

router = APIRouter(tags=["interest395"])


@router.get("/interest-395")
def interest_395_info():
    """Статья, формула, текущая ключевая ставка и вся её история."""
    return info()


class CalculateRequest(BaseModel):
    amount: Decimal  # сумма долга в рублях (копейки допустимы)
    start_date: date  # первый день просрочки
    end_date: date  # день оплаты, включается в расчёт

    @field_validator("amount", mode="before")
    @classmethod
    def amount_must_be_money(cls, v):
        # bool — подкласс int, но суммой долга быть не может.
        if isinstance(v, bool):
            raise ValueError("сумма долга (amount) должна быть числом рублей")
        if isinstance(v, (int, float, str)):
            try:
                # Через str, чтобы float 100000.5 не дал 100000.4999...
                return Decimal(str(v).strip())
            except (InvalidOperation, ValueError):
                raise ValueError("сумма долга (amount) должна быть числом рублей")
        raise ValueError("сумма долга (amount) должна быть числом рублей")


@router.post("/interest-395/calculate", status_code=200)
def calculate_interest_395(body: CalculateRequest):
    """Проценты за пользование чужими денежными средствами.

    Неверная сумма, end_date раньше start_date или start_date
    раньше 01.08.2016 (другой порядок расчёта) -> 422.
    Неверный формат даты -> 422 (валидация pydantic).
    """
    try:
        return calculate(body.amount, body.start_date, body.end_date)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
