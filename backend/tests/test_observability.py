"""Tests for Phase 1 Observability & Monitoring: Sentry, Prometheus, Health Checks, Logging."""

from __future__ import annotations

import json
import logging
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.logging_config import JSONFormatter, scrub_log_message
from app.core import metrics
from app.core.sentry import _before_send, init_sentry
from app.main import create_app


def test_health_liveness_endpoint():
    """Verify /health/liveness returns HTTP 200 without external dependencies."""
    app = create_app()
    client = TestClient(app)
    response = client.get("/health/liveness")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "api"

    # Backward compatibility: /health must also return 200
    legacy_resp = client.get("/health")
    assert legacy_resp.status_code == 200


def test_health_readiness_endpoint():
    """Verify /health/readiness checks database, broker, and storage."""
    app = create_app()
    client = TestClient(app)
    response = client.get("/health/readiness")
    assert response.status_code in (200, 503)
    data = response.json()
    assert "status" in data
    assert "checks" in data
    assert "database" in data["checks"]
    assert "broker" in data["checks"]
    assert "storage" in data["checks"]


def test_health_readiness_fails_gracefully_on_db_down():
    """Verify readiness returns HTTP 503 if database connectivity fails."""
    app = create_app()
    client = TestClient(app)
    with patch("app.core.database.engine.connect", side_effect=Exception("Connection refused")):
        response = client.get("/health/readiness")
        assert response.status_code == 503
        data = response.json()
        assert data["status"] == "unready"
        assert data["checks"]["database"] == "unhealthy"


def test_prometheus_metrics_endpoint():
    """Verify /metrics exposes standard Prometheus text exposition format."""
    app = create_app()
    client = TestClient(app)

    # Issue a normal request first so counters are incremented
    client.get("/health")

    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers.get("content-type", "")
    content = response.text
    assert "http_requests_total" in content
    assert "http_request_duration_seconds" in content
    assert "db_pool_size" in content
    assert "celery_task_events_total" in content


def _endpoint_labels() -> set[str]:
    return {
        sample.labels["endpoint"]
        for metric in metrics.HTTP_REQUESTS_TOTAL.collect()
        for sample in metric.samples
    }


def test_metrics_label_requests_by_route_template_not_raw_path(client):
    """Public link tokens and IDs never become label values (cardinality, privacy)."""
    secret_token = "tok_Zx9-secret-link-0001"
    client.get(f"/api/public/applications/{secret_token}")
    client.get("/api/jobs/4242")
    client.get("/uploads/profile/secretfile0001.png")

    labels = _endpoint_labels()
    assert "/api/public/applications/{token}" in labels
    assert "/api/jobs/{job_id}" in labels
    assert not any(
        secret in label for label in labels for secret in (secret_token, "4242", "secretfile0001")
    )


def test_unmatched_paths_share_one_label(client):
    """A scanner cannot grow the metrics with one series per random path."""
    for i in range(5):
        client.get(f"/no-such-page-{i}")

    labels = _endpoint_labels()
    assert metrics.UNMATCHED_ENDPOINT in labels
    assert not any(label.startswith("/no-such-page") for label in labels)


def test_metrics_sum_every_process_in_multiprocess_mode(tmp_path, monkeypatch):
    """With several uvicorn workers a scrape reads the shared directory."""
    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    collected = []

    class FakeCollector:
        def __init__(self, registry):
            collected.append(registry)

    monkeypatch.setattr(metrics.multiprocess, "MultiProcessCollector", FakeCollector)
    response = metrics.metrics_endpoint_response()

    assert response.status_code == 200
    assert len(collected) == 1


def test_marking_the_process_dead_only_in_multiprocess_mode(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(metrics.multiprocess, "mark_process_dead", calls.append)

    monkeypatch.delenv("PROMETHEUS_MULTIPROC_DIR", raising=False)
    metrics.mark_metrics_process_dead()
    assert calls == []

    monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
    metrics.mark_metrics_process_dead()
    assert len(calls) == 1


def test_sentry_data_scrubbing():
    """Verify Sentry before_send strips sensitive tokens, cookies, passwords, and resume text."""
    raw_event = {
        "request": {
            "headers": {
                "Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.sensitive",
                "Cookie": "session_id=secret123; user=admin",
                "X-API-Key": "my-secret-key",
                "User-Agent": "Mozilla/5.0",
            },
            "data": {
                "email": "hr@example.com",
                "password": "SuperSecretPassword123!",
                "secret_key": "confidential_signing_key",
                "raw_resume": "Jane Doe, 10 years experience...",
            },
        },
        "extra": {
            "api_key": "FAKE_TEST_VALUE",
        },
    }

    sanitized = _before_send(raw_event, {})
    headers = sanitized["request"]["headers"]
    body = sanitized["request"]["data"]
    extra = sanitized["extra"]

    # Headers redacted
    assert headers["Authorization"] == "[REDACTED]"
    assert headers["Cookie"] == "[REDACTED]"
    assert headers["X-API-Key"] == "[REDACTED]"
    assert headers["User-Agent"] == "Mozilla/5.0"

    # Body redacted
    assert body["email"] == "hr@example.com"
    assert body["password"] == "[REDACTED]"
    assert body["secret_key"] == "[REDACTED]"
    assert body["raw_resume"] == "[REDACTED]"

    # Extra redacted
    assert extra["api_key"] == "[REDACTED]"


def test_sentry_disabled_gracefully_when_dsn_empty():
    """Verify init_sentry returns False and does not crash when SENTRY_DSN is empty."""
    with patch.object(settings, "SENTRY_DSN", ""):
        assert init_sentry() is False


def test_sentry_init_passes_only_options_the_installed_sdk_accepts():
    """With a DSN, init_sentry() starts Sentry with privacy options the SDK knows.

    sentry-sdk 3 removed ``send_default_pii``; passing it made ``init`` raise,
    which init_sentry() swallowed, so production silently ran without Sentry.
    The real ``init`` is replaced (it would patch the app globally) and its
    keyword arguments are bound to the SDK's own option signature instead.
    """
    import inspect

    import sentry_sdk
    from sentry_sdk.consts import ClientConstructor

    captured: dict = {}
    with (
        patch.object(settings, "SENTRY_DSN", "https://public@o0.ingest.sentry.io/0"),
        patch.object(sentry_sdk, "init", side_effect=lambda **kwargs: captured.update(kwargs)),
    ):
        assert init_sentry() is True

    inspect.signature(ClientConstructor.__init__).bind(None, **captured)  # TypeError on an unknown option
    assert captured["data_collection"]["user_info"] is False
    assert captured["data_collection"]["http_bodies"] == []
    assert captured["data_collection"]["stack_frame_variables"] is False
    assert captured["before_send"] is _before_send


def test_structured_json_logging_and_secret_masking():
    """Verify structured JSON formatter scrubs tokens and emits valid JSON."""
    formatter = JSONFormatter(service_name="test-api")
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname="test.py",
        lineno=10,
        msg='User login attempt for admin with password="SecretPassword123" and Bearer abc.def.ghi',
        args=(),
        exc_info=None,
    )
    setattr(record, "request_id", "req-12345")

    formatted = formatter.format(record)
    log_json = json.loads(formatted)

    assert log_json["service"] == "test-api"
    assert log_json["request_id"] == "req-12345"
    assert log_json["level"] == "INFO"
    # Secrets masked
    assert "SecretPassword123" not in log_json["message"]
    assert "[REDACTED]" in log_json["message"]
    assert "abc.def.ghi" not in log_json["message"]
    assert "[REDACTED_TOKEN]" in log_json["message"]


def test_scrub_log_message_standalone():
    """Verify standalone log scrubbing function."""
    assert scrub_log_message('Bearer secret_jwt_token_here') == 'Bearer [REDACTED_TOKEN]'
    assert scrub_log_message('password="mysecret"') == 'password="[REDACTED]"'
    assert scrub_log_message('api_key="fake-key-value"') == 'api_key="[REDACTED]"'


def test_rollback_quietly_never_replaces_the_handled_error(caplog):
    """A failing rollback (connection gone) is logged, not raised."""
    from unittest.mock import MagicMock

    from app.core.database import rollback_quietly

    db = MagicMock()
    db.rollback.side_effect = RuntimeError("connection is closed")
    with caplog.at_level("DEBUG", logger="app.core.database"):
        rollback_quietly(db)
    db.rollback.assert_called_once()
    assert "Rollback after a handled failure failed" in caplog.text
