"""Async endpoints must not hold a pooled connection while they wait.

The load test (loadtest/) found that 20 parallel CV uploads kept 20
connections checked out through PDF reading and the AI call. The pool ran dry,
the next checkout blocked the event loop for the whole pool timeout, and the
API froze for every user. These tests pin the fix: the connection is back in
the pool whenever the endpoint awaits something slow.
"""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import engine, release_connection
from app.models.application_form import ApplicationForm
from app.models.job import Job
from app.routers import applications as applications_router
from app.routers import public as public_router
from app.services import cv_upload
from app.services.ai import cv_parser
from app.services.ai.cv_parser import CVFacts
from tests.payloads import JOB_PAYLOAD
from tests.test_application_forms import create_job_with_form, submit_application

CV_TEXT = b"Aziz Karimov\nEmail: aziz.karimov@example.com\nPhone: +998 90 123 45 67\n"
FACTS = CVFacts(
    full_name="Aziz Karimov", full_name_confident=True, years_of_experience=5, years_confident=True
)


def test_engine_uses_the_configured_pool():
    assert engine.pool.size() == settings.DB_POOL_SIZE
    assert engine.pool._max_overflow == settings.DB_MAX_OVERFLOW
    assert engine.pool._timeout == settings.DB_POOL_TIMEOUT


def test_release_connection_ends_the_transaction(db_session):
    db_session.execute(select(Job.id).limit(1))
    assert db_session.in_transaction()

    release_connection(db_session)

    assert not db_session.in_transaction()


def test_release_connection_refuses_unsaved_changes(db_session):
    db_session.add(Job(**JOB_PAYLOAD, owner_id=1))

    with pytest.raises(RuntimeError):
        release_connection(db_session)


@pytest.fixture
def platform_ai(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 0)
    monkeypatch.setattr(settings, "AI_API_KEY", "sk-platform-test")
    monkeypatch.setattr(cv_upload, "check_email_domain", lambda email: cv_upload.EMAIL_OK)
    applications_router.reset_rate_limits()
    yield
    applications_router.reset_rate_limits()


def test_parse_cv_holds_no_connection_while_reading_and_asking_the_ai(client, user, platform_ai):
    job = client.post("/api/jobs", json=JOB_PAYLOAD, headers=user["headers"]).json()
    checked_out: dict[str, int] = {}
    real_extract = applications_router.extract_resume_text

    def extract(path):
        checked_out["pdf"] = engine.pool.checkedout()
        return real_extract(path)

    async def ask_ai(*args, **kwargs):
        checked_out["ai"] = engine.pool.checkedout()
        return FACTS

    with (
        patch.object(applications_router, "extract_resume_text", side_effect=extract),
        patch.object(cv_parser, "read_cv_facts", new_callable=AsyncMock, side_effect=ask_ai),
    ):
        response = client.post(
            f"/api/applications/parse-cv?job_id={job['id']}",
            files={"file": ("cv.txt", CV_TEXT, "text/plain")},
            headers=user["headers"],
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ai_status"] == "completed"
    assert body["name"] == "Aziz Karimov"
    assert body["job_id"] == job["id"]
    assert checked_out == {"pdf": 0, "ai": 0}


def test_parse_cv_unknown_job_is_404_and_leaks_no_connection(client, user, platform_ai):
    response = client.post(
        "/api/applications/parse-cv?job_id=999999",
        files={"file": ("cv.txt", CV_TEXT, "text/plain")},
        headers=user["headers"],
    )
    assert response.status_code == 404
    assert engine.pool.checkedout() == 0


def test_public_submit_holds_no_connection_while_the_upload_arrives(client, user, monkeypatch):
    job = create_job_with_form(client, user["headers"])
    token = job["application_form"]["public_token"]
    fields = job["application_form"]["fields"]
    seen: dict[str, int] = {}
    real_store = public_router._store_submission

    def store(*args, **kwargs):
        # Called after the body was read: nothing may still be checked out.
        seen["before_store"] = engine.pool.checkedout()
        return real_store(*args, **kwargs)

    monkeypatch.setattr(public_router, "_store_submission", store)
    response = submit_application(
        client,
        token,
        {fields[0]["id"]: "Jane", fields[1]["id"]: "jane@example.com"},
        files={fields[2]["id"]: ("cv.pdf", b"%PDF-1.4 test", "application/pdf")},
    )

    assert response.status_code == 201, response.text
    assert seen == {"before_store": 0}


def test_link_switched_off_during_the_upload_saves_nothing(client, user, monkeypatch, db_session):
    job = create_job_with_form(client, user["headers"])
    token = job["application_form"]["public_token"]
    fields = job["application_form"]["fields"]
    real_open = public_router._open_form_file_fields

    def open_then_unpublish(db, link_token):
        file_ids = real_open(db, link_token)
        db_session.query(ApplicationForm).filter_by(public_token=link_token).delete()
        db_session.commit()
        return file_ids

    monkeypatch.setattr(public_router, "_open_form_file_fields", open_then_unpublish)
    response = submit_application(
        client,
        token,
        {fields[0]["id"]: "Jane", fields[1]["id"]: "jane@example.com"},
        files={fields[2]["id"]: ("cv.pdf", b"%PDF-1.4 test", "application/pdf")},
    )

    assert response.status_code == 404
    assert client.get("/api/applications", headers=user["headers"]).json() == []


def test_too_many_file_parts_are_refused_before_reading(client, user):
    job = create_job_with_form(client, user["headers"])
    token = job["application_form"]["public_token"]
    fields = job["application_form"]["fields"]
    files = [("values", (None, "{}"))] + [
        (f"junk-{i}", (f"f{i}.pdf", b"%PDF", "application/pdf"))
        for i in range(public_router.MAX_FIELDS + 1)
    ]
    response = client.post(f"/api/public/applications/{token}/submit", files=files)

    assert response.status_code == 400
    assert fields  # the form itself is fine; only the body was refused
