"""Self-service account deletion (app.services.account_deletion)."""

from __future__ import annotations

import pytest
from sqlalchemy import update

from app.core.database import SessionLocal
from app.core.file_storage import get_file_storage
from app.models.application import Application
from app.models.audit_log import AuditLog
from app.models.candidate_account import CandidateAccount
from app.models.job import Job
from app.models.user import User
from tests.conftest import TEST_ADMIN_PASSWORD, TEST_USER_PASSWORD
from tests.test_candidate_portal import _apply, _candidate, job  # noqa: F401

HR_URL = "/api/auth/me/delete"
CANDIDATE_URL = "/api/candidate/profile/delete"
CANDIDATE_PASSWORD = "CandidatePass1"


def _get(model, row_id):
    with SessionLocal() as db:
        return db.get(model, row_id)


@pytest.mark.parametrize("password", [None, "wrong-password"])
def test_hr_deletion_needs_the_current_password(client, user, password):
    response = client.post(HR_URL, json={"current_password": password}, headers=user["headers"])

    assert response.status_code == 400, response.text
    assert _get(User, user["id"]) is not None


def test_hr_deletion_removes_the_account_its_data_and_the_session(client, user, other_user, sample_job, sample_application):
    image = "profile/" + "a" * 32 + ".png"
    get_file_storage().save(image, b"png")
    with SessionLocal() as db:
        db.execute(update(User).where(User.id == user["id"]).values(profile_image=f"/uploads/{image}"))
        db.commit()

    response = client.post(HR_URL, json={"current_password": TEST_USER_PASSWORD}, headers=user["headers"])

    assert response.status_code == 204, response.text
    assert _get(User, user["id"]) is None
    assert _get(Job, sample_job["id"]) is None
    assert _get(Application, sample_application["id"]) is None
    assert not get_file_storage().exists(image)
    assert client.get("/api/auth/me", headers=user["headers"]).status_code == 401
    assert _get(User, other_user["id"]) is not None
    with SessionLocal() as db:
        [entry] = db.query(AuditLog).filter(AuditLog.action == "DELETE_USER").all()
    assert user["email"] not in str(entry.details)


def test_an_administrator_cannot_delete_themselves(client, admin):
    response = client.post(HR_URL, json={"current_password": TEST_ADMIN_PASSWORD}, headers=admin["headers"])

    assert response.status_code == 403, response.text
    assert _get(User, admin["id"]) is not None


def test_google_only_account_must_set_a_password_first(client, user):
    with SessionLocal() as db:
        db.execute(update(User).where(User.id == user["id"]).values(hashed_password=None))
        db.commit()

    response = client.post(HR_URL, json={}, headers=user["headers"])

    assert response.status_code == 400
    assert "Forgot password" in response.json()["detail"]
    assert _get(User, user["id"]) is not None


def test_candidate_deletion_keeps_the_sent_application(client, job):  # noqa: F811
    candidate = _candidate(client, "leaver@example.com")
    candidate_id = candidate["body"]["candidate"]["id"]
    assert _apply(client, job, "leaver@example.com", candidate["headers"]).status_code == 201

    wrong = client.post(CANDIDATE_URL, json={"current_password": "nope"}, headers=candidate["headers"])
    assert wrong.status_code == 400
    response = client.post(
        CANDIDATE_URL, json={"current_password": CANDIDATE_PASSWORD}, headers=candidate["headers"]
    )

    assert response.status_code == 204, response.text
    assert _get(CandidateAccount, candidate_id) is None
    assert client.get("/api/candidate/profile", headers=candidate["headers"]).status_code == 401
    with SessionLocal() as db:
        [application] = db.query(Application).all()
        assert application.candidate_account_id is None
