"""Калькулятор срока исковой давности (идея #19).

Публичные эндпоинты — как каталог шаблонов (/templates/public):
без авторизации и без тарифа, только чтение/вычисление, без БД.
"""
from datetime import date as dt_date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator, model_validator

from ..limitation import MAX_EVENTS, SUSPENSION_KINDS, calculate, info

router = APIRouter(tags=["limitation_period"])

EVENT_TYPES = ("interruption", "suspension", "court")


@router.get("/limitation-period")
def limitation_info():
    """Статьи ГК РФ, виды событий, исключения ст. 208."""
    return info()


class LimitationEvent(BaseModel):
    type: str  # interruption | suspension | court
    date: dt_date | None = None  # перерыв (ст. 203): дата признания долга
    kind: str | None = None  # приостановка (ст. 202): основание
    start: dt_date | None = None  # пауза/иск: начало интервала
    end: dt_date | None = None  # пауза/иск: конец интервала
    description: str | None = None  # пояснение (до 200 знаков)

    @model_validator(mode="after")
    def check_shape(self):
        if self.type not in EVENT_TYPES:
            raise ValueError(
                "тип события (type) должен быть одним из: "
                + ", ".join(EVENT_TYPES))
        if self.description is not None and len(self.description) > 200:
            raise ValueError(
                "пояснение (description) — не более 200 знаков")
        if self.type == "interruption":
            if self.date is None:
                raise ValueError(
                    "для перерыва (interruption) нужна дата (date)")
            if self.start is not None or self.end is not None:
                raise ValueError(
                    "для перерыва (interruption) указывайте только дату "
                    "(date), без интервала start/end")
        else:
            if self.start is None or self.end is None:
                raise ValueError(
                    "для паузы и обращения в суд нужны начало и конец "
                    "интервала (start, end)")
            if self.end < self.start:
                raise ValueError(
                    "конец интервала (end) не может быть раньше начала "
                    "(start)")
            if self.type == "suspension":
                if self.kind is None:
                    raise ValueError(
                        "для приостановки (suspension) нужно основание "
                        "(kind)")
                if self.kind not in SUSPENSION_KINDS:
                    raise ValueError(
                        "основание приостановки (kind) должно быть одним "
                        "из: " + ", ".join(SUSPENSION_KINDS))
        return self


class CalculateRequest(BaseModel):
    start_date: dt_date  # день, когда узнали о нарушении (ст. 200 п. 1)
    violation_date: dt_date | None = None  # день нарушения права (ст. 196 п. 2)
    events: list[LimitationEvent] = []

    @field_validator("events")
    @classmethod
    def events_must_be_bounded(cls, v):
        if len(v) > MAX_EVENTS:
            raise ValueError(
                f"слишком много событий: не более {MAX_EVENTS}")
        return v


@router.post("/limitation-period/calculate", status_code=200)
def calculate_limitation(body: CalculateRequest):
    """Последний день для подачи иска по общему 3-летнему сроку
    (ст. 196 п. 1 ГК РФ) с учётом перерывов (ст. 203),
    приостановок (ст. 202), обращения в суд (ст. 204) и
    10-летнего предела (ст. 196 п. 2).

    Неверные даты, неизвестный тип/основание события, перерыв
    раньше начала течения срока или нарушение позже даты, когда
    о нём узнали, → 422.
    """
    try:
        return calculate(
            body.start_date,
            body.violation_date,
            [
                {
                    "type": e.type,
                    "date": e.date,
                    "kind": e.kind,
                    "start": e.start,
                    "end": e.end,
                }
                for e in body.events
            ])
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
