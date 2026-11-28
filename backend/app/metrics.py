"""Prometheus-метрики без внешних зависимостей (IDEAS.md #12).

Счётчики живут в памяти процесса и обновляются middleware на каждый
запрос (см. metrics_middleware ниже), а не являются заглушкой.
Стоимость модели берётся из реальных UsageCounter в БД
(deps.bump_counter пишет их после каждого вызова модели), поэтому
средняя стоимость считается из реальных записей, а не из счётчиков
в памяти. Рендер — текстовый формат Prometheus 0.0.4, только stdlib.
"""
import logging
import threading
import time
from collections import deque

logger = logging.getLogger("lawyerai.metrics")

_STARTED_AT = time.monotonic()
_MAX_SAMPLES = 512  # хранимых замеров latency на (method, path) для p50/p95
_QUANTILES = (0.5, 0.95)


def uptime_seconds() -> float:
    """Время жизни процесса в секундах."""
    return time.monotonic() - _STARTED_AT


def _escape_label(value: str) -> str:
    return (str(value).replace("\\", r"\\").replace('"', r'\"')
            .replace("\n", r"\n"))


def _quantile(sorted_samples: list, q: float) -> float:
    if not sorted_samples:
        return 0.0
    idx = min(len(sorted_samples) - 1, max(0, int(q * len(sorted_samples))))
    return sorted_samples[idx]


class MetricsCollector:
    """Потокобезопасные счётчики HTTP-запросов текущего процесса."""

    def __init__(self):
        self._lock = threading.Lock()
        self._requests = {}        # (method, path, status) -> int
        self._errors_5xx = 0
        self._duration_sum = {}    # (method, path) -> float seconds
        self._duration_count = {}  # (method, path) -> int
        self._samples = {}         # (method, path) -> deque[float]

    def record(self, method: str, path: str, status: int, duration: float):
        with self._lock:
            key = (method, path, str(status))
            self._requests[key] = self._requests.get(key, 0) + 1
            if status >= 500:
                self._errors_5xx += 1
            dkey = (method, path)
            self._duration_sum[dkey] = self._duration_sum.get(dkey, 0.0) + duration
            self._duration_count[dkey] = self._duration_count.get(dkey, 0) + 1
            samples = self._samples.get(dkey)
            if samples is None:
                samples = self._samples[dkey] = deque(maxlen=_MAX_SAMPLES)
            samples.append(duration)

    def reset(self):
        """Сброс счётчиков (для тестов; в проде не вызывается)."""
        with self._lock:
            self._requests.clear()
            self._errors_5xx = 0
            self._duration_sum.clear()
            self._duration_count.clear()
            self._samples.clear()

    def snapshot(self):
        with self._lock:
            return {
                "requests": dict(self._requests),
                "errors_5xx": self._errors_5xx,
                "duration_sum": dict(self._duration_sum),
                "duration_count": dict(self._duration_count),
                "samples": {k: sorted(v) for k, v in self._samples.items()},
            }


# Единственный коллектор процесса; middleware и /metrics делят его.
COLLECTOR = MetricsCollector()


def model_cost_stats():
    """Реальная статистика вызовов модели из UsageCounter.

    Возвращает (calls, tokens, cost_usd_total, avg_cost_per_call).
    При недоступности БД — нули, а не исключение: /metrics не должен
    падать из-за счётчиков.
    """
    try:
        from .db import SessionLocal
        from .models import UsageCounter

        db = SessionLocal()
        try:
            rows = db.query(UsageCounter).all()
        finally:
            db.close()
    except Exception:
        logger.warning("model_cost_stats: чтение БД не удалось, отдаём нули",
                       exc_info=True)
        return 0, 0, 0.0, 0.0
    calls = sum(r.lawyer_requests + r.chat_requests + r.docs_generated
                for r in rows)
    tokens = sum(r.tokens or 0 for r in rows)
    cost = sum(r.cost_usd or 0.0 for r in rows)
    avg = round(cost / calls, 6) if calls else 0.0
    return calls, tokens, round(cost, 6), avg


def render_prometheus(collector: MetricsCollector) -> str:
    """Текст в формате Prometheus 0.0.4 из снепшота коллектора."""
    snap = collector.snapshot()
    calls, tokens, cost_total, cost_avg = model_cost_stats()
    lines = []

    lines.append("# HELP lawyerai_http_requests_total Total HTTP requests.")
    lines.append("# TYPE lawyerai_http_requests_total counter")
    for (method, path, status), count in sorted(snap["requests"].items()):
        lines.append(
            f'lawyerai_http_requests_total{{method="{_escape_label(method)}",'
            f'path="{_escape_label(path)}",status="{status}"}} {count}')

    lines.append("# HELP lawyerai_http_errors_5xx_total "
                 "Total HTTP responses with status 5xx.")
    lines.append("# TYPE lawyerai_http_errors_5xx_total counter")
    lines.append(f"lawyerai_http_errors_5xx_total {snap['errors_5xx']}")

    lines.append("# HELP lawyerai_http_request_duration_seconds "
                 "HTTP request latency in seconds.")
    lines.append("# TYPE lawyerai_http_request_duration_seconds summary")
    for (method, path), count in sorted(snap["duration_count"].items()):
        labels = (f'method="{_escape_label(method)}",'
                  f'path="{_escape_label(path)}"')
        samples = snap["samples"].get((method, path), [])
        for q in _QUANTILES:
            lines.append(
                f'lawyerai_http_request_duration_seconds{{{labels},'
                f'quantile="{q}"}} {_quantile(samples, q):.6f}')
        total = snap["duration_sum"].get((method, path), 0.0)
        lines.append(
            f"lawyerai_http_request_duration_seconds_sum{{{labels}}} "
            f"{total:.6f}")
        lines.append(
            f"lawyerai_http_request_duration_seconds_count{{{labels}}} {count}")

    lines.append("# HELP lawyerai_process_uptime_seconds "
                 "Process uptime in seconds.")
    lines.append("# TYPE lawyerai_process_uptime_seconds gauge")
    lines.append(f"lawyerai_process_uptime_seconds {uptime_seconds():.3f}")

    lines.append("# HELP lawyerai_model_calls_total "
                 "Model calls recorded in usage_counters (all time).")
    lines.append("# TYPE lawyerai_model_calls_total gauge")
    lines.append(f"lawyerai_model_calls_total {calls}")
    lines.append("# HELP lawyerai_model_tokens_total "
                 "Model tokens recorded in usage_counters (all time).")
    lines.append("# TYPE lawyerai_model_tokens_total gauge")
    lines.append(f"lawyerai_model_tokens_total {tokens}")
    lines.append("# HELP lawyerai_model_cost_usd_total "
                 "Real model cost in USD, all time (usage_counters).")
    lines.append("# TYPE lawyerai_model_cost_usd_total gauge")
    lines.append(f"lawyerai_model_cost_usd_total {cost_total:.6f}")
    lines.append("# HELP lawyerai_model_cost_usd_average_per_call "
                 "Average real model cost in USD per call.")
    lines.append("# TYPE lawyerai_model_cost_usd_average_per_call gauge")
    lines.append(f"lawyerai_model_cost_usd_average_per_call {cost_avg:.6f}")

    return "\n".join(lines) + "\n"


def _route_path(request) -> str:
    """Шаблон пути из роута (без конкретных id — иначе раздует
    кардинальность меток); 'unmatched' для запросов мимо роутов."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path or "unmatched"


async def metrics_middleware(request, call_next):
    """Считает каждый запрос: метод, шаблон пути, статус, latency.

    Регистрируется ПОСЛЕДНИМ в main.py, поэтому выполняется ПЕРВЫМ
    (Starlette: последний добавленный middleware — самый внешний) и
    видит даже 429 от rate limit и 503 от maintenance mode.
    Необработанное исключение в эндпоинте — это 500: записываем его
    в finally и даём исключению всплыть к ServerErrorMiddleware.
    """
    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        COLLECTOR.record(request.method, _route_path(request),
                         status_code, time.perf_counter() - start)
