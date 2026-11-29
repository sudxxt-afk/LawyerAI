"""Калькулятор процессуальных сроков (идея #13).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from ..deadlines import DEADLINE_KINDS, calculate, kind_to_dict

router = APIRouter(tags=["deadlines"])


@router.get("/deadlines")
def list_deadline_kinds():
    """Список видов сроков: id, название, статья, единица, значение."""
    return [kind_to_dict(k) for k in DEADLINE_KINDS]


class CalculateRequest(BaseModel):
    kind: str
    event_date: date

    @field_validator("kind")
    @classmethod
    def kind_must_not_be_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("вид срока (kind) обязателен")
        # Kind ids are lowercase kebab-case: "APPEAL-CIVIL" and
        # " appeal-civil " are the same kind, not a 422 (LOW).
        return v.strip().lower()


@router.post("/deadlines/calculate", status_code=200)
def calculate_deadline(body: CalculateRequest):
    """Точный последний день действия для вида срока и даты события.

    Неизвестный вид срока или некорректная дата -> 422.
    Плохой формат даты (не YYYY-MM-DD) отклоняет сам Pydantic -> 422.
    """
    try:
        return calculate(body.kind, body.event_date)
    except KeyError:
        known = ", ".join(k.id for k in DEADLINE_KINDS)
        raise HTTPException(
            status_code=422,
            detail=f"Неизвестный вид срока: {body.kind!r}. "
                   f"Доступные виды: {known}.",
        )
