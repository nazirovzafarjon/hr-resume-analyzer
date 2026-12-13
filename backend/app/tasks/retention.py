"""Daily candidate data retention (see ``app.services.data_retention``)."""

from __future__ import annotations

from typing import Any

from app.core.celery_app import celery_app


@celery_app.task(name="app.tasks.retention.purge_expired_candidate_data_task")
def purge_expired_candidate_data_task() -> dict[str, Any]:
    """Delete candidate data past its retention period (Celery beat, daily)."""
    from app.core.database import SessionLocal
    from app.services.data_retention import purge_expired_candidate_data

    with SessionLocal() as db:
        return purge_expired_candidate_data(db).as_dict()
