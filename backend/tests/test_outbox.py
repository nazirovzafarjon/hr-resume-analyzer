"""Tests for Transactional Outbox pattern and background recovery."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select

from app.models.outbox import OutboxEvent, OutboxStatus
from app.services.outbox import (
    process_pending_outbox_events,
    publish_outbox_event,
    record_and_dispatch,
    record_outbox_event,
)


def test_record_and_publish_outbox_event_success(db_session):
    """Test standard outbox recording and immediate dispatch."""
    payload = {"application_id": 1, "force": False, "actor_id": 42}

    with patch("app.tasks.ai_analysis.analyze_single_application_task.delay") as mock_delay:
        event = record_and_dispatch(
            db_session,
            event_type="analyze_single_application",
            payload=payload,
        )

        assert mock_delay.call_count == 1
        mock_delay.assert_called_once_with(application_id=1, force=False, actor_id=42)

    db_session.refresh(event)
    assert event.status == OutboxStatus.PUBLISHED
    assert event.published_at is not None
    assert event.retry_count == 0


def test_outbox_dispatch_failure_and_recovery(db_session):
    """Test outbox recovery scanner picks up un-dispatched pending events."""
    payload = {"batch_id": 99}

    # 1. Simulate initial failure during dispatch (e.g. Redis unavailable)
    with patch(
        "app.tasks.ai_analysis.dispatch_batch_analysis_task.delay",
        side_effect=ConnectionError("Redis broker offline"),
    ):
        event = record_outbox_event(db_session, "dispatch_batch_analysis", payload)
        db_session.commit()
        db_session.refresh(event)

        success = publish_outbox_event(db_session, event)
        assert success is False

    db_session.refresh(event)
    assert event.status == OutboxStatus.PENDING
    assert event.retry_count == 1
    assert "Redis broker offline" in event.last_error

    # 2. Simulate time passing so the event passes the 10-second recovery threshold
    event.created_at = datetime.now(timezone.utc) - timedelta(seconds=20)
    db_session.commit()

    # 3. Recovery scanner runs with healthy broker
    with patch("app.tasks.ai_analysis.dispatch_batch_analysis_task.delay") as mock_delay:
        recovered = process_pending_outbox_events(db_session)
        assert recovered == 1
        mock_delay.assert_called_once_with(batch_id=99)

    db_session.refresh(event)
    assert event.status == OutboxStatus.PUBLISHED


def test_outbox_max_retries_marked_failed(db_session):
    """Test outbox events exceeding max retries are marked FAILED."""
    event = record_outbox_event(db_session, "send_email", {"recipient": "bad@example.com"})
    event.retry_count = 4  # Next failure will hit retry threshold 5
    db_session.commit()

    with patch(
        "app.tasks.notifications.send_email_task.delay",
        side_effect=ConnectionError("Permanent connection error"),
    ):
        success = publish_outbox_event(db_session, event)
        assert success is False

    db_session.refresh(event)
    assert event.status == OutboxStatus.FAILED
    assert event.retry_count == 5


def test_process_outbox_recovery_task(db_session):
    """Test Celery Beat periodic task for outbox recovery."""
    from app.tasks.outbox import process_outbox_recovery_task

    # Create an old pending event
    event = record_outbox_event(db_session, "dispatch_batch_analysis", {"batch_id": 101})
    event.created_at = datetime.now(timezone.utc) - timedelta(seconds=20)
    db_session.commit()

    with patch("app.tasks.ai_analysis.dispatch_batch_analysis_task.delay") as mock_delay:
        result = process_outbox_recovery_task(limit=10)
        assert result["status"] == "success"
        assert result["recovered_count"] == 1
        mock_delay.assert_called_once_with(batch_id=101)

    db_session.refresh(event)
    assert event.status == OutboxStatus.PUBLISHED


def result_store_gave_up() -> RuntimeError:
    """What Celery raises once its result store stays unreachable."""
    import redis.exceptions

    try:
        raise RuntimeError("Retry limit exceeded while trying to reconnect to the Celery result store backend") from (
            redis.exceptions.ConnectionError("Error 111 connecting to localhost:6379")
        )
    except RuntimeError as exc:
        return exc


def test_result_store_errors_do_not_fail_the_caller(db_session):
    """A queued action must not look failed when Celery's result store is down.

    With a wrong Redis URL Celery raises redis' own ConnectionError (not the
    builtin one) or, after its reconnect loop, a RuntimeError caused by it.
    The event is committed either way and the recovery scanner publishes it.
    """
    import redis.exceptions

    errors = [redis.exceptions.ConnectionError("Error 111 connecting to localhost:6379"), result_store_gave_up()]
    for error in errors:
        with patch("app.tasks.ai_analysis.analyze_single_application_task.delay", side_effect=error):
            event = record_and_dispatch(
                db_session,
                event_type="analyze_single_application",
                payload={"application_id": 1, "force": False, "actor_id": 42},
            )
        db_session.refresh(event)
        assert event.status == OutboxStatus.PENDING
        assert event.retry_count == 1
        assert event.last_error.startswith(type(error).__name__)


def test_errors_of_the_task_itself_still_reach_the_caller(db_session):
    """Eagerly run tasks (tests, CELERY_TASK_ALWAYS_EAGER) raise their own
    errors from delay(): those are not delivery problems and must not be
    turned into a pending event that would run the task again."""
    import pytest

    with patch(
        "app.tasks.ai_analysis.analyze_single_application_task.delay",
        side_effect=RuntimeError("provider exploded"),
    ):
        with pytest.raises(RuntimeError, match="provider exploded"):
            record_and_dispatch(
                db_session,
                event_type="analyze_single_application",
                payload={"application_id": 1, "force": False, "actor_id": 42},
            )


def test_old_finished_events_are_purged_and_pending_ones_kept(db_session):
    from app.tasks.outbox import purge_outbox_task

    old = datetime.now(timezone.utc) - timedelta(days=31)
    kept = []
    for status, created_at, keep in (
        (OutboxStatus.PUBLISHED, old, False),
        (OutboxStatus.FAILED, old, False),
        (OutboxStatus.PENDING, old, True),
        (OutboxStatus.PUBLISHED, datetime.now(timezone.utc), True),
    ):
        event = record_outbox_event(db_session, "send_email", {})
        event.status, event.created_at = status, created_at
        db_session.flush()
        if keep:
            kept.append(event.id)
    db_session.commit()

    assert purge_outbox_task.run() == {"deleted": 2}
    assert sorted(db_session.scalars(select(OutboxEvent.id))) == kept
