"""Калькулятор компенсации за задержку зарплаты (идея #20).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..salary_delay import MAX_AMOUNT, calculate, info

router = APIRouter(tags=["salary_delay"])


@router.get("/salary-delay")
def salary_delay_info():
    """Статья, формула, текущая ключевая ставка и вся её история."""
    return info()


class CalculateRequest(BaseModel):
    amount: Decimal  # невыплаченная в срок сумма в рублях (копейки допустимы)
    due_date: date  # установленный срок выплаты
    pay_date: date  # день фактического расчёта, включается в расчёт

    @field_validator("amount", mode="before")
    @classmethod
    def amount_must_be_money(cls, v):
        # bool — подкласс int, но суммой быть не может.
        if isinstance(v, bool):
            raise ValueError("сумма (amount) должна быть числом рублей")
        if isinstance(v, (int, float, str)):
            try:
                # Через str, чтобы float 100000.5 не дал 100000.4999...
                d = Decimal(str(v).strip())
            except (InvalidOperation, ValueError):
                raise ValueError("сумма (amount) должна быть числом рублей")
            # M-C3: finite + max проверяются ЗДЕСЬ, до Decimal-валидации
            # Pydantic: сам Pydantic отклоняет не-конечные Decimal
            # ошибкой finite_number, в которой лежит несериализуемый
            # Decimal('NaN') — и Starlette роняет уже 422-ответ в 500.
            if not d.is_finite():
                raise ValueError("сумма (amount) должна быть конечным числом")
            if d > MAX_AMOUNT:
                raise ValueError(
                    "сумма (amount) не может превышать 1 000 000 000 000 ₽"
                )
            return d
        raise ValueError("сумма (amount) должна быть числом рублей")


@router.post("/salary-delay/calculate", status_code=200)
def calculate_salary_delay(body: CalculateRequest):
    """Компенсация за задержку зарплаты по ст. 236 ТК РФ.

    Неверная сумма или due_date раньше 02.10.2016 (другой порядок
    расчёта, 1/300) -> 422. Неверный формат даты -> 422 (валидация
    pydantic). pay_date <= due_date — не ошибка: задержки нет,
    компенсация 0.
    """
    try:
        return calculate(body.amount, body.due_date, body.pay_date)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
