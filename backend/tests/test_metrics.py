"""Тесты /metrics (IDEAS.md #12): формат Prometheus, реальные
счётчики, 5xx, доступ только для админа, средняя стоимость из БД."""
import re

import pytest


def _metric_value(text, name, labels=None):
    """Значение метрики name с заданными метками (None — нет такой строки)."""
    for line in text.splitlines():
        if line.startswith("#") or not line.startswith(name):
            continue
        rest = line[len(name):]
        if rest and rest[0] not in "{ ":
            continue
        if labels:
            m = re.match(r"\{([^}]*)\}\s+(\S+)", rest)
            if not m:
                continue
            got = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
            if any(got.get(k) != v for k, v in labels.items()):
                continue
            return float(m.group(2))
        m = re.match(r"\s+(\S+)", rest)
        if m:
            return float(m.group(1))
    return None


@pytest.fixture(autouse=True)
def _reset_metrics():
    from app.metrics import COLLECTOR

    COLLECTOR.reset()
    yield
    COLLECTOR.reset()


def _get_metrics(client, headers):
    r = client.get("/api/metrics", headers=headers)
    assert r.status_code == 200, r.text
    return r.text


def test_metrics_requires_auth(client):
    r = client.get("/api/metrics")
    assert r.status_code == 401


def test_metrics_forbidden_for_user(client, user_headers):
    headers, _email = user_headers
    r = client.get("/api/metrics", headers=headers)
    assert r.status_code == 403


def test_metrics_format_admin_ok(client, admin_headers):
    r = client.get("/api/metrics", headers=admin_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "version=0.0.4" in r.headers["content-type"]
    body = r.text
    assert "# TYPE lawyerai_http_requests_total counter" in body
    assert "# TYPE lawyerai_http_errors_5xx_total counter" in body
    assert "# TYPE lawyerai_http_request_duration_seconds summary" in body
    assert "# TYPE lawyerai_process_uptime_seconds gauge" in body
    assert "# TYPE lawyerai_model_cost_usd_total gauge" in body
    assert "# TYPE lawyerai_model_cost_usd_average_per_call gauge" in body
    assert _metric_value(body, "lawyerai_process_uptime_seconds") > 0


def test_requests_counter_grows(client, admin_headers):
    before = _get_metrics(client, admin_headers)
    base = _metric_value(before, "lawyerai_http_requests_total",
                         {"method": "GET", "path": "/health", "status": "200"}) or 0
    for _ in range(3):
        assert client.get("/health").status_code == 200
    after = _get_metrics(client, admin_headers)
    value = _metric_value(after, "lawyerai_http_requests_total",
                          {"method": "GET", "path": "/health", "status": "200"})
    assert value == base + 3


def test_5xx_counted(client, admin_headers):
    # APIRoute, как все реальные роуты приложения: его matches() кладёт
    # сам роут в scope["route"], поэтому middleware видит шаблон пути.
    # (Голый starlette Route этого не делает — для него путь был бы
    # "unmatched", но в проде таких роутов нет.)
    from fastapi import Request
    from fastapi.routing import APIRoute

    from app.main import app

    def _boom(request: Request):
        raise RuntimeError("boom для теста метрик")

    route = APIRoute("/_metrics-test-boom", endpoint=_boom, methods=["GET"])
    app.routes.append(route)
    try:
        before = _get_metrics(client, admin_headers)
        base_errors = _metric_value(before, "lawyerai_http_errors_5xx_total") or 0
        # Исключение в эндпоинте всплывает в тест (raise_server_exceptions),
        # а middleware уже записал 500 в finally до этого.
        with pytest.raises(RuntimeError):
            client.get("/_metrics-test-boom")
    finally:
        app.routes.remove(route)
    after = _get_metrics(client, admin_headers)
    assert _metric_value(after, "lawyerai_http_errors_5xx_total") == base_errors + 1
    assert _metric_value(
        after, "lawyerai_http_requests_total",
        {"method": "GET", "path": "/_metrics-test-boom", "status": "500"}) == 1


def test_latency_summary_present(client, admin_headers):
    for _ in range(2):
        assert client.get("/health").status_code == 200
    body = _get_metrics(client, admin_headers)
    labels = {"method": "GET", "path": "/health"}
    assert _metric_value(body, "lawyerai_http_request_duration_seconds",
                         {**labels, "quantile": "0.5"}) is not None
    assert _metric_value(body, "lawyerai_http_request_duration_seconds",
                         {**labels, "quantile": "0.95"}) is not None
    assert _metric_value(body,
                         "lawyerai_http_request_duration_seconds_count",
                         labels) >= 2
    assert _metric_value(body,
                         "lawyerai_http_request_duration_seconds_sum",
                         labels) >= 0


def test_avg_cost_from_real_db_rows(client, admin_headers, user_headers):
    """Средняя стоимость — из реальных UsageCounter, а не из памяти."""
    from app.db import SessionLocal
    from app.models import UsageCounter, User

    headers, email = user_headers
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(email=email.lower()).first()
        assert user is not None
        db.add(UsageCounter(user_id=user.id, date="2099-01-01",
                            lawyer_requests=2, chat_requests=1,
                            docs_generated=0, tokens=1000, cost_usd=0.03))
        db.commit()
        rows = db.query(UsageCounter).all()
        calls = sum(r.lawyer_requests + r.chat_requests + r.docs_generated
                    for r in rows)
        cost = sum(r.cost_usd or 0.0 for r in rows)
        tokens = sum(r.tokens or 0 for r in rows)
    finally:
        db.close()
    assert calls >= 3 and cost >= 0.03
    body = _get_metrics(client, admin_headers)
    assert _metric_value(body, "lawyerai_model_calls_total") == calls
    assert _metric_value(body, "lawyerai_model_tokens_total") == tokens
    assert _metric_value(body, "lawyerai_model_cost_usd_total") == pytest.approx(
        round(cost, 6), abs=1e-6)
    assert _metric_value(body,
                         "lawyerai_model_cost_usd_average_per_call") == pytest.approx(
        round(cost / calls, 6), abs=1e-6)
