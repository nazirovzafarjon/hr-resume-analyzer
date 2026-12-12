"""Candidate data retention (app.services.data_retention): what goes, what stays."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.file_storage import get_file_storage
from app.models.application import AnalysisStatus, Application, ApplicationStatus
from app.models.application_form import ApplicationResponse
from app.models.application_status_history import ApplicationStatusHistory
from app.models.audit_log import AuditLog
from app.models.candidate_account import CandidateAccount
from app.models.interview import Interview
from app.services import data_retention
from tests.payloads import APPLICATION_PAYLOAD

NOW = datetime.now(timezone.utc)
OLD = NOW - timedelta(days=200)  # past the 183-day default
RECENT = NOW - timedelta(days=30)


def _cv(content: bytes = b"%PDF cv") -> str:
    key = f"resumes/{uuid4().hex}.pdf"
    get_file_storage().save(key, content)
    return key


def _age_file(key: str, when: datetime) -> None:
    path = Path(settings.UPLOAD_DIR) / key
    os.utime(path, (when.timestamp(), when.timestamp()))


def _application(application_factory, job_id, *, at: datetime = OLD, resume: bool = True, **fields) -> int:
    response = application_factory(job_id, payload={**APPLICATION_PAYLOAD, "email": f"{uuid4().hex[:8]}@example.com"})
    assert response.status_code == 201, response.text
    application_id = response.json()["id"]
    with SessionLocal() as db:
        db.execute(
            update(Application)
            .where(Application.id == application_id)
            .values(created_at=at, submitted_at=at, resume_path=_cv() if resume else "", **fields)
        )
        db.execute(
            update(ApplicationStatusHistory)
            .where(ApplicationStatusHistory.application_id == application_id)
            .values(created_at=at)
        )
        db.commit()
    return application_id


def _resume_of(application_id: int) -> str:
    with SessionLocal() as db:
        return db.get(Application, application_id).resume_path


def _exists(application_id: int) -> bool:
    with SessionLocal() as db:
        return db.get(Application, application_id) is not None


def _purge():
    with SessionLocal() as db:
        return data_retention.purge_expired_candidate_data(db, now=NOW)


def test_an_inactive_application_and_its_files_are_deleted(application_factory, sample_job):
    application_id = _application(application_factory, sample_job["id"])
    resume = _resume_of(application_id)
    other_file = _cv(b"%PDF portfolio")
    with SessionLocal() as db:
        db.add(ApplicationResponse(
            application_id=application_id,
            responses=[
                {"type": "file", "key": "resume", "value": resume},
                {"type": "file", "key": "portfolio", "value": other_file},
                {"type": "text", "key": "note", "value": "resumes/not-a-file-field.pdf"},
            ],
        ))
        db.commit()

    result = _purge()

    assert result.applications == 1 and result.files == 2
    assert not _exists(application_id)
    storage = get_file_storage()
    assert not storage.exists(resume) and not storage.exists(other_file)
    with SessionLocal() as db:
        assert db.scalars(select(ApplicationResponse).where(ApplicationResponse.application_id == application_id)).first() is None
        audit_row = db.scalars(select(AuditLog).where(AuditLog.action == "RETENTION_PURGE")).one()
        # Counts only: nothing that was deleted is copied into the audit log.
        assert audit_row.details["applications"] == 1
        assert "@" not in str(audit_row.details)


def test_recent_hired_and_busy_applications_stay(application_factory, sample_job):
    recent = _application(application_factory, sample_job["id"], at=RECENT)
    hired = _application(application_factory, sample_job["id"], application_status=ApplicationStatus.HIRED)
    analyzing = _application(application_factory, sample_job["id"], analysis_status=AnalysisStatus.ANALYZING)

    assert _purge().applications == 0
    for application_id in (recent, hired, analyzing):
        assert _exists(application_id)
        assert get_file_storage().exists(_resume_of(application_id))


def test_recent_activity_keeps_an_old_application(application_factory, sample_job, user):
    status_changed = _application(application_factory, sample_job["id"])
    interviewed = _application(application_factory, sample_job["id"])
    with SessionLocal() as db:
        db.add(ApplicationStatusHistory(application_id=status_changed, status="reviewing", created_at=RECENT))
        db.add(Interview(candidate_id=interviewed, hr_id=user["id"], interviewer="Ann", scheduled_at=RECENT, created_at=OLD, updated_at=OLD))
        db.commit()

    assert _purge().applications == 0
    assert _exists(status_changed) and _exists(interviewed)


def test_retention_can_be_turned_off(application_factory, sample_job, monkeypatch):
    monkeypatch.setattr(settings, "CANDIDATE_DATA_RETENTION_DAYS", 0)
    application_id = _application(application_factory, sample_job["id"])
    assert data_retention.retention_cutoff(NOW) is None
    assert _purge().applications == 0
    assert _exists(application_id)


def test_a_shorter_period_is_respected(application_factory, sample_job, monkeypatch):
    monkeypatch.setattr(settings, "CANDIDATE_DATA_RETENTION_DAYS", 20)
    application_id = _application(application_factory, sample_job["id"], at=RECENT)
    assert _purge().applications == 1
    assert not _exists(application_id)


def test_stale_candidate_accounts_go_active_ones_stay(application_factory, sample_job):
    image = f"profile/{uuid4().hex}.png"
    get_file_storage().save(image, b"\x89PNG")
    with SessionLocal() as db:
        stale = CandidateAccount(
            email=f"old-{uuid4().hex[:6]}@example.com", full_name="Old", profile_image=f"/uploads/{image}",
            created_at=OLD, updated_at=OLD, last_login_at=OLD,
        )
        active = CandidateAccount(
            email=f"new-{uuid4().hex[:6]}@example.com", full_name="New",
            created_at=OLD, updated_at=OLD, last_login_at=RECENT,
        )
        with_application = CandidateAccount(
            email=f"app-{uuid4().hex[:6]}@example.com", full_name="Applied",
            created_at=OLD, updated_at=OLD, last_login_at=OLD,
        )
        db.add_all([stale, active, with_application])
        db.commit()
        ids = (stale.id, active.id, with_application.id)
    kept = _application(application_factory, sample_job["id"], at=RECENT)
    with SessionLocal() as db:
        db.execute(update(Application).where(Application.id == kept).values(candidate_account_id=ids[2]))
        db.commit()

    result = _purge()

    assert result.candidate_accounts == 1
    with SessionLocal() as db:
        assert db.get(CandidateAccount, ids[0]) is None
        assert db.get(CandidateAccount, ids[1]) is not None
        assert db.get(CandidateAccount, ids[2]) is not None
    assert not get_file_storage().exists(image)


def test_old_exports_and_orphaned_cvs_are_swept(application_factory, sample_job):
    storage = get_file_storage()
    storage.save("exports/old_report.xlsx", b"table")
    storage.save("exports/new_report.xlsx", b"table")
    _age_file("exports/old_report.xlsx", NOW - timedelta(days=2))
    orphan = _cv(b"%PDF orphan")
    fresh_orphan = _cv(b"%PDF just uploaded")
    _age_file(orphan, NOW - timedelta(days=3))
    kept = _application(application_factory, sample_job["id"], at=RECENT)
    _age_file(_resume_of(kept), NOW - timedelta(days=3))

    result = _purge()

    assert result.exports == 1 and result.orphaned_files == 1
    assert not storage.exists("exports/old_report.xlsx") and storage.exists("exports/new_report.xlsx")
    assert not storage.exists(orphan)
    assert storage.exists(fresh_orphan)  # may belong to a submission in flight
    assert storage.exists(_resume_of(kept))


def test_hr_deleting_an_application_deletes_its_cv(client, user, application_factory, sample_job):
    application_id = _application(application_factory, sample_job["id"], at=RECENT)
    resume = _resume_of(application_id)

    response = client.delete(f"/api/applications/{application_id}", headers=user["headers"])

    assert response.status_code == 204
    assert not get_file_storage().exists(resume)


def test_the_beat_task_runs_the_purge(application_factory, sample_job):
    from app.core.celery_app import celery_app
    from app.tasks.retention import purge_expired_candidate_data_task

    _application(application_factory, sample_job["id"], at=NOW - timedelta(days=400))
    assert "purge-expired-candidate-data-daily" in celery_app.conf.beat_schedule
    assert purge_expired_candidate_data_task.run()["applications"] == 1


@pytest.mark.parametrize("value", ["", "/etc/passwd", "resumes/../x.pdf", None])
def test_unsafe_file_references_are_never_deleted(value):
    application = Application(resume_path=value or "")
    response = ApplicationResponse(responses=[{"type": "file", "value": value}])
    assert data_retention.stored_file_keys(application, response) == set()


def test_a_large_backlog_is_deleted_in_batches(application_factory, sample_job, monkeypatch):
    monkeypatch.setattr(data_retention, "BATCH_SIZE", 2)
    ids = [_application(application_factory, sample_job["id"], resume=False) for _ in range(5)]
    assert _purge().applications == 5
    assert not any(_exists(i) for i in ids)
