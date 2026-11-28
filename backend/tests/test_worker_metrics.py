"""Celery, AI and batch metrics: recorded where the events happen, and
exported from the workers' forked processes (prometheus_client multiprocess).

Before, these counters were declared but never incremented, so two Grafana
dashboards and two alerts stayed empty in production.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from prometheus_client import REGISTRY

from app.core import celery_metrics
from app.core.celery_app import celery_app
from app.core.database import SessionLocal
from app.core.metrics import record_ai_attempt, record_batch_finished
from app.crud import batch as batch_crud
from app.models.analysis_batch import AnalysisBatchStatus
from app.services.ai import monitoring

BACKEND = Path(__file__).resolve().parents[1]


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


# --- AI attempts and resume analyses ----------------------------------------------


def test_ai_attempt_counts_requests_latency_and_resume_analyses():
    before_ok = sample("ai_provider_requests_total", provider="groq", status="success")
    before_err = sample("ai_provider_requests_total", provider="groq", status="error")
    before_latency = sample("ai_provider_latency_seconds_count", provider="groq")
    before_done = sample("resume_analyses_total", status="completed")
    before_failed = sample("resume_analyses_total", status="failed")

    record_ai_attempt(kind="application", provider="groq", duration_ms=1500, failed=False)
    record_ai_attempt(kind="application", provider="groq", duration_ms=None, failed=True)
    record_ai_attempt(kind="vacancy", provider="groq", duration_ms=200, failed=False)

    assert sample("ai_provider_requests_total", provider="groq", status="success") == before_ok + 2
    assert sample("ai_provider_requests_total", provider="groq", status="error") == before_err + 1
    assert sample("ai_provider_latency_seconds_count", provider="groq") == before_latency + 2
    # Only application analyses are resume analyses.
    assert sample("resume_analyses_total", status="completed") == before_done + 1
    assert sample("resume_analyses_total", status="failed") == before_failed + 1


def test_unknown_providers_share_one_label():
    before = sample("ai_provider_requests_total", provider="other", status="error")
    record_ai_attempt(kind="vacancy", provider="made-up-provider", duration_ms=None, failed=True)
    record_ai_attempt(kind="vacancy", provider=None, duration_ms=None, failed=True)
    assert sample("ai_provider_requests_total", provider="other", status="error") == before + 2
    assert sample("ai_provider_requests_total", provider="made-up-provider", status="error") == 0


def test_the_monitoring_hook_records_metrics_even_when_storing_fails(monkeypatch):
    def broken_create_run(*args, **kwargs):
        raise RuntimeError("database down")

    monkeypatch.setattr(monitoring.run_crud, "create_run", broken_create_run)
    before = sample("ai_provider_requests_total", provider="openai", status="success")
    with SessionLocal() as db:
        monitoring.record_run(
            db, kind="application", cfg={"provider": "openai"}, duration_ms=900, owner_id=None
        )
    assert sample("ai_provider_requests_total", provider="openai", status="success") == before + 1


# --- batches ------------------------------------------------------------------------


def test_a_batch_is_counted_once_when_it_finishes(client, user):
    before = sample("batch_analyses_total", status="failed")
    with SessionLocal() as db:
        batch = batch_crud.create_batch(db, owner_id=user["id"], application_ids=[])
        batch_crud.update_batch(db, batch, status=AnalysisBatchStatus.RUNNING)
        assert sample("batch_analyses_total", status="failed") == before
        batch_crud.update_batch(db, batch, status=AnalysisBatchStatus.FAILED, finished_at=True)
        # Writing the final status again is not a second finished batch.
        batch_crud.update_batch(db, batch, status=AnalysisBatchStatus.FAILED, finished_at=True)
    assert sample("batch_analyses_total", status="failed") == before + 1


def test_completing_a_batch_counts_it_once(client, user):
    before = sample("batch_analyses_total", status="completed")
    with SessionLocal() as db:
        batch = batch_crud.create_batch(db, owner_id=user["id"], application_ids=[])
        batch_id = batch.id
        assert batch_crud.check_and_complete_batch(db, batch_id) is True
        assert batch_crud.check_and_complete_batch(db, batch_id) is True  # already completed
    assert sample("batch_analyses_total", status="completed") == before + 1


def test_record_batch_finished_takes_enum_or_text():
    before = sample("batch_analyses_total", status="cancelled")
    record_batch_finished(AnalysisBatchStatus.CANCELLED)
    record_batch_finished("CANCELLED")
    assert sample("batch_analyses_total", status="cancelled") == before + 2


# --- Celery tasks -------------------------------------------------------------------


@celery_app.task(name="tests.metrics_probe")
def metrics_probe(fail: bool = False) -> str:
    if fail:
        raise ValueError("probe failure")
    return "ok"


def test_task_runs_are_counted_by_final_state_and_timed():
    ok_before = sample("celery_task_events_total", task_name="tests.metrics_probe", status="SUCCESS")
    fail_before = sample("celery_task_events_total", task_name="tests.metrics_probe", status="FAILURE")
    timed_before = sample("celery_task_duration_seconds_count", task_name="tests.metrics_probe")

    metrics_probe.apply()
    # throw=False as in a worker: an eagerly propagated error would skip
    # Celery's postrun signal, which a real worker always sends.
    metrics_probe.apply(kwargs={"fail": True}, throw=False)

    assert sample("celery_task_events_total", task_name="tests.metrics_probe", status="SUCCESS") == ok_before + 1
    assert sample("celery_task_events_total", task_name="tests.metrics_probe", status="FAILURE") == fail_before + 1
    assert sample("celery_task_duration_seconds_count", task_name="tests.metrics_probe") == timed_before + 2
    assert celery_metrics._started == {}  # no start time left behind


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, None),
        ({"CELERY_METRICS_PORT": "9808"}, None),
        ({"PROMETHEUS_MULTIPROC_DIR": "/tmp/prometheus"}, None),
        ({"CELERY_METRICS_PORT": "9808", "PROMETHEUS_MULTIPROC_DIR": "/tmp/prometheus"}, (9808, "/tmp/prometheus")),
    ],
)
def test_the_metrics_server_needs_a_port_and_a_multiprocess_directory(monkeypatch, env, expected):
    monkeypatch.delenv("CELERY_METRICS_PORT", raising=False)
    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert celery_metrics.metrics_server_settings() == expected


def test_forked_worker_processes_are_summed_on_one_endpoint(tmp_path):
    """As in a worker container: two child processes run tasks, the main
    process serves the sum of both (a plain registry would see neither)."""
    script = textwrap.dedent(
        """
        import os, sys
        from multiprocessing import get_context

        def child(n):
            from app.core.metrics import CELERY_TASK_EVENTS_TOTAL, record_ai_attempt
            for _ in range(n):
                CELERY_TASK_EVENTS_TOTAL.labels(task_name="probe", status="SUCCESS").inc()
            record_ai_attempt(kind="application", provider="gemini", duration_ms=1000, failed=False)

        if __name__ == "__main__":
            ctx = get_context("fork")
            for n in (2, 3):
                p = ctx.Process(target=child, args=(n,))
                p.start()
                p.join()
                assert p.exitcode == 0
            from prometheus_client import CollectorRegistry, generate_latest
            from prometheus_client.multiprocess import MultiProcessCollector
            registry = CollectorRegistry()
            MultiProcessCollector(registry, path=os.environ["PROMETHEUS_MULTIPROC_DIR"])
            sys.stdout.write(generate_latest(registry).decode())
        """
    )
    env = {**os.environ, "PROMETHEUS_MULTIPROC_DIR": str(tmp_path), "PYTHONPATH": str(BACKEND)}
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert 'celery_task_events_total{status="SUCCESS",task_name="probe"} 5.0' in out
    assert 'resume_analyses_total{status="completed"} 2.0' in out
    assert 'ai_provider_requests_total{provider="gemini",status="success"} 2.0' in out
    # Gauges are one series for the container, not one per process id.
    assert "db_pool_size 0.0" in out
    assert "pid=" not in out
