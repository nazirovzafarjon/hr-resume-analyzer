"""Prometheus metrics collector and instrumentor.

Collects system, API, Celery, database connection pool, and business metrics
without high-cardinality labels or personal identifiable information (PII).
"""

from __future__ import annotations

import logging
import os
import time
from typing import Callable
from fastapi import Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import AI_PROVIDER_BASE_URLS, settings

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------------------
# Metric Instruments
# ------------------------------------------------------------------------------

# 1. API HTTP Metrics
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total count of HTTP requests processed by endpoint and status",
    ["method", "endpoint", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "endpoint"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

# 2. Database Connection Pool Metrics
# "livesum": in multiprocess mode (Celery workers, and the API with several
# uvicorn workers) one series, summed over the live processes, instead of one
# per process id. A single process ignores it.
DB_POOL_SIZE = Gauge(
    "db_pool_size", "Current configured database connection pool size", multiprocess_mode="livesum"
)
DB_POOL_CHECKED_IN = Gauge(
    "db_pool_checked_in", "Database connections currently idle in pool", multiprocess_mode="livesum"
)
DB_POOL_CHECKED_OUT = Gauge(
    "db_pool_checked_out", "Database connections currently in use", multiprocess_mode="livesum"
)
DB_POOL_OVERFLOW = Gauge(
    "db_pool_overflow", "Database overflow connections currently active", multiprocess_mode="livesum"
)

# 3. Celery Background Processing Metrics
CELERY_TASK_EVENTS_TOTAL = Counter(
    "celery_task_events_total",
    "Total count of Celery tasks processed by name and terminal status",
    ["task_name", "status"],
)

CELERY_TASK_DURATION_SECONDS = Histogram(
    "celery_task_duration_seconds",
    "Duration of Celery background task execution in seconds",
    ["task_name"],
    buckets=(0.1, 0.5, 1.0, 5.0, 15.0, 30.0, 60.0, 120.0, 300.0),
)

# 4. Business & AI Operations Metrics
RESUME_ANALYSES_TOTAL = Counter(
    "resume_analyses_total",
    "Total count of single resume analyses executed",
    ["status"],
)

BATCH_ANALYSES_TOTAL = Counter(
    "batch_analyses_total",
    "Total count of batch resume analysis jobs processed",
    ["status"],
)

AI_PROVIDER_REQUESTS_TOTAL = Counter(
    "ai_provider_requests_total",
    "Total count of outbound requests made to external AI providers",
    ["provider", "status"],
)

AI_PROVIDER_LATENCY_SECONDS = Histogram(
    "ai_provider_latency_seconds",
    "Outbound AI provider request latency in seconds",
    ["provider"],
    buckets=(0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0, 60.0),
)


# ------------------------------------------------------------------------------
# Helpers & Middleware
# ------------------------------------------------------------------------------

#: The ``endpoint`` label of a request that matched no route.
UNMATCHED_ENDPOINT = "unmatched"

#: How often one process refreshes its pool gauges outside a scrape.
_POOL_GAUGE_INTERVAL_SECONDS = 1.0
_pool_gauges_updated_at = 0.0


def _route_template(request: Request) -> str:
    """The matched route as a template (``/api/jobs/{job_id}``), never the raw path.

    The raw path would put tokens from public links into the metrics and let
    anyone create a new series per request (``/x1``, ``/x2``...) until the
    process runs out of memory. Unmatched paths share one label.

    Built from the path and the matched ``path_params`` (public ASGI scope
    keys): each parameter's value is put back as ``{name}``. Routing sets
    ``endpoint`` only when a route or mount matched.
    """
    scope = request.scope
    if scope.get("endpoint") is None:
        return UNMATCHED_ENDPOINT
    path = scope.get("path") or "/"
    params = scope.get("path_params") or {}
    simple = {str(value): name for name, value in params.items() if "/" not in str(value)}
    segments = [
        "{" + simple[segment] + "}" if segment in simple else segment for segment in path.split("/")
    ]
    template = "/".join(segments)
    # A ``{name:path}`` value spans segments (mounts such as /uploads).
    for name, value in params.items():
        text = str(value)
        if "/" in text and template.endswith("/" + text):
            template = template[: -len(text)] + "{" + name + "}"
    return template


def multiprocess_dir() -> str | None:
    """prometheus_client's multiprocess directory, when this process uses one."""
    return os.environ.get("PROMETHEUS_MULTIPROC_DIR", "").strip() or None


def _refresh_pool_gauges() -> None:
    """Keep this process's pool gauges current (at most once a second).

    With several API processes a scrape is served by one of them; the others'
    gauges would otherwise hold whatever they had at their own last scrape.
    """
    global _pool_gauges_updated_at
    now = time.monotonic()
    if now - _pool_gauges_updated_at < _POOL_GAUGE_INTERVAL_SECONDS:
        return
    _pool_gauges_updated_at = now
    from app.core.database import engine

    update_db_pool_metrics(engine)


def mark_metrics_process_dead() -> None:
    """Drop this process's live gauges from the shared directory (shutdown)."""
    if multiprocess_dir() is None:
        return
    try:
        multiprocess.mark_process_dead(os.getpid())
    except Exception:  # noqa: BLE001 -- metrics must never break shutdown
        logger.debug("Could not mark the metrics process dead", exc_info=True)


class PrometheusMiddleware(BaseHTTPMiddleware):
    """Measures request count and duration per route."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if not settings.PROMETHEUS_METRICS_ENABLED or request.url.path in ("/metrics", "/health", "/health/liveness"):
            return await call_next(request)

        start_time = time.perf_counter()
        method = request.method
        endpoint = UNMATCHED_ENDPOINT

        try:
            response = await call_next(request)
            status_code = str(response.status_code)
        except Exception:
            status_code = "500"
            raise
        finally:
            duration = time.perf_counter() - start_time
            # Routing has run by now and left the matched route in the scope.
            endpoint = _route_template(request)
            HTTP_REQUESTS_TOTAL.labels(
                method=method, endpoint=endpoint, status_code=status_code
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=method, endpoint=endpoint
            ).observe(duration)
            _refresh_pool_gauges()

        return response


def update_db_pool_metrics(engine) -> None:
    """Read connection pool counters from SQLAlchemy engine and update Prometheus gauges."""
    try:
        pool = engine.pool
        if hasattr(pool, "size"):
            DB_POOL_SIZE.set(pool.size())
            DB_POOL_CHECKED_IN.set(pool.checkedin())
            DB_POOL_CHECKED_OUT.set(pool.checkedout())
            DB_POOL_OVERFLOW.set(pool.overflow())
    except Exception:  # noqa: BLE001 -- metrics must never break /metrics
        logger.debug("Could not read database pool metrics", exc_info=True)


def record_ai_attempt(*, kind: str, provider: str | None, duration_ms: int | None, failed: bool) -> None:
    """Count one AI provider attempt (and, for applications, one resume analysis).

    Called from the AI monitoring hook, in the API and in the workers. The
    provider label only takes known provider names, so a value can never
    multiply the series; metrics never break an analysis.
    """
    try:
        label = provider if provider in AI_PROVIDER_BASE_URLS else "other"
        AI_PROVIDER_REQUESTS_TOTAL.labels(provider=label, status="error" if failed else "success").inc()
        if duration_ms is not None:
            AI_PROVIDER_LATENCY_SECONDS.labels(provider=label).observe(duration_ms / 1000)
        if kind == "application":
            RESUME_ANALYSES_TOTAL.labels(status="failed" if failed else "completed").inc()
    except Exception:  # noqa: BLE001 -- metrics must never break analysis
        logger.debug("Could not record AI attempt metrics", exc_info=True)


def record_batch_finished(status: object) -> None:
    """Count a batch analysis reaching a final status (completed, failed, cancelled)."""
    try:
        BATCH_ANALYSES_TOTAL.labels(status=str(getattr(status, "value", status)).lower()).inc()
    except Exception:  # noqa: BLE001
        logger.debug("Could not record batch metrics", exc_info=True)


def metrics_endpoint_response() -> Response:
    """Generate Prometheus exposition text response.

    With ``PROMETHEUS_MULTIPROC_DIR`` set (several uvicorn workers, see
    ``WEB_CONCURRENCY``) the answer sums every API process, whichever one
    serves the scrape; otherwise it is this process's own registry.
    """
    from app.core.database import engine
    update_db_pool_metrics(engine)
    if multiprocess_dir() is not None:
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        data = generate_latest(registry)
    else:
        data = generate_latest()
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)
