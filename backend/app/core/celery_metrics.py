"""Prometheus metrics of the Celery workers.

Every task run is counted by name and final state (``celery_task_events_total``)
and timed (``celery_task_duration_seconds``), through Celery's signals, so no
task has to remember to do it. The AI and batch counters are recorded where
those events happen (:mod:`app.core.metrics`).

Workers run tasks in forked child processes, which a plain in-memory registry
cannot see from one HTTP endpoint. With ``PROMETHEUS_MULTIPROC_DIR`` set (a
tmpfs per worker container), prometheus_client keeps each process's values in
files there, and the main worker process serves their sum on
``CELERY_METRICS_PORT`` for Prometheus. Without both variables (development,
tests) the signals still count in-process and no server starts.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

from celery.signals import task_postrun, task_prerun, worker_init, worker_process_shutdown

from app.core.metrics import CELERY_TASK_DURATION_SECONDS, CELERY_TASK_EVENTS_TOTAL

logger = logging.getLogger(__name__)

#: Start times of the tasks running in this process, by task id.
_started: dict[str, float] = {}


@task_prerun.connect
def _task_started(task_id: str | None = None, **_: Any) -> None:
    if task_id:
        _started[task_id] = time.perf_counter()


@task_postrun.connect
def _task_finished(
    task_id: str | None = None, task: Any = None, state: str | None = None, **_: Any
) -> None:
    try:
        name = getattr(task, "name", None) or "unknown"
        CELERY_TASK_EVENTS_TOTAL.labels(task_name=name, status=state or "UNKNOWN").inc()
        started = _started.pop(task_id, None) if task_id else None
        if started is not None:
            CELERY_TASK_DURATION_SECONDS.labels(task_name=name).observe(time.perf_counter() - started)
    except Exception:  # noqa: BLE001 -- metrics must never fail a task
        logger.debug("Could not record task metrics", exc_info=True)


def metrics_server_settings() -> tuple[int, str] | None:
    """(port, directory) when this worker should serve /metrics, else None."""
    port = os.environ.get("CELERY_METRICS_PORT", "").strip()
    directory = os.environ.get("PROMETHEUS_MULTIPROC_DIR", "").strip()
    if not port or not directory:
        return None
    return int(port), directory


@worker_init.connect
def _serve_metrics(**_: Any) -> None:
    """Serve the summed metrics of all worker processes (main process only)."""
    config = metrics_server_settings()
    if config is None:
        return
    port, directory = config
    from prometheus_client import CollectorRegistry, start_http_server
    from prometheus_client.multiprocess import MultiProcessCollector

    registry = CollectorRegistry()
    MultiProcessCollector(registry, path=directory)
    start_http_server(port, registry=registry)
    logger.info("Worker metrics on :%s/metrics", port)


@worker_process_shutdown.connect
def _process_exited(pid: int | None = None, **_: Any) -> None:
    """Drop a recycled child's live gauges (``--max-tasks-per-child``)."""
    if metrics_server_settings() is None:
        return
    from prometheus_client import multiprocess

    multiprocess.mark_process_dead(pid or os.getpid())
