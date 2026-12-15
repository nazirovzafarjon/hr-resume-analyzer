"""Emails about news on an application (``services.candidate_updates``).

Who gets them (guests, portal candidates, notified HR uploads), what is news
and what is not, the undo delay, interviews, limits, provider failures, the
signed track page with interviews, and the per-vacancy switch.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.application import Application
from app.models.candidate_notification import CandidateEmailOptOut, CandidateNotification
from app.models.interview import Interview
from app.routers import candidate_email as candidate_email_router
from app.services import candidate_emails, candidate_notifications, candidate_updates, cv_upload
from app.services import email as email_service
from app.services.email import EmailDeliveryResult
from tests.payloads import JOB_PAYLOAD
from tests.test_candidate_portal import FIELDS, _apply, _bearer, _register

GUEST = "guest@example.com"
TRACK = "/api/public/candidate-email/track"
OPT_OUT = "/api/public/candidate-email/opt-out"
CLAIM = "/api/candidate/applications/claim"
MEETING = "https://meet.example.com/secret-room"


@pytest.fixture(autouse=True)
def platform(monkeypatch):
    monkeypatch.setattr(settings, "CANDIDATE_UPDATE_EMAIL_DELAY_MINUTES", 15)
    monkeypatch.setattr(settings, "CANDIDATE_UPDATE_EMAILS_PER_HR_PER_DAY", 300)
    monkeypatch.setattr(cv_upload, "check_email_domain", lambda email: cv_upload.EMAIL_OK)
    candidate_email_router.reset_rate_limits()
    yield
    candidate_email_router.reset_rate_limits()


@pytest.fixture
def outbox(monkeypatch):
    sent: list[dict] = []

    def fake_post(payload, *, context):
        sent.append(payload)
        return EmailDeliveryResult(success=True, message_id=f"msg_{len(sent)}", status_code=200)

    monkeypatch.setattr(email_service, "_api_key", lambda: "re_test_key")
    monkeypatch.setattr(email_service, "_post_email", fake_post)
    return sent


@pytest.fixture
def clock(monkeypatch):
    """Moves the time the update emails go by."""

    class Clock:
        offset = timedelta(0)

        def forward(self, **kwargs):
            self.offset += timedelta(**kwargs)

    moving = Clock()
    monkeypatch.setattr(
        candidate_notifications, "_utcnow", lambda: datetime.now(timezone.utc) + moving.offset
    )
    return moving


@pytest.fixture
def job(client, user):
    return _make_job(client, user)


def _make_job(client, user, **overrides):
    response = client.post(
        "/api/jobs",
        json={**JOB_PAYLOAD, "application_form": {"fields": FIELDS}, **overrides},
        headers=user["headers"],
    )
    assert response.status_code == 201, response.text
    return response.json()


def _guest(client, db_session, job, email=GUEST, headers=None) -> int:
    response = _apply(client, job, email, headers=headers)
    assert response.status_code == 201, response.text
    db_session.expire_all()
    return db_session.query(Application).order_by(Application.id.desc()).first().id


def _set_status(client, user, application_id, status):
    response = client.patch(
        f"/api/applications/{application_id}", json={"application_status": status}, headers=user["headers"]
    )
    assert response.status_code == 200, response.text
    return response.json()


def _interview(client, user, application_id, *, hours=48, **overrides):
    body = {
        "candidate_id": application_id,
        "interviewer": "Dilnoza HR",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(),
        "duration_minutes": 45,
        "meeting_link": MEETING,
        "notes": "INTERNAL notes",
        **overrides,
    }
    response = client.post("/api/interviews", json=body, headers=user["headers"])
    assert response.status_code == 201, response.text
    return response.json()


def _run(db_session, clock, minutes=16) -> int:
    clock.forward(minutes=minutes)
    db_session.expire_all()
    return candidate_updates.send_due(db_session)


def _rows(db_session, application_id):
    db_session.expire_all()
    return (
        db_session.query(CandidateNotification)
        .filter_by(application_id=application_id)
        .order_by(CandidateNotification.id)
        .all()
    )


def _token(payload, path="/candidate/track"):
    marker = f"{path}?token="
    start = payload["html"].index(marker) + len(marker)
    end = min(i for i in (payload["html"].find(c, start) for c in "&\"") if i != -1)
    return payload["html"][start:end]


class TestStatusEmails:
    def test_guest_hears_about_a_rejection_after_the_delay(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        assert outbox == [] and _rows(db_session, application_id) == []

        updated = _set_status(client, user, application_id, "rejected")
        assert updated["candidate_update"]["status"] == "scheduled"
        assert updated["candidate_update"]["send_after"] is not None
        assert _run(db_session, clock, minutes=10) == 0 and outbox == []

        assert _run(db_session, clock, minutes=6) == 1
        assert len(outbox) == 1
        message = outbox[0]
        assert message["to"] == [GUEST]
        assert message["subject"] == f"«{JOB_PAYLOAD['position']}» vakansiyasi bo'yicha arizangiz haqida"
        assert "boshqa nomzodlar bilan davom etishga" in message["html"]
        assert "ro&#x27;yxatdan o&#x27;tsangiz" in message["html"]
        assert message["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        detail = client.get(f"/api/applications/{application_id}", headers=user["headers"]).json()
        assert detail["candidate_update"]["status"] == "sent"
        # "Told about an HR upload" is something else.
        assert detail["candidate_notified_at"] is None and detail["candidate_notification"] is None
        assert _run(db_session, clock, minutes=600) == 0 and len(outbox) == 1

    def test_a_change_taken_back_sends_nothing(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "rejected")
        undone = _set_status(client, user, application_id, "reviewing")

        assert undone["candidate_update"] is None
        assert _run(db_session, clock) == 0 and outbox == []

    def test_only_the_last_status_is_told_and_each_change_restarts_the_delay(
        self, client, db_session, user, job, outbox, clock
    ):
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "shortlisted")
        clock.forward(minutes=10)
        _set_status(client, user, application_id, "hired")
        assert _run(db_session, clock, minutes=10) == 0

        assert _run(db_session, clock, minutes=6) == 1
        assert [m["subject"] for m in outbox] == [f"«{JOB_PAYLOAD['position']}»: arizangiz qabul qilindi"]

    @pytest.mark.parametrize("status", ["reviewing", "withdrawn"])
    def test_small_steps_are_not_news(self, client, db_session, user, job, outbox, clock, status):
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, status)
        assert _run(db_session, clock) == 0 and outbox == []

    def test_each_step_once_and_never_backwards(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        for status, total in (
            ("shortlisted", 1),
            ("reviewing", 1),
            ("shortlisted", 1),
            ("interview", 2),
            ("shortlisted", 2),
            ("rejected", 3),
            ("shortlisted", 4),  # Reconsidered after a rejection: news again.
        ):
            _set_status(client, user, application_id, status)
            _run(db_session, clock)
            assert len(outbox) == total, status

    def test_portal_candidate_gets_it_without_the_sign_up_hint(
        self, client, db_session, user, job, outbox, clock
    ):
        tokens = _register(client, "signed@example.com")
        outbox.clear()
        application_id = _guest(client, db_session, job, "signed@example.com", headers=_bearer(tokens.json()["access_token"]))
        _set_status(client, user, application_id, "hired")
        _run(db_session, clock)

        assert len(outbox) == 1
        assert "Tabriklaymiz" in outbox[0]["text"] and "tsangiz" not in outbox[0]["text"]

    def test_hr_typed_applicants_are_never_emailed(
        self, client, db_session, user, sample_application, outbox, clock
    ):
        assert _set_status(client, user, sample_application["id"], "rejected")["candidate_update"] is None
        assert _run(db_session, clock) == 0 and outbox == []

    @pytest.mark.parametrize("notified", [True, False])
    def test_hr_upload_follows_the_notify_choice(
        self, client, db_session, user, job, outbox, clock, notified
    ):
        application_id = _guest(client, db_session, job)
        application = db_session.get(Application, application_id)
        application.source = "hr_upload"
        application.candidate_notified_at = datetime.now(timezone.utc) if notified else None
        db_session.commit()

        _set_status(client, user, application_id, "rejected")
        _run(db_session, clock)
        assert len(outbox) == (1 if notified else 0)

    def test_made_up_address_is_never_used(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        db_session.get(Application, application_id).email = "anonymous+1a2b@candidates.local"
        db_session.commit()
        _set_status(client, user, application_id, "rejected")
        assert _rows(db_session, application_id) == []

    def test_hidden_company(self, client, db_session, user, outbox, clock):
        job = _make_job(client, user, hide_company_in_emails=True)
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "hired")
        _run(db_session, clock)
        assert JOB_PAYLOAD["company_name"] not in outbox[0]["html"] + outbox[0]["text"] + outbox[0]["subject"]


class TestSwitch:
    def test_on_by_default_and_updatable(self, client, user, job):
        assert job["notify_candidates"] is True
        url = f"/api/jobs/{job['id']}"
        assert client.put(url, json={"notify_candidates": False}, headers=user["headers"]).json()[
            "notify_candidates"
        ] is False
        assert client.put(url, json={"notify_candidates": None}, headers=user["headers"]).json()[
            "notify_candidates"
        ] is False

    def test_off_sends_nothing_even_when_already_scheduled(self, client, db_session, user, job, outbox, clock):
        first = _guest(client, db_session, job, "one@example.com")
        _set_status(client, user, first, "rejected")
        client.put(f"/api/jobs/{job['id']}", json={"notify_candidates": False}, headers=user["headers"])
        second = _guest(client, db_session, job, "two@example.com")
        assert _set_status(client, user, second, "rejected")["candidate_update"] is None

        assert _run(db_session, clock) == 0 and outbox == []
        assert _rows(db_session, first) == []


class TestInterviewEmails:
    def test_scheduled_moved_link_cancelled(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        interview = _interview(client, user, application_id, meeting_link=None)
        # The status says the same thing: one email, not two.
        _set_status(client, user, application_id, "interview")
        assert _run(db_session, clock) == 1
        message = outbox[0]
        assert "suhbat belgilandi" in message["subject"] and "(GMT+5)" in message["subject"]
        assert "Davomiyligi: 45 daqiqa" in message["text"]
        assert "INTERNAL" not in message["html"] and "Dilnoza" not in message["html"]

        url = f"/api/interviews/{interview['id']}"
        client.patch(url, json={"notes": "nothing to tell"}, headers=user["headers"])
        assert _run(db_session, clock) == 0

        client.patch(url, json={"meeting_link": MEETING}, headers=user["headers"])
        assert _run(db_session, clock) == 1
        assert "havolasi yangilandi" in outbox[1]["subject"]
        # HR types the link freely: it is on the signed page, never in the email.
        assert MEETING not in outbox[1]["html"] + outbox[1]["text"]

        new_time = datetime.now(timezone.utc) + timedelta(hours=72)
        client.patch(url, json={"scheduled_at": new_time.isoformat()}, headers=user["headers"])
        assert _run(db_session, clock) == 1
        assert "suhbat vaqti o'zgardi" in outbox[2]["subject"]

        assert client.delete(url, headers=user["headers"]).status_code == 204
        assert _run(db_session, clock) == 1
        assert "bekor qilindi" in outbox[3]["subject"] and "(GMT+5)" in outbox[3]["text"]
        assert len(outbox) == 4

    def test_changes_within_the_delay_become_one_email(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        interview = _interview(client, user, application_id)
        moved = datetime.now(timezone.utc) + timedelta(hours=72)
        client.patch(
            f"/api/interviews/{interview['id']}",
            json={"scheduled_at": moved.isoformat()},
            headers=user["headers"],
        )
        assert _run(db_session, clock) == 1
        assert "suhbat belgilandi" in outbox[0]["subject"]

    def test_cancelled_before_it_was_told_sends_nothing(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        interview = _interview(client, user, application_id)
        client.patch(
            f"/api/interviews/{interview['id']}", json={"status": "cancelled"}, headers=user["headers"]
        )
        assert _run(db_session, clock) == 0 and outbox == []

    def test_interview_starting_soon_does_not_wait(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        _interview(client, user, application_id, hours=1)
        assert _run(db_session, clock, minutes=0) == 1
        assert len(outbox) == 1

    def test_past_interview_is_not_announced(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        _interview(client, user, application_id, hours=-5)
        assert _run(db_session, clock) == 0 and outbox == []


class TestDelivery:
    def test_suppressed_address(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        db_session.add(CandidateEmailOptOut(email=GUEST, reason="opt_out"))
        db_session.commit()
        _set_status(client, user, application_id, "rejected")

        assert _run(db_session, clock) == 0 and outbox == []
        assert [(r.status, r.reason) for r in _rows(db_session, application_id)] == [("skipped", "suppressed")]

    def test_bad_domain(self, client, db_session, user, job, outbox, clock, monkeypatch):
        monkeypatch.setattr(cv_upload, "check_email_domain", lambda email: cv_upload.EMAIL_NO_MAIL_SERVER)
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "rejected")
        _run(db_session, clock)
        assert outbox == []
        assert [(r.status, r.reason) for r in _rows(db_session, application_id)] == [("skipped", "bad_email")]

    def test_hr_limit_postpones_instead_of_dropping(
        self, client, db_session, user, job, outbox, clock, monkeypatch
    ):
        monkeypatch.setattr(settings, "CANDIDATE_UPDATE_EMAILS_PER_HR_PER_DAY", 1)
        for email in ("one@example.com", "two@example.com"):
            _set_status(client, user, _guest(client, db_session, job, email), "rejected")

        assert _run(db_session, clock) == 1
        assert _run(db_session, clock, minutes=61) == 0
        assert _run(db_session, clock, minutes=24 * 60) == 1
        assert sorted(m["to"][0] for m in outbox) == ["one@example.com", "two@example.com"]

    def test_one_applicant_is_never_flooded(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        for index in range(candidate_updates.MAX_PER_APPLICATION_PER_DAY + 2):
            _set_status(client, user, application_id, "rejected" if index % 2 else "hired")
            _run(db_session, clock)
        assert len(outbox) == candidate_updates.MAX_PER_APPLICATION_PER_DAY

    def test_provider_outage_is_retried_but_a_timeout_is_not(
        self, client, db_session, user, job, clock, monkeypatch
    ):
        answers = [
            EmailDeliveryResult(False, error="down", status_code=503),
            EmailDeliveryResult(False, error="timeout"),
        ]
        monkeypatch.setattr(email_service, "_api_key", lambda: "re_test_key")
        monkeypatch.setattr(email_service, "_post_email", lambda payload, *, context: answers.pop(0))
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "rejected")

        _run(db_session, clock)
        assert [(r.status, r.reason) for r in _rows(db_session, application_id)] == [
            ("scheduled", "provider_503")
        ]
        _run(db_session, clock)
        assert [(r.status, r.reason) for r in _rows(db_session, application_id)] == [
            ("failed", "provider_unreachable")
        ]
        assert _run(db_session, clock, minutes=600) == 0 and answers == []

    def test_changed_while_queued_is_not_sent(
        self, client, db_session, user, job, outbox, clock, monkeypatch
    ):
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "rejected")
        monkeypatch.setattr(candidate_notifications, "publish", lambda db, result: None)
        assert _run(db_session, clock) == 1
        row = _rows(db_session, application_id)[0]
        _set_status(client, user, application_id, "reviewing")

        assert candidate_notifications.deliver(db_session, row.id) == "skipped"
        assert outbox == [] and _rows(db_session, application_id)[0].reason == "outdated"

    def test_one_broken_row_does_not_stop_the_others(
        self, client, db_session, user, job, outbox, clock, monkeypatch
    ):
        broken = _guest(client, db_session, job, "one@example.com")
        fine = _guest(client, db_session, job, "two@example.com")
        for application_id in (broken, fine):
            _set_status(client, user, application_id, "rejected")
        real = candidate_updates.current_topic

        def flaky(db, application, *args, **kwargs):
            if application.id == broken:
                raise RuntimeError("boom")
            return real(db, application, *args, **kwargs)

        monkeypatch.setattr(candidate_updates, "current_topic", flaky)
        assert _run(db_session, clock) == 1
        assert [m["to"] for m in outbox] == [["two@example.com"]]
        assert _rows(db_session, broken)[0].status == "scheduled"

    def test_deleted_application_takes_its_emails_along(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        _set_status(client, user, application_id, "rejected")
        assert client.delete(f"/api/applications/{application_id}", headers=user["headers"]).status_code == 204
        assert _run(db_session, clock) == 0 and outbox == []

    def test_beat_runs_it(self):
        from app.core.celery_app import celery_app

        tasks = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
        name = "app.tasks.notifications.send_due_candidate_updates_task"
        assert name in tasks and name in celery_app.tasks


class TestTrackPage:
    def _invite(self, client, db_session, user, job, outbox, clock):
        application_id = _guest(client, db_session, job)
        _interview(client, user, application_id)
        _run(db_session, clock)
        return application_id, outbox[0]

    def test_guest_sees_the_interview_and_its_link(self, client, db_session, user, job, outbox, clock):
        _, message = self._invite(client, db_session, user, job, outbox, clock)
        response = client.post(TRACK, json={"token": _token(message)})

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "interview_scheduled"
        assert [(i["duration_minutes"], i["meeting_link"]) for i in body["interviews"]] == [(45, MEETING)]
        assert "INTERNAL" not in response.text and "Dilnoza" not in response.text

    def test_corrected_address_closes_the_meeting_to_the_old_one(
        self, client, db_session, user, job, outbox, clock
    ):
        application_id, message = self._invite(client, db_session, user, job, outbox, clock)
        db_session.get(Application, application_id).email = "right@example.com"
        db_session.commit()

        body = client.post(TRACK, json={"token": _token(message)}).json()
        assert body["interviews"] == []
        old_owner = _register(client, GUEST)
        claimed = client.post(
            CLAIM, json={"token": _token(message)}, headers=_bearer(old_owner.json()["access_token"])
        )
        assert claimed.status_code == 410

    def test_past_interview_is_not_listed(self, client, db_session, user, job, outbox, clock):
        _, message = self._invite(client, db_session, user, job, outbox, clock)
        db_session.query(Interview).update(
            {Interview.scheduled_at: datetime.now(timezone.utc) - timedelta(hours=1)}
        )
        db_session.commit()
        assert client.post(TRACK, json={"token": _token(message)}).json()["interviews"] == []

    def test_guest_signs_up_later_and_adds_the_application(
        self, client, db_session, user, job, outbox, clock
    ):
        application_id, message = self._invite(client, db_session, user, job, outbox, clock)
        stranger = _register(client, "stranger@example.com")
        refused = client.post(CLAIM, json={"token": _token(message)}, headers=_bearer(stranger.json()["access_token"]))
        assert refused.status_code == 403

        owner = _register(client, GUEST)
        claimed = client.post(CLAIM, json={"token": _token(message)}, headers=_bearer(owner.json()["access_token"]))
        assert claimed.status_code == 200, claimed.text
        assert claimed.json() == {"application_id": application_id}

    def test_not_me_closes_every_link_and_stops_the_emails(
        self, client, db_session, user, job, outbox, clock
    ):
        application_id, first = self._invite(client, db_session, user, job, outbox, clock)
        _set_status(client, user, application_id, "hired")
        _run(db_session, clock)
        second = outbox[1]
        optout = _token(second, "/candidate/email-settings")
        assert client.post(OPT_OUT, json={"token": optout, "reason": "not_me"}).status_code == 200

        assert client.post(TRACK, json={"token": _token(first)}).status_code == 410
        _set_status(client, user, application_id, "rejected")
        assert _run(db_session, clock) == 0 and len(outbox) == 2


class TestRendering:
    COMMON = {
        "position": "Dev\r\nBcc: victim@example.com",
        "name": "<img src=x>",
        "company": "<b>Evil</b> {team}",
        "track_url": "https://app.example/candidate/track?token=a&lang=en",
        "optout_url": "https://app.example/candidate/email-settings?token=b",
        "language_urls": {"uz": "https://app.example/t", "ru": "https://app.example/t"},
        "when": datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc),
        "duration_minutes": 60,
        "can_register": True,
    }

    @pytest.mark.parametrize("event", sorted(candidate_emails._UPDATE_EVENTS))
    @pytest.mark.parametrize("language", candidate_emails.LANGUAGES)
    def test_every_event_in_every_language_is_complete_and_escaped(self, event, language):
        message = candidate_emails.render_update(event=event, language=language, **self.COMMON)
        assert "<img src=x" not in message.html and "<b>Evil</b>" not in message.html
        assert "\n" not in message.subject and "\r" not in message.subject
        for placeholder in ("{position}", "{when}", "{minutes}", "{company}"):
            assert placeholder not in message.subject + message.text
        if event in ("interview_scheduled", "interview_moved", "interview_cancelled"):
            assert "20.12.2026 14:30 (GMT+5)" in message.text

    def test_texts_match_across_languages(self):
        keys = set(candidate_emails._UPDATE_TEXTS["uz"])
        for language in candidate_emails.LANGUAGES:
            assert set(candidate_emails._UPDATE_TEXTS[language]) == keys
