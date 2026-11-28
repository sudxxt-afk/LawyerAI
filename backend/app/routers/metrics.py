"""GET /metrics — Prometheus-метрики, только для админа (IDEAS.md #12).

Эндпоинт не публичный: без токена — 401, для обычного пользователя —
403 (deps.require_admin). Во время maintenance mode /metrics остаётся
доступен админу, как /api/admin/* (см. main.maintenance_mode).
"""
from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from ..deps import require_admin
from ..metrics import COLLECTOR, render_prometheus
from ..models import User

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
def metrics(admin: User = Depends(require_admin)):
    return PlainTextResponse(
        render_prometheus(COLLECTOR),
        media_type="text/plain; version=0.0.4; charset=utf-8")
