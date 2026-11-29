"""Калькулятор неустойки по ЗоЗПП (идея #16).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..zpp_penalty import MAX_AMOUNT, MODES, calculate, info

router = APIRouter(tags=["zpp_penalty"])

# Нормализация режима: регистр и пробелы не важны, "23.1" и "23-1"
# — то же, что "article23-1" (как kind в gosposhlina).
MODE_ALIASES = {
    "article23": "article23",
    "23": "article23",
    "article23-1": "article23-1",
    "23.1": "article23-1",
    "23-1": "article23-1",
}


@router.get("/zpp-penalty")
def zpp_penalty_info():
    """Статья, режимы расчёта, формула и потолок неустойки."""
    return info()


def _money_field(value, label: str) -> Decimal:
    """Валидация денежной суммы (как в interest395, M-C3): конечность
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


class CalculateRequest(BaseModel):
    mode: str  # 'article23' | 'article23-1'
    amount: Decimal  # цена товара (ст. 23) или сумма предоплаты (ст. 23.1)
    paid: Decimal | None = None  # уплачено по договору (ст. 23, для потолка)
    start_date: date  # первый день просрочки (ст. 23) / день передачи по договору (ст. 23.1)
    end_date: date  # день исполнения, включается в расчёт

    @field_validator("mode")
    @classmethod
    def mode_must_be_known(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("режим расчёта (mode) обязателен")
        key = v.strip().lower().replace(" ", "")
        if key not in MODE_ALIASES:
            known = ", ".join(MODES)
            raise ValueError(
                "режим расчёта (mode) должен быть одним из: "
                f"{known}")
        return MODE_ALIASES[key]

    @field_validator("amount", mode="before")
    @classmethod
    def amount_must_be_money(cls, v):
        return _money_field(v, "сумма (amount)")

    @field_validator("paid", mode="before")
    @classmethod
    def paid_must_be_money(cls, v):
        if v is None:
            return None
        return _money_field(v, "уплаченная сумма (paid)")


@router.post("/zpp-penalty/calculate", status_code=200)
def calculate_zpp_penalty(body: CalculateRequest):
    """Неустойка по ст. 23 (1% цены товара) или ст. 23.1 (0,5%
    предоплаты) ЗоЗПП.

    Неверная сумма, end_date раньше start_date или неизвестный
    режим -> 422. Неверный формат даты -> 422 (валидация pydantic).
    """
    try:
        return calculate(body.mode, body.amount, body.start_date,
                         body.end_date, paid=body.paid)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
