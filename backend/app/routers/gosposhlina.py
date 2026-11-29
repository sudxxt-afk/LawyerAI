"""Калькулятор госпошлины (идея #14).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..gosposhlina import GOSPOSHLINA_KINDS, PAYERS, calculate, kind_to_dict

router = APIRouter(tags=["gosposhlina"])


@router.get("/gosposhlina")
def list_gosposhlina_kinds():
    """Список видов расчёта: ключ, название, статья, нужна ли сумма иска."""
    return [kind_to_dict(k) for k in GOSPOSHLINA_KINDS]


class CalculateRequest(BaseModel):
    kind: str
    amount: int | None = None  # цена иска в целых рублях
    payer: str | None = None  # 'individual' | 'legal'

    @field_validator("kind")
    @classmethod
    def kind_must_not_be_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("вид расчёта (kind) обязателен")
        # Как deadlines (coordinator follow-up): вид нечувствителен к
        # регистру и пробелам — " DIVORCE " и "Divorce" тоже работают.
        return v.strip().lower()

    @field_validator("amount")
    @classmethod
    def amount_must_be_positive_int(cls, v: int | None) -> int | None:
        if v is None:
            return None
        # bool — подкласс int, но ценой иска быть не может.
        if isinstance(v, bool):
            raise ValueError("цена иска (amount) должна быть целым числом рублей")
        if v <= 0:
            raise ValueError("цена иска (amount) должна быть больше 0")
        return v

    @field_validator("payer")
    @classmethod
    def payer_must_be_known(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if v not in PAYERS:
            raise ValueError(
                f"плательщик (payer) должен быть одним из: {', '.join(PAYERS)}"
            )
        return v


@router.post("/gosposhlina/calculate", status_code=200)
def calculate_gosposhlina(body: CalculateRequest):
    """Сумма госпошлины для вида расчёта и (где нужна) цены иска.

    Неизвестный вид, отсутствующая цена иска там, где она нужна,
    или неверный плательщик -> 422.
    """
    try:
        return calculate(body.kind, amount=body.amount, payer=body.payer)
    except KeyError:
        known = ", ".join(k.id for k in GOSPOSHLINA_KINDS)
        raise HTTPException(
            status_code=422,
            detail=f"Неизвестный вид расчёта: {body.kind!r}. "
                   f"Доступные виды: {known}.",
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
