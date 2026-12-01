"""HR panel notifications: badge counts, recent events and read state.

Rows are seeded directly so each test controls the exact timestamps the
read/unread rules depend on.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.core.security import create_access_token
from app.crud.user import create_user
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.application import Application, ApplicationStatus
from app.models.interview import Interview, InterviewStatus
from app.models.job import Job
from app.models.user import User
from app.schemas.user import UserCreate
from app.services import notifications as service

SUMMARY_URL = "/api/notifications/summary"
SEEN_URL = "/api/notifications/seen"
TASHKENT = ZoneInfo("Asia/Tashkent")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _job(db, owner_id: int, position: str = "Backend Developer") -> Job:
    job = Job(owner_id=owner_id, company_name="Acme", position=position)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _application(
    db,
    job: Job,
    *,
    name: str = "Ali Valiyev",
    created_at: datetime | None = None,
    status: ApplicationStatus = ApplicationStatus.NEW,
) -> Application:
    application = Application(
        job_id=job.id, name=name, email="ali.valiyev@example.com", application_status=status
    )
    if created_at is not None:
        application.created_at = created_at
        application.submitted_at = created_at
    db.add(application)
    db.commit()
    db.refresh(application)
    return application


def _interview(
    db,
    application: Application,
    hr_id: int,
    *,
    scheduled_at: datetime,
    status: InterviewStatus = InterviewStatus.UPCOMING,
    created_at: datetime | None = None,
) -> Interview:
    interview = Interview(
        candidate_id=application.id,
        hr_id=hr_id,
        interviewer="Dilnoza",
        scheduled_at=scheduled_at,
        status=status,
    )
    if created_at is not None:
        interview.created_at = created_at
    db.add(interview)
    db.commit()
    db.refresh(interview)
    return interview


def _analysis(
    db,
    application: Application,
    owner_id: int,
    *,
    created_at: datetime | None = None,
    status: str = "completed",
    kind: str = "application",
    score: float | None = 82.6,
) -> AIAnalysisRun:
    run = AIAnalysisRun(
        kind=kind,
        status=status,
        owner_id=owner_id,
        job_id=application.job_id,
        application_id=application.id,
        score=score,
    )
    if created_at is not None:
        run.created_at = created_at
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _summary(client, headers) -> dict:
    response = client.get(SUMMARY_URL, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _seen(client, headers, seen_until: str):
    return client.post(SEEN_URL, json={"seen_until": seen_until}, headers=headers)


def _marker(db, user_id: int) -> datetime | None:
    db.expire_all()
    return db.get(User, user_id).notifications_seen_at


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ---------------------------------------------------------------------------
# Access
# ---------------------------------------------------------------------------


class TestAccess:
    def test_anonymous_requests_are_rejected(self, client):
        assert client.get(SUMMARY_URL).status_code == 401
        assert client.post(SEEN_URL, json={"seen_until": _now().isoformat()}).status_code == 401

    def test_unverified_account_is_refused(self, client, db_session):
        account = create_user(
            db_session,
            UserCreate(email="new@example.com", full_name="New HR", password="StrongPassword123"),
            is_email_verified=False,
        )
        headers = {"Authorization": f"Bearer {create_access_token(account.id, role='user')}"}
        assert client.get(SUMMARY_URL, headers=headers).status_code == 403
        assert _seen(client, headers, _now().isoformat()).status_code == 403
        assert _marker(db_session, account.id) is None

    def test_empty_state(self, client, user):
        body = _summary(client, user["headers"])
        assert body["new_applications_count"] == 0
        assert body["upcoming_interviews_count"] == 0
        assert body["unread_count"] == 0
        assert body["notifications"] == []
        assert _parse(body["as_of"]).tzinfo is not None


# ---------------------------------------------------------------------------
# Badge counts
# ---------------------------------------------------------------------------


class TestCounts:
    def test_new_applications_count_uses_the_new_status(self, client, user, db_session):
        job = _job(db_session, user["id"])
        _application(db_session, job, name="A")
        _application(db_session, job, name="B")
        for status in (
            ApplicationStatus.REVIEWING,
            ApplicationStatus.SHORTLISTED,
            ApplicationStatus.REJECTED,
        ):
            _application(db_session, job, status=status)

        body = _summary(client, user["headers"])
        assert body["new_applications_count"] == 2

        listed = client.get(
            "/api/applications", params={"application_status": "new"}, headers=user["headers"]
        )
        assert listed.status_code == 200
        # The badge equals what the Applications page lists under "New".
        assert len(listed.json()) == body["new_applications_count"]

    def test_upcoming_interviews_count_covers_the_next_24_hours_only(self, client, user, db_session):
        job = _job(db_session, user["id"])
        application = _application(db_session, job)
        now = _now()
        _interview(db_session, application, user["id"], scheduled_at=now + timedelta(hours=2))
        _interview(db_session, application, user["id"], scheduled_at=now + timedelta(hours=23))
        _interview(db_session, application, user["id"], scheduled_at=now + timedelta(hours=25))
        _interview(db_session, application, user["id"], scheduled_at=now - timedelta(hours=1))
        _interview(
            db_session,
            application,
            user["id"],
            scheduled_at=now + timedelta(hours=3),
            status=InterviewStatus.CANCELLED,
        )
        _interview(
            db_session,
            application,
            user["id"],
            scheduled_at=now + timedelta(hours=4),
            status=InterviewStatus.COMPLETED,
        )

        body = _summary(client, user["headers"])
        assert body["upcoming_interviews_count"] == 2
        listed = [n for n in body["notifications"] if n["type"] == "interview_upcoming"]
        assert len(listed) == 2

    def test_counts_reach_zero_correctly(self, client, user, db_session):
        job = _job(db_session, user["id"])
        _application(db_session, job, status=ApplicationStatus.HIRED)
        body = _summary(client, user["headers"])
        assert body["new_applications_count"] == 0
        assert body["upcoming_interviews_count"] == 0


# ---------------------------------------------------------------------------
# Recent events
# ---------------------------------------------------------------------------


class TestEvents:
    def test_each_event_type_carries_what_the_bell_needs(self, client, user, db_session):
        job = _job(db_session, user["id"], position="Data Analyst")
        now = _now()
        application = _application(
            db_session, job, name="Malika", created_at=now - timedelta(hours=3)
        )
        run = _analysis(db_session, application, user["id"], created_at=now - timedelta(hours=2))
        interview = _interview(
            db_session,
            application,
            user["id"],
            scheduled_at=now + timedelta(hours=5),
            created_at=now - timedelta(days=2),
        )

        response = client.get(SUMMARY_URL, headers=user["headers"])
        body = response.json()
        by_type = {item["type"]: item for item in body["notifications"]}

        new = by_type["new_application"]
        assert new["id"] == f"new_application:{application.id}"
        assert new["application_id"] == application.id
        assert new["candidate_name"] == "Malika"
        assert new["position"] == "Data Analyst"
        assert new["interview_id"] is None

        analysis = by_type["ai_analysis_completed"]
        assert analysis["id"] == f"ai_analysis_completed:{run.id}"
        assert analysis["application_id"] == application.id
        assert analysis["ai_score"] == 83

        upcoming = by_type["interview_upcoming"]
        scheduled = _parse(upcoming["scheduled_at"])
        assert upcoming["interview_id"] == interview.id
        assert upcoming["application_id"] == application.id
        assert upcoming["id"] == f"interview_upcoming:{interview.id}:{int(scheduled.timestamp())}"
        # Became an event when it entered the 24h window (scheduled long before).
        assert abs(_parse(upcoming["occurred_at"]) - (scheduled - timedelta(hours=24))) < timedelta(
            seconds=1
        )

        # Only what the bell shows: no contact details, files or links.
        assert "ali.valiyev@example.com" not in response.text
        assert "email" not in response.text
        assert "url" not in response.text
        assert set(new) == {
            "id",
            "type",
            "occurred_at",
            "is_read",
            "application_id",
            "interview_id",
            "candidate_name",
            "position",
            "scheduled_at",
            "ai_score",
        }

    def test_interview_scheduled_inside_the_window_happens_when_scheduled(
        self, client, user, db_session
    ):
        job = _job(db_session, user["id"])
        application = _application(db_session, job, created_at=_now() - timedelta(days=1))
        created = _now() - timedelta(minutes=10)
        _interview(
            db_session,
            application,
            user["id"],
            scheduled_at=_now() + timedelta(hours=3),
            created_at=created,
        )
        body = _summary(client, user["headers"])
        upcoming = next(n for n in body["notifications"] if n["type"] == "interview_upcoming")
        assert abs(_parse(upcoming["occurred_at"]) - created) < timedelta(seconds=1)

    def test_events_are_newest_first_and_limited(self, client, user, db_session):
        job = _job(db_session, user["id"])
        now = _now()
        for minutes in range(25):
            _application(
                db_session, job, name=f"C{minutes}", created_at=now - timedelta(minutes=minutes + 1)
            )
        body = _summary(client, user["headers"])
        items = body["notifications"]
        assert len(items) == service.RECENT_LIMIT
        times = [_parse(item["occurred_at"]) for item in items]
        assert times == sorted(times, reverse=True)
        assert items[0]["candidate_name"] == "C0"
        # Stable across refreshes (React keys, no duplicates from polling).
        assert [i["id"] for i in _summary(client, user["headers"])["notifications"]] == [
            i["id"] for i in items
        ]
        assert len({i["id"] for i in items}) == len(items)

    def test_only_successful_application_analyses_are_events(self, client, user, db_session):
        job = _job(db_session, user["id"])
        application = _application(db_session, job, created_at=_now() - timedelta(days=1))
        _analysis(db_session, application, user["id"], status="failed")
        _analysis(db_session, application, user["id"], kind="vacancy")
        kept = _analysis(db_session, application, user["id"], score=None)
        body = _summary(client, user["headers"])
        analyses = [n for n in body["notifications"] if n["type"] == "ai_analysis_completed"]
        assert [a["id"] for a in analyses] == [f"ai_analysis_completed:{kept.id}"]
        assert analyses[0]["ai_score"] is None

    def test_events_older_than_the_window_are_dropped(self, client, user, db_session):
        job = _job(db_session, user["id"])
        _application(db_session, job, created_at=_now() - service.LOOKBACK - timedelta(hours=1))
        body = _summary(client, user["headers"])
        assert body["notifications"] == []
        assert body["unread_count"] == 0
        # Still waiting for review, so still on the Applications badge.
        assert body["new_applications_count"] == 1


# ---------------------------------------------------------------------------
# Read state
# ---------------------------------------------------------------------------


class TestReadState:
    def _seed(self, db, owner_id: int) -> Job:
        job = _job(db, owner_id)
        now = _now()
        application = _application(db, job, created_at=now - timedelta(hours=3))
        _analysis(db, application, owner_id, created_at=now - timedelta(hours=2))
        _interview(
            db,
            application,
            owner_id,
            scheduled_at=now + timedelta(hours=6),
            created_at=now - timedelta(days=3),
        )
        return job

    def test_everything_is_unread_before_the_bell_is_opened(self, client, user, db_session):
        self._seed(db_session, user["id"])
        body = _summary(client, user["headers"])
        assert body["unread_count"] == 3
        assert all(item["is_read"] is False for item in body["notifications"])

    def test_opening_marks_what_was_shown_as_read(self, client, user, db_session):
        self._seed(db_session, user["id"])
        as_of = _summary(client, user["headers"])["as_of"]

        response = _seen(client, user["headers"], as_of)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["unread_count"] == 0
        assert all(item["is_read"] for item in body["notifications"])
        assert _marker(db_session, user["id"]) == _parse(as_of)
        # The badge counts are not read state.
        assert body["new_applications_count"] == 1
        assert body["upcoming_interviews_count"] == 1

    def test_events_after_the_marker_stay_unread(self, client, user, db_session):
        job = self._seed(db_session, user["id"])
        as_of = _summary(client, user["headers"])["as_of"]
        assert _seen(client, user["headers"], as_of).json()["unread_count"] == 0

        later = _application(db_session, job, name="Later")
        body = _summary(client, user["headers"])
        assert body["unread_count"] == 1
        unread = [item for item in body["notifications"] if not item["is_read"]]
        assert [item["application_id"] for item in unread] == [later.id]

    def test_an_event_still_settling_is_not_marked_read(self, client, user, db_session):
        # Stamped a moment ago: a summary taken now could have missed it while
        # its transaction committed, so even a far-future seen_until keeps it.
        job = _job(db_session, user["id"])
        _application(db_session, job, created_at=_now() - timedelta(seconds=1))
        far_future = (_now() + timedelta(days=1)).isoformat()

        body = _seen(client, user["headers"], far_future).json()
        assert body["unread_count"] == 1
        assert _marker(db_session, user["id"]) <= _now() - service.SEEN_SAFETY_MARGIN

    def test_repeated_and_late_requests_never_move_the_marker_back(self, client, user, db_session):
        self._seed(db_session, user["id"])
        as_of = _summary(client, user["headers"])["as_of"]
        first = _seen(client, user["headers"], as_of).json()
        again = _seen(client, user["headers"], as_of).json()
        assert first["unread_count"] == again["unread_count"] == 0
        stored = _marker(db_session, user["id"])

        stale = (_parse(as_of) - timedelta(days=7)).isoformat()
        assert _seen(client, user["headers"], stale).json()["unread_count"] == 0
        assert _marker(db_session, user["id"]) == stored

    def test_offsets_are_honoured(self, client, user, db_session):
        self._seed(db_session, user["id"])
        as_of = _parse(_summary(client, user["headers"])["as_of"])
        local = as_of.astimezone(TASHKENT).isoformat()
        assert "+05:00" in local
        assert _seen(client, user["headers"], local).json()["unread_count"] == 0
        assert _marker(db_session, user["id"]) == as_of

    def test_invalid_timestamps_are_rejected(self, client, user, db_session):
        naive = _now().replace(tzinfo=None).isoformat()
        for payload in ({"seen_until": naive}, {"seen_until": "yesterday"}, {}):
            response = client.post(SEEN_URL, json=payload, headers=user["headers"])
            assert response.status_code == 422, payload
        assert _marker(db_session, user["id"]) is None

    def test_read_state_is_per_user(self, client, user, other_user, db_session):
        self._seed(db_session, user["id"])
        self._seed(db_session, other_user["id"])
        as_of = _summary(client, user["headers"])["as_of"]

        # A user id in the body is ignored: the caller's own row is the only one.
        response = client.post(
            SEEN_URL,
            json={"seen_until": as_of, "user_id": other_user["id"]},
            headers=user["headers"],
        )
        assert response.status_code == 200
        assert _marker(db_session, other_user["id"]) is None
        assert _summary(client, other_user["headers"])["unread_count"] == 3
        assert _summary(client, user["headers"])["unread_count"] == 0


# ---------------------------------------------------------------------------
# Isolation between HR users
# ---------------------------------------------------------------------------


class TestIsolation:
    def test_hr_users_only_see_their_own_jobs(self, client, user, other_user, db_session):
        mine = _job(db_session, user["id"])
        theirs = _job(db_session, other_user["id"], position="Secret Role")
        now = _now()
        own_application = _application(db_session, mine, name="Mine")
        other_application = _application(db_session, theirs, name="Theirs")
        _analysis(db_session, other_application, other_user["id"])
        _interview(
            db_session, other_application, other_user["id"], scheduled_at=now + timedelta(hours=2)
        )

        response = client.get(SUMMARY_URL, headers=user["headers"])
        body = response.json()
        assert body["new_applications_count"] == 1
        assert body["upcoming_interviews_count"] == 0
        assert {item["application_id"] for item in body["notifications"]} == {own_application.id}
        assert "Theirs" not in response.text
        assert "Secret Role" not in response.text

    def test_interview_rows_are_checked_against_the_job_owner_too(
        self, client, user, other_user, db_session
    ):
        # Inconsistent data (hr_id says mine, the job is someone else's) must
        # not leak the other HR user's candidate.
        theirs = _job(db_session, other_user["id"])
        application = _application(db_session, theirs, created_at=_now() - timedelta(days=30))
        _interview(db_session, application, user["id"], scheduled_at=_now() + timedelta(hours=2))
        body = _summary(client, user["headers"])
        assert body["upcoming_interviews_count"] == 0
        assert body["notifications"] == []

    def test_analysis_access_follows_the_job_not_the_run(self, client, user, other_user, db_session):
        # The run row keeps the owner at analysis time; the job has moved since.
        job = _job(db_session, other_user["id"])
        application = _application(db_session, job, created_at=_now() - timedelta(days=30))
        _analysis(db_session, application, user["id"])
        assert _summary(client, user["headers"])["notifications"] == []
        listed = _summary(client, other_user["headers"])["notifications"]
        assert [item["type"] for item in listed] == ["ai_analysis_completed"]

    def test_admin_session_sees_the_organisation(self, client, user, other_user, admin, db_session):
        for owner in (user["id"], other_user["id"]):
            _application(db_session, _job(db_session, owner))
        assert _summary(client, admin["headers"])["new_applications_count"] == 2

        hr_workspace = {"Authorization": f"Bearer {create_access_token(admin['id'], role='user')}"}
        assert _summary(client, hr_workspace)["new_applications_count"] == 0


# ---------------------------------------------------------------------------
# Time boundaries (service level, fixed clock)
# ---------------------------------------------------------------------------


class TestTimeBoundaries:
    def test_the_24_hour_window_is_exclusive_of_now_and_inclusive_of_24h(self, user, db_session):
        now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        job = _job(db_session, user["id"])
        application = _application(db_session, job, created_at=now - timedelta(days=30))
        # Stored with a +05:00 offset: the comparison is on the instant.
        for scheduled in (
            now.astimezone(TASHKENT),  # starting right now: no longer upcoming
            (now + timedelta(seconds=1)).astimezone(TASHKENT),
            (now + timedelta(hours=24)).astimezone(TASHKENT),
            (now + timedelta(hours=24, seconds=1)).astimezone(TASHKENT),
        ):
            _interview(
                db_session,
                application,
                user["id"],
                scheduled_at=scheduled,
                created_at=now - timedelta(days=2),
            )

        summary = service.build_summary(db_session, owner_id=user["id"], seen_at=None, now=now)
        assert summary.upcoming_interviews_count == 2
        assert summary.as_of == now - service.SEEN_SAFETY_MARGIN
        for item in summary.notifications:
            assert item.occurred_at.utcoffset() == timedelta(0)
            assert item.scheduled_at.utcoffset() == timedelta(0)

    def test_unread_boundary_is_strictly_after_the_marker(self, user, db_session):
        now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        marker = now - timedelta(hours=1)
        job = _job(db_session, user["id"])
        _application(db_session, job, name="At marker", created_at=marker)
        _application(db_session, job, name="After", created_at=marker + timedelta(microseconds=1))

        summary = service.build_summary(db_session, owner_id=user["id"], seen_at=marker, now=now)
        assert summary.unread_count == 1
        read = {item.candidate_name: item.is_read for item in summary.notifications}
        assert read == {"At marker": True, "After": False}

    def test_mark_seen_caps_at_the_server_clock(self, user, db_session):
        now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        stored = service.mark_seen(db_session, user["id"], now + timedelta(days=365), now=now)
        assert stored == now - service.SEEN_SAFETY_MARGIN
