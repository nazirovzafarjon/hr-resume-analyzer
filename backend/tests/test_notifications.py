"""HR notification inbox: events, badge counts, read state, access and live pings.

Most events are produced end to end through the real endpoints (the audit
projection), so a test fails if an action stops reaching its owner's inbox.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.security import create_access_token
from app.crud import application as application_crud
from app.crud.user import create_user
from app.models.application import AnalysisStatus, Application, ApplicationStatus
from app.models.interview import Interview, InterviewStatus
from app.models.job import Job
from app.models.notification import Notification
from app.schemas.application import ApplicationCreate
from app.schemas.notifications import NotificationType
from app.schemas.user import UserCreate
from app.services import notifications as service
from app.services import support_realtime
from tests.payloads import APPLICATION_PAYLOAD, JOB_PAYLOAD

SUMMARY_URL = "/api/notifications/summary"
LIST_URL = "/api/notifications"
READ_ALL_URL = "/api/notifications/read-all"
CLEAR_URL = "/api/notifications/read"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_url(notification_id: int) -> str:
    return f"/api/notifications/{notification_id}/read"


def _summary(client, headers) -> dict:
    response = client.get(SUMMARY_URL, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _types(client, headers) -> list[str]:
    return [item["type"] for item in _summary(client, headers)["notifications"]]


def _latest(client, headers) -> dict:
    items = _summary(client, headers)["notifications"]
    assert items, "expected at least one notification"
    return items[0]


def _create_job(client, headers, **overrides) -> dict:
    response = client.post("/api/jobs", json={**JOB_PAYLOAD, **overrides}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _create_application(client, headers, job_id: int, **overrides) -> dict:
    response = client.post(
        f"/api/applications?job_id={job_id}",
        json={**APPLICATION_PAYLOAD, **overrides},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_interview(client, headers, application_id: int, *, hours: float = 48) -> dict:
    response = client.post(
        "/api/interviews",
        json={
            "candidate_id": application_id,
            "interviewer": "Dilnoza",
            "scheduled_at": (_now() + timedelta(hours=hours)).isoformat(),
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _job_row(db, owner_id: int, position: str = "Backend Developer") -> Job:
    job = Job(owner_id=owner_id, company_name="Acme", position=position)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _application_row(db, job: Job, *, name="Ali Valiyev", status=ApplicationStatus.NEW) -> Application:
    application = Application(
        job_id=job.id, name=name, email="ali.valiyev@example.com", application_status=status
    )
    db.add(application)
    db.commit()
    db.refresh(application)
    return application


def _interview_row(db, application: Application, hr_id: int, *, scheduled_at, status=InterviewStatus.UPCOMING):
    interview = Interview(
        candidate_id=application.id,
        hr_id=hr_id,
        interviewer="Dilnoza",
        scheduled_at=scheduled_at,
        status=status,
    )
    db.add(interview)
    db.commit()
    db.refresh(interview)
    return interview


def _seed(db, user_id: int, count: int, **values) -> list[Notification]:
    rows = [
        Notification(user_id=user_id, type=values.get("type", "job_created"), data={"position": f"Job {i}"})
        for i in range(count)
    ]
    db.add_all(rows)
    db.commit()
    return rows


def _rows(db, user_id: int) -> list[Notification]:
    db.expire_all()
    return list(
        db.execute(
            select(Notification).where(Notification.user_id == user_id).order_by(Notification.id)
        ).scalars()
    )


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


class TestAccess:
    def test_anonymous_requests_are_rejected(self, client):
        assert client.get(SUMMARY_URL).status_code == 401
        assert client.get(LIST_URL).status_code == 401
        assert client.post(_read_url(1)).status_code == 401
        assert client.post(READ_ALL_URL, json={"up_to_id": 1}).status_code == 401

    def test_unverified_account_is_refused(self, client, db_session):
        account = create_user(
            db_session,
            UserCreate(email="new@example.com", full_name="New HR", password="StrongPassword123"),
            is_email_verified=False,
        )
        headers = {"Authorization": f"Bearer {create_access_token(account.id, role='user')}"}
        assert client.get(SUMMARY_URL, headers=headers).status_code == 403
        assert client.get(LIST_URL, headers=headers).status_code == 403
        assert client.post(READ_ALL_URL, json={"up_to_id": 1}, headers=headers).status_code == 403

    def test_empty_state(self, client, user):
        body = _summary(client, user["headers"])
        assert body == {
            "new_applications_count": 0,
            "upcoming_interviews_count": 0,
            "unread_count": 0,
            "notifications": [],
            "has_more": False,
        }

    def test_inboxes_are_private(self, client, user, other_user, db_session):
        mine = _seed(db_session, user["id"], 2)
        _seed(db_session, other_user["id"], 3)

        assert _summary(client, user["headers"])["unread_count"] == 2
        listed = client.get(LIST_URL, headers=user["headers"]).json()["notifications"]
        assert sorted(item["id"] for item in listed) == sorted(row.id for row in mine)

        # Another user's notification looks exactly like a missing one.
        theirs = _rows(db_session, other_user["id"])[0]
        assert client.post(_read_url(theirs.id), headers=user["headers"]).status_code == 404
        assert client.post(_read_url(999_999), headers=user["headers"]).status_code == 404
        assert _rows(db_session, other_user["id"])[0].read_at is None

        # Read-all only ever touches the caller's rows.
        response = client.post(READ_ALL_URL, json={"up_to_id": 2**31 - 1}, headers=user["headers"])
        assert response.status_code == 200
        assert all(row.read_at is None for row in _rows(db_session, other_user["id"]))


# ---------------------------------------------------------------------------
# Badge counts (sidebar)
# ---------------------------------------------------------------------------


class TestBadges:
    def test_new_applications_count_uses_the_new_status(self, client, user, db_session):
        job = _job_row(db_session, user["id"])
        _application_row(db_session, job, name="A")
        _application_row(db_session, job, name="B")
        for status in (ApplicationStatus.REVIEWING, ApplicationStatus.REJECTED):
            _application_row(db_session, job, status=status)

        body = _summary(client, user["headers"])
        assert body["new_applications_count"] == 2
        listed = client.get(
            "/api/applications", params={"application_status": "new"}, headers=user["headers"]
        )
        assert len(listed.json()) == body["new_applications_count"]

    def test_upcoming_interviews_count_covers_the_next_24_hours_only(self, client, user, db_session):
        application = _application_row(db_session, _job_row(db_session, user["id"]))
        now = _now()
        for hours in (2, 23, 25, -1):
            _interview_row(db_session, application, user["id"], scheduled_at=now + timedelta(hours=hours))
        _interview_row(
            db_session,
            application,
            user["id"],
            scheduled_at=now + timedelta(hours=3),
            status=InterviewStatus.CANCELLED,
        )
        assert _summary(client, user["headers"])["upcoming_interviews_count"] == 2

    def test_admin_session_counts_the_organisation(self, client, user, other_user, admin, db_session):
        _application_row(db_session, _job_row(db_session, user["id"]))
        _application_row(db_session, _job_row(db_session, other_user["id"]))
        assert _summary(client, user["headers"])["new_applications_count"] == 1
        assert _summary(client, admin["headers"])["new_applications_count"] == 2


# ---------------------------------------------------------------------------
# Events produced by actions
# ---------------------------------------------------------------------------


class TestJobEvents:
    def test_create_update_delete(self, client, user):
        job = _create_job(client, user["headers"], position="Data Analyst")
        created = _latest(client, user["headers"])
        assert created["type"] == "job_created"
        assert created["job_id"] == job["id"]
        assert created["is_own"] is True
        assert created["is_read"] is False
        assert created["actor_name"] is None
        assert created["data"]["position"] == "Data Analyst"
        assert created["data"]["company"] == JOB_PAYLOAD["company_name"]

        response = client.put(
            f"/api/jobs/{job['id']}", json={"position": "Senior Data Analyst"}, headers=user["headers"]
        )
        assert response.status_code == 200
        updated = _latest(client, user["headers"])
        assert updated["type"] == "job_updated"
        assert updated["data"]["position"] == "Senior Data Analyst"

        assert client.delete(f"/api/jobs/{job['id']}", headers=user["headers"]).status_code == 204
        deleted = _latest(client, user["headers"])
        assert deleted["type"] == "job_deleted"
        # The record is gone: no link, but the snapshot still reads.
        assert deleted["job_id"] is None
        assert deleted["data"]["position"] == "Senior Data Analyst"
        # Earlier events lose their link to the deleted job too.
        assert all(item["job_id"] is None for item in _summary(client, user["headers"])["notifications"])

        assert _summary(client, user["headers"])["unread_count"] == 3

    def test_an_administrator_acting_on_a_job_notifies_its_owner(self, client, user, admin):
        job = _create_job(client, user["headers"])
        response = client.put(
            f"/api/jobs/{job['id']}", json={"description": "Moderated"}, headers=admin["headers"]
        )
        assert response.status_code == 200, response.text

        event = _latest(client, user["headers"])
        assert event["type"] == "job_updated"
        assert event["is_own"] is False
        assert event["actor_name"] == "Administrator"
        # The administrator's own inbox gets nothing for someone else's job.
        assert _summary(client, admin["headers"])["notifications"] == []

    def test_admin_moderation_delete_notifies_the_owner(self, client, user, admin):
        job = _create_job(client, user["headers"], position="QA Engineer")
        response = client.delete(f"/api/admin/jobs/{job['id']}", headers=admin["headers"])
        assert response.status_code == 204, response.text
        event = _latest(client, user["headers"])
        assert event["type"] == "job_deleted"
        assert event["is_own"] is False
        assert event["actor_name"] == "Administrator"
        assert event["data"]["position"] == "QA Engineer"


class TestApplicationEvents:
    def test_manual_create_status_change_convert_delete(self, client, user):
        job = _create_job(client, user["headers"], position="Designer")
        application = _create_application(client, user["headers"], job["id"], name="Malika")
        created = _latest(client, user["headers"])
        assert created["type"] == "application_created"
        assert created["application_id"] == application["id"]
        assert created["data"]["candidate_name"] == "Malika"
        assert created["data"]["position"] == "Designer"

        response = client.patch(
            f"/api/applications/{application['id']}",
            json={"application_status": "shortlisted"},
            headers=user["headers"],
        )
        assert response.status_code == 200
        changed = _latest(client, user["headers"])
        assert changed["type"] == "application_status_changed"
        assert changed["data"]["field"] == "application_status"
        assert changed["data"]["status"] == "shortlisted"

        response = client.patch(
            f"/api/applications/{application['id']}",
            json={"hiring_status": "hire"},
            headers=user["headers"],
        )
        assert response.status_code == 200
        hiring = _latest(client, user["headers"])
        assert hiring["type"] == "application_status_changed"
        assert hiring["data"]["field"] == "hiring_status"
        assert hiring["data"]["status"] == "hire"

        response = client.patch(
            f"/api/applications/{application['id']}", json={"name": "Malika K."}, headers=user["headers"]
        )
        assert response.status_code == 200
        assert _latest(client, user["headers"])["type"] == "application_updated"

        response = client.post(
            f"/api/applications/{application['id']}/convert-to-candidate", headers=user["headers"]
        )
        assert response.status_code == 200, response.text
        assert _latest(client, user["headers"])["type"] == "candidate_converted"

        response = client.delete(f"/api/applications/{application['id']}", headers=user["headers"])
        assert response.status_code == 204
        deleted = _latest(client, user["headers"])
        assert deleted["type"] == "application_deleted"
        assert deleted["application_id"] is None
        assert deleted["job_id"] == job["id"]
        assert deleted["data"]["candidate_name"] == "Malika K."

    def test_an_application_from_outside_is_unread_and_not_own(self, client, user, db_session):
        job = _job_row(db_session, user["id"], position="Backend Developer")
        application = application_crud.create_application(
            db_session,
            job.id,
            ApplicationCreate(name="Aziz", email="aziz@example.com", resume_path="cv.pdf"),
            notify_owner=True,
        )
        event = _latest(client, user["headers"])
        assert event["type"] == "application_received"
        assert event["application_id"] == application.id
        assert event["is_own"] is False
        assert event["actor_name"] is None
        assert event["data"]["candidate_name"] == "Aziz"
        assert event["data"]["position"] == "Backend Developer"
        # Contact details never reach the inbox.
        assert "email" not in event["data"]

    def test_applications_entered_by_hand_are_not_reported_as_received(self, client, user, db_session):
        job = _job_row(db_session, user["id"])
        application_crud.create_application(
            db_session, job.id, ApplicationCreate(name="Hand", email="h@example.com", resume_path="x")
        )
        assert "application_received" not in _types(client, user["headers"])


class TestInterviewEvents:
    def test_schedule_reschedule_complete_cancel_delete(self, client, user):
        job = _create_job(client, user["headers"])
        application = _create_application(client, user["headers"], job["id"], name="Bobur")
        interview = _create_interview(client, user["headers"], application["id"])
        scheduled = _latest(client, user["headers"])
        assert scheduled["type"] == "interview_scheduled"
        assert scheduled["interview_id"] == interview["id"]
        assert scheduled["application_id"] == application["id"]
        assert scheduled["data"]["candidate_name"] == "Bobur"
        assert scheduled["data"]["scheduled_at"]

        url = f"/api/interviews/{interview['id']}"
        later = (_now() + timedelta(days=3)).isoformat()
        assert client.patch(url, json={"scheduled_at": later}, headers=user["headers"]).status_code == 200
        assert _latest(client, user["headers"])["type"] == "interview_rescheduled"

        assert client.patch(url, json={"notes": "Bring a laptop"}, headers=user["headers"]).status_code == 200
        assert _latest(client, user["headers"])["type"] == "interview_updated"

        assert client.patch(url, json={"status": "completed"}, headers=user["headers"]).status_code == 200
        assert _latest(client, user["headers"])["type"] == "interview_completed"

        assert client.patch(url, json={"status": "cancelled"}, headers=user["headers"]).status_code == 200
        assert _latest(client, user["headers"])["type"] == "interview_cancelled"

        assert client.delete(url, headers=user["headers"]).status_code == 204
        deleted = _latest(client, user["headers"])
        assert deleted["type"] == "interview_deleted"
        assert deleted["interview_id"] is None
        assert deleted["data"]["candidate_name"] == "Bobur"


class TestSystemEvents:
    def test_analysis_result_completed_and_failed(self, client, user, db_session):
        application = _application_row(db_session, _job_row(db_session, user["id"], position="PM"))
        application.analysis_status = AnalysisStatus.COMPLETED
        application.ai_score = 82.6
        service.stage_analysis_result(db_session, application)
        db_session.commit()
        completed = _latest(client, user["headers"])
        assert completed["type"] == "ai_analysis_completed"
        assert completed["data"]["score"] == 83
        assert completed["is_own"] is False

        application.analysis_status = AnalysisStatus.FAILED
        service.stage_analysis_result(db_session, application)
        db_session.commit()
        failed = _latest(client, user["headers"])
        assert failed["type"] == "ai_analysis_failed"
        assert "score" not in failed["data"] or failed["data"]["score"] is None

    def test_analysis_still_running_writes_nothing(self, client, user, db_session):
        application = _application_row(db_session, _job_row(db_session, user["id"]))
        application.analysis_status = AnalysisStatus.ANALYZING
        service.stage_analysis_result(db_session, application)
        db_session.commit()
        assert _summary(client, user["headers"])["notifications"] == []

    def test_batch_completed(self, client, user, db_session):
        class Batch:
            owner_id = user["id"]
            total = 10
            successful_count = 8
            failed_count = 2

        service.stage_batch_completed(db_session, Batch())
        db_session.commit()
        event = _latest(client, user["headers"])
        assert event["type"] == "ai_batch_completed"
        assert event["data"]["total"] == 10
        assert event["data"]["succeeded"] == 8
        assert event["data"]["failed"] == 2

    def test_password_change_notifies_the_account(self, client, user):
        response = client.patch(
            "/api/auth/me/password",
            json={"current_password": "StrongPassword123", "new_password": "EvenStronger456!"},
            headers=user["headers"],
        )
        assert response.status_code == 200, response.text
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        assert _latest(client, headers)["type"] == "password_changed"


class TestUpcomingInterviews:
    def test_scan_writes_each_interview_once(self, client, user, db_session):
        application = _application_row(db_session, _job_row(db_session, user["id"]), name="Nodira")
        now = _now()
        soon = _interview_row(db_session, application, user["id"], scheduled_at=now + timedelta(hours=3))
        _interview_row(db_session, application, user["id"], scheduled_at=now + timedelta(hours=30))
        _interview_row(
            db_session,
            application,
            user["id"],
            scheduled_at=now + timedelta(hours=4),
            status=InterviewStatus.CANCELLED,
        )

        assert service.scan_upcoming_interviews(db_session, now=now) == 1
        # A second scan (the next beat tick) writes nothing new.
        assert service.scan_upcoming_interviews(db_session, now=now + timedelta(minutes=5)) == 0

        event = _latest(client, user["headers"])
        assert event["type"] == "interview_upcoming"
        assert event["interview_id"] == soon.id
        assert event["data"]["candidate_name"] == "Nodira"

        # Moved to another time inside the window: a new reminder.
        soon.scheduled_at = now + timedelta(hours=6)
        db_session.commit()
        assert service.scan_upcoming_interviews(db_session, now=now) == 1
        assert _types(client, user["headers"]).count("interview_upcoming") == 2


class TestRetention:
    def test_purge_removes_only_old_rows(self, db_session, user):
        old, recent = _seed(db_session, user["id"], 2)
        old.created_at = _now() - service.RETENTION - timedelta(days=1)
        db_session.commit()
        assert service.purge_old(db_session) == 1
        assert [row.id for row in _rows(db_session, user["id"])] == [recent.id]


# ---------------------------------------------------------------------------
# Read state and pagination
# ---------------------------------------------------------------------------


class TestReadState:
    def test_mark_one_read_is_idempotent(self, client, user, db_session):
        first, second = _seed(db_session, user["id"], 2)
        response = client.post(_read_url(first.id), headers=user["headers"])
        assert response.status_code == 200
        body = response.json()
        assert body["unread_count"] == 1
        by_id = {item["id"]: item for item in body["notifications"]}
        assert by_id[first.id]["is_read"] is True
        assert by_id[second.id]["is_read"] is False

        read_at = _rows(db_session, user["id"])[0].read_at
        assert client.post(_read_url(first.id), headers=user["headers"]).status_code == 200
        # A repeated request keeps the first read time.
        assert _rows(db_session, user["id"])[0].read_at == read_at

    def test_read_all_keeps_newer_events_unread(self, client, user, db_session):
        rows = _seed(db_session, user["id"], 3)
        response = client.post(READ_ALL_URL, json={"up_to_id": rows[1].id}, headers=user["headers"])
        assert response.status_code == 200
        assert response.json()["unread_count"] == 1
        assert [row.read_at is not None for row in _rows(db_session, user["id"])] == [True, True, False]

    def test_clear_deletes_only_the_callers_read_events(self, client, user, other_user, db_session):
        rows = _seed(db_session, user["id"], 3)
        _seed(db_session, other_user["id"], 2)
        client.post(READ_ALL_URL, json={"up_to_id": rows[1].id}, headers=user["headers"])
        client.post(READ_ALL_URL, json={"up_to_id": 2**31 - 1}, headers=other_user["headers"])

        response = client.delete(CLEAR_URL, headers=user["headers"])
        assert response.status_code == 200
        body = response.json()
        assert body["unread_count"] == 1
        assert [item["id"] for item in body["notifications"]] == [rows[2].id]
        assert [row.id for row in _rows(db_session, user["id"])] == [rows[2].id]
        assert len(_rows(db_session, other_user["id"])) == 2
        # Repeating is harmless.
        assert client.delete(CLEAR_URL, headers=user["headers"]).status_code == 200

    @pytest.mark.parametrize("bad_id", ["0", "-3", "abc", str(2**31), str(2**63)])
    def test_bad_ids_are_rejected_cleanly(self, client, user, bad_id):
        assert client.post(f"/api/notifications/{bad_id}/read", headers=user["headers"]).status_code == 422

    @pytest.mark.parametrize("body", [{}, {"up_to_id": 0}, {"up_to_id": "x"}, {"up_to_id": 2**31}])
    def test_bad_read_all_bodies_are_rejected(self, client, user, body):
        assert client.post(READ_ALL_URL, json=body, headers=user["headers"]).status_code == 422


class TestPagination:
    def test_summary_lists_the_newest_and_pages_go_back(self, client, user, db_session):
        rows = _seed(db_session, user["id"], service.RECENT_LIMIT + 5)
        body = _summary(client, user["headers"])
        assert len(body["notifications"]) == service.RECENT_LIMIT
        assert body["has_more"] is True
        assert body["unread_count"] == service.RECENT_LIMIT + 5
        assert body["notifications"][0]["id"] == rows[-1].id

        oldest_shown = body["notifications"][-1]["id"]
        page = client.get(LIST_URL, params={"before_id": oldest_shown}, headers=user["headers"]).json()
        assert [item["id"] for item in page["notifications"]] == [row.id for row in reversed(rows[:5])]
        assert page["has_more"] is False

    @pytest.mark.parametrize(
        "params", [{"limit": 0}, {"limit": 51}, {"before_id": 0}, {"before_id": 2**31}, {"limit": "x"}]
    )
    def test_bad_page_parameters_are_rejected(self, client, user, params):
        assert client.get(LIST_URL, params=params, headers=user["headers"]).status_code == 422


# ---------------------------------------------------------------------------
# Safety
# ---------------------------------------------------------------------------


class TestSafety:
    def test_snapshot_keeps_only_allowed_short_values(self, db_session, user):
        service.emit(
            db_session,
            user_id=user["id"],
            type=NotificationType.JOB_CREATED,
            data={
                "position": "x" * 500,
                "email": "leak@example.com",
                "resume_text": "secret",
                "score": "not a number",
                "total": True,
                "status": ApplicationStatus.HIRED,
            },
        )
        (row,) = _rows(db_session, user["id"])
        assert row.data == {"position": "x" * 200, "status": "hired"}

    def test_unknown_types_are_ignored(self, client, user, db_session):
        _seed(db_session, user["id"], 1, type="from_a_newer_release")
        body = _summary(client, user["headers"])
        assert body["notifications"] == []
        assert body["unread_count"] == 0

    def test_a_failing_notification_never_breaks_the_action(self, client, user, db_session, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("inbox down")

        monkeypatch.setattr(service, "stage", boom)
        job = _create_job(client, user["headers"], position="Still Saved")
        assert db_session.get(Job, job["id"]) is not None
        assert db_session.scalar(select(func.count(Notification.id))) == 0


# ---------------------------------------------------------------------------
# Live pings
# ---------------------------------------------------------------------------


class TestLivePings:
    def test_recipient_is_pinged_after_commit(self, client, user, monkeypatch):
        pinged: list[set[int]] = []
        monkeypatch.setattr(support_realtime, "publish_notification", lambda ids: pinged.append(set(ids)))
        _create_job(client, user["headers"])
        assert {user["id"]} in pinged

    def test_nothing_is_pinged_for_a_rolled_back_transaction(self, db_session, user, monkeypatch):
        pinged: list[set[int]] = []
        monkeypatch.setattr(support_realtime, "publish_notification", lambda ids: pinged.append(set(ids)))
        service.stage(db_session, user_id=user["id"], type=NotificationType.JOB_CREATED)
        db_session.rollback()
        db_session.commit()
        assert pinged == []
        assert _rows(db_session, user["id"]) == []

    def test_frames_are_named_by_channel(self):
        assert support_realtime.notification_channel(7) == "notifications:user:7"
        assert support_realtime._event_name("notifications:user:7") == "notification"
        assert support_realtime._event_name("support:hr:7") == "support"
        assert support_realtime._event_name(None) == "support"

    def test_publish_never_raises_without_redis(self, monkeypatch):
        def broken():
            raise ConnectionError("redis down")

        monkeypatch.setattr(support_realtime, "get_redis_client", broken)
        support_realtime.publish_notification([1, 2])
