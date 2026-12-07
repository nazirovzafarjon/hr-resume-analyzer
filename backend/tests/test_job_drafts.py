"""Tests for job drafts (``/api/job-drafts``) and finishing a draft as a job.

A draft is the unfinished create-job flow HR saved when leaving the page.
Drafts are personal (another user's draft is a 404), bounded in shape and
size, and never become a job except through ``POST /jobs``.
"""

import pytest

from tests.payloads import JOB_PAYLOAD

from app.crud import job_draft as draft_crud
from app.routers import job_drafts as drafts_router
from app.schemas.job_draft import MAX_DRAFTS_PER_USER, MAX_REQUIREMENT_FILE_TEXT

URL = "/api/job-drafts"

INPUT_DRAFT = {
    "step": "input",
    "form_language": "uz",
    "company_name": "Acme Corp",
    "position": "Backend Developer",
    "description": "Build REST APIs.",
    "required_experience": "2+ years",
    "required_skills": ["Python", "FastAPI"],
    "ai_instructions": "Ask about PostgreSQL.",
    "requirement_file_name": "vacancy.txt",
    "requirement_file_size": 120,
    "requirement_file_text": "We need a backend developer.",
}

REVIEW_DRAFT = {
    "step": "review",
    "form_language": "en",
    "company_name": "Acme",
    "position": "Dev",
    "review": {
        "company_name": "Acme Corp",
        "position": "Senior Backend Developer",
        "description": "Own the API.",
        "required_skills": "Python, FastAPI",
        "required_experience": "3+ years",
        "manual_entry": False,
    },
    "form_fields": [
        {
            "id": "fld_1a2b3c4d",
            "key": "full_name",
            "label": "Full name",
            "type": "text",
            "required": True,
            "description": "",
            "options": [],
            "order": 0,
        },
        # Unfinished questions are fine in a draft.
        {"id": "fld_5e6f7a8b", "label": "", "type": "select", "options": []},
    ],
}


@pytest.fixture(autouse=True)
def _reset_save_pace():
    drafts_router.reset_rate_limits()
    yield
    drafts_router.reset_rate_limits()


def _create(client, headers, payload=INPUT_DRAFT):
    response = client.post(URL, json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


class TestDraftLifecycle:
    def test_create_returns_the_saved_state(self, client, user):
        draft = _create(client, user["headers"])
        assert draft["company_name"] == "Acme Corp"
        assert draft["position"] == "Backend Developer"
        assert draft["step"] == "input"
        assert draft["data"]["required_skills"] == ["Python", "FastAPI"]
        assert draft["data"]["requirement_file_text"] == "We need a backend developer."
        assert draft["data"]["review"] is None

    def test_review_draft_lists_the_reviewed_title(self, client, user):
        draft = _create(client, user["headers"], REVIEW_DRAFT)
        assert draft["step"] == "review"
        # The list shows what HR reviewed, not the first-step text.
        assert draft["company_name"] == "Acme Corp"
        assert draft["position"] == "Senior Backend Developer"
        fields = draft["data"]["form_fields"]
        assert [f["id"] for f in fields] == ["fld_1a2b3c4d", "fld_5e6f7a8b"]
        assert fields[1]["label"] == ""

    def test_list_get_update_delete(self, client, user):
        first = _create(client, user["headers"])
        second = _create(client, user["headers"], REVIEW_DRAFT)

        listing = client.get(URL, headers=user["headers"]).json()
        assert [d["id"] for d in listing] == [second["id"], first["id"]]
        assert "data" not in listing[0]

        updated = client.put(
            f"{URL}/{first['id']}",
            json=dict(INPUT_DRAFT, position="Platform Engineer"),
            headers=user["headers"],
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["position"] == "Platform Engineer"
        # The draft worked on last comes first.
        listing = client.get(URL, headers=user["headers"]).json()
        assert listing[0]["id"] == first["id"]

        fetched = client.get(f"{URL}/{first['id']}", headers=user["headers"])
        assert fetched.status_code == 200
        assert fetched.json()["data"]["position"] == "Platform Engineer"

        deleted = client.delete(f"{URL}/{first['id']}", headers=user["headers"])
        assert deleted.status_code == 204
        assert client.get(f"{URL}/{first['id']}", headers=user["headers"]).status_code == 404
        assert [d["id"] for d in client.get(URL, headers=user["headers"]).json()] == [second["id"]]

    def test_drafts_are_not_jobs(self, client, user):
        _create(client, user["headers"])
        assert client.get("/api/jobs", headers=user["headers"]).json() == []


class TestDraftAccess:
    def test_requires_authentication(self, client, user):
        draft = _create(client, user["headers"])
        assert client.get(URL).status_code == 401
        assert client.post(URL, json=INPUT_DRAFT).status_code == 401
        assert client.get(f"{URL}/{draft['id']}").status_code == 401
        assert client.delete(f"{URL}/{draft['id']}").status_code == 401

    def test_other_users_draft_is_not_found(self, client, user, other_user):
        draft = _create(client, user["headers"])
        headers = other_user["headers"]
        assert client.get(URL, headers=headers).json() == []
        assert client.get(f"{URL}/{draft['id']}", headers=headers).status_code == 404
        put = client.put(f"{URL}/{draft['id']}", json=REVIEW_DRAFT, headers=headers)
        assert put.status_code == 404
        assert client.delete(f"{URL}/{draft['id']}", headers=headers).status_code == 404
        # The owner's draft is untouched.
        owned = client.get(f"{URL}/{draft['id']}", headers=user["headers"]).json()
        assert owned["data"]["position"] == "Backend Developer"

    def test_admin_session_sees_only_its_own_drafts(self, client, user, admin):
        draft = _create(client, user["headers"])
        assert client.get(URL, headers=admin["headers"]).json() == []
        assert client.get(f"{URL}/{draft['id']}", headers=admin["headers"]).status_code == 404


class TestDraftValidation:
    def test_unknown_keys_are_rejected(self, client, user):
        response = client.post(URL, json=dict(INPUT_DRAFT, owner_id=999), headers=user["headers"])
        assert response.status_code == 422
        bad_field = dict(REVIEW_DRAFT["form_fields"][0], html="<script>")
        response = client.post(
            URL, json=dict(REVIEW_DRAFT, form_fields=[bad_field]), headers=user["headers"]
        )
        assert response.status_code == 422

    def test_unknown_field_type_is_rejected(self, client, user):
        bad_field = dict(REVIEW_DRAFT["form_fields"][0], type="html_embed")
        response = client.post(
            URL, json=dict(REVIEW_DRAFT, form_fields=[bad_field]), headers=user["headers"]
        )
        assert response.status_code == 422

    def test_oversized_text_is_rejected(self, client, user):
        payload = dict(INPUT_DRAFT, requirement_file_text="x" * (MAX_REQUIREMENT_FILE_TEXT + 1))
        assert client.post(URL, json=payload, headers=user["headers"]).status_code == 422
        payload = dict(INPUT_DRAFT, required_skills=["x" * 101])
        assert client.post(URL, json=payload, headers=user["headers"]).status_code == 422

    def test_too_many_questions_are_rejected(self, client, user):
        field = REVIEW_DRAFT["form_fields"][0]
        fields = [dict(field, id=f"fld_{i:08x}", order=0) for i in range(51)]
        response = client.post(
            URL, json=dict(REVIEW_DRAFT, form_fields=fields), headers=user["headers"]
        )
        assert response.status_code == 422

    def test_empty_draft_is_rejected(self, client, user):
        response = client.post(URL, json={"step": "input", "form_language": "en"}, headers=user["headers"])
        assert response.status_code == 422

    def test_review_step_needs_the_review(self, client, user):
        payload = dict(INPUT_DRAFT, step="review")
        assert client.post(URL, json=payload, headers=user["headers"]).status_code == 422

    def test_unknown_language_is_rejected(self, client, user):
        payload = dict(INPUT_DRAFT, form_language="de")
        assert client.post(URL, json=payload, headers=user["headers"]).status_code == 422


class TestDraftLimit:
    def test_saving_past_the_limit_is_refused(self, client, user, db_session):
        for _ in range(MAX_DRAFTS_PER_USER):
            draft_crud.create_draft(db_session, user["id"], dict(INPUT_DRAFT))
        response = client.post(URL, json=INPUT_DRAFT, headers=user["headers"])
        assert response.status_code == 409
        assert "drafts" in response.json()["detail"]
        # Updating an existing draft is still allowed at the limit.
        draft_id = client.get(URL, headers=user["headers"]).json()[0]["id"]
        response = client.put(f"{URL}/{draft_id}", json=INPUT_DRAFT, headers=user["headers"])
        assert response.status_code == 200

    def test_limit_is_per_user(self, client, user, other_user, db_session):
        for _ in range(MAX_DRAFTS_PER_USER):
            draft_crud.create_draft(db_session, user["id"], dict(INPUT_DRAFT))
        assert client.post(URL, json=INPUT_DRAFT, headers=other_user["headers"]).status_code == 201


class TestStoredDraftOfAnOlderShape:
    def test_lists_and_deletes_but_does_not_open(self, client, user, db_session):
        stale = draft_crud.create_draft(
            db_session, user["id"], {"step": "review", "legacy": True, "position": 42}
        )
        listing = client.get(URL, headers=user["headers"])
        assert listing.status_code == 200
        assert listing.json()[0]["id"] == stale.id
        assert listing.json()[0]["position"] == ""
        response = client.get(f"{URL}/{stale.id}", headers=user["headers"])
        assert response.status_code == 409
        assert "no longer be opened" in response.json()["detail"]
        assert client.delete(f"{URL}/{stale.id}", headers=user["headers"]).status_code == 204


class TestDraftSavePace:
    def test_saving_too_fast_is_throttled_per_user(self, client, user, other_user):
        draft = _create(client, user["headers"])
        for _ in range(drafts_router.SAVES_PER_MINUTE - 1):
            response = client.put(f"{URL}/{draft['id']}", json=INPUT_DRAFT, headers=user["headers"])
            assert response.status_code == 200
        response = client.put(f"{URL}/{draft['id']}", json=INPUT_DRAFT, headers=user["headers"])
        assert response.status_code == 429
        assert int(response.headers["Retry-After"]) >= 1
        assert client.post(URL, json=INPUT_DRAFT, headers=user["headers"]).status_code == 429
        # Reading still works, and other users are not affected.
        assert client.get(URL, headers=user["headers"]).status_code == 200
        assert client.post(URL, json=INPUT_DRAFT, headers=other_user["headers"]).status_code == 201


class TestFinishDraftAsJob:
    def test_creating_the_job_deletes_its_draft(self, client, user):
        draft = _create(client, user["headers"], REVIEW_DRAFT)
        response = client.post(
            "/api/jobs", json=dict(JOB_PAYLOAD, draft_id=draft["id"]), headers=user["headers"]
        )
        assert response.status_code == 201, response.text
        assert "draft_id" not in response.json()
        assert client.get(URL, headers=user["headers"]).json() == []

    def test_failed_create_keeps_the_draft(self, client, user):
        draft = _create(client, user["headers"], REVIEW_DRAFT)
        payload = dict(
            JOB_PAYLOAD,
            draft_id=draft["id"],
            application_form={"fields": [{"label": "", "type": "text"}]},
        )
        assert client.post("/api/jobs", json=payload, headers=user["headers"]).status_code == 422
        assert [d["id"] for d in client.get(URL, headers=user["headers"]).json()] == [draft["id"]]

    def test_another_users_draft_id_is_ignored(self, client, user, other_user):
        draft = _create(client, user["headers"])
        response = client.post(
            "/api/jobs",
            json=dict(JOB_PAYLOAD, draft_id=draft["id"]),
            headers=other_user["headers"],
        )
        assert response.status_code == 201
        assert client.get(f"{URL}/{draft['id']}", headers=user["headers"]).status_code == 200

    def test_missing_draft_id_is_ignored(self, client, user):
        response = client.post(
            "/api/jobs", json=dict(JOB_PAYLOAD, draft_id=424242), headers=user["headers"]
        )
        assert response.status_code == 201

    def test_invalid_draft_id_is_rejected(self, client, user):
        response = client.post(
            "/api/jobs", json=dict(JOB_PAYLOAD, draft_id=0), headers=user["headers"]
        )
        assert response.status_code == 422


def test_deleting_the_user_deletes_their_drafts(client, user, db_session):
    from app.crud import user as user_crud
    from app.models.user import User

    _create(client, user["headers"])
    user_crud.delete_user(db_session, db_session.get(User, user["id"]))
    assert draft_crud.count_drafts(db_session, user["id"]) == 0
