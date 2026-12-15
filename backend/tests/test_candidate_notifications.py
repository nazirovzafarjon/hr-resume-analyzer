"""Candidate notification emails for HR-uploaded CVs.

Covers deciding and sending the "review started" email (language, hidden
company, dedupe, suppression, bad domains, the per-HR daily limit, provider
failures, single send), the signed track / opt-out / one-click links, linking
the application to a verified account, the Resend webhook and its signature,
and the vacancy's hide-company flag.
"""

import json
import shutil
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

from app.core.config import settings
from app.core.security import (
    TOKEN_PURPOSE_CANDIDATE_OPTOUT,
    TOKEN_PURPOSE_CANDIDATE_TRACK,
    create_access_token,
    create_candidate_email_token,
)
from app.models.application import Application
from app.models.application_form import ApplicationForm
from app.models.candidate_notification import CandidateEmailOptOut, CandidateNotification
from app.routers import application_cv as applications_router
from app.routers import candidate_email as candidate_email_router
from app.services import candidate_emails, candidate_notifications, cv_upload, resend_webhook
from app.services import email as email_service
from app.services.email import EmailDeliveryResult
from tests.payloads import JOB_PAYLOAD
from tests.test_candidate_portal import _bearer, _register, _register_raw
from tests.test_cv_upload import _confirm, _parse

TRACK = "/api/public/candidate-email/track"
OPT_OUT = "/api/public/candidate-email/opt-out"
UNSUBSCRIBE = "/api/public/candidate-email/unsubscribe"
WEBHOOK = "/api/webhooks/resend"
CLAIM = "/api/candidate/applications/claim"
WEBHOOK_SECRET = "whsec_" + "c2VjcmV0LWtleS1mb3ItdGVzdHMtb25seQ=="
CV_EMAIL = "aziz.karimov@example.com"


@pytest.fixture(autouse=True)
def platform(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 5)
    monkeypatch.setattr(settings, "AI_API_KEY", "sk-platform-test")
    monkeypatch.setattr(settings, "CANDIDATE_EMAILS_PER_HR_PER_DAY", 100)
    monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", "")
    monkeypatch.setattr(cv_upload, "check_email_domain", lambda email: cv_upload.EMAIL_OK)
    applications_router.reset_rate_limits()
    candidate_email_router.reset_rate_limits()
    shutil.rmtree(Path(settings.UPLOAD_DIR) / cv_upload.DRAFTS_DIR, ignore_errors=True)
    yield
    applications_router.reset_rate_limits()
    candidate_email_router.reset_rate_limits()


@pytest.fixture
def outbox(monkeypatch):
    """Resend is configured and accepts every email; the payloads are kept."""
    sent: list[dict] = []

    def fake_post(payload, *, context):
        sent.append(payload)
        return EmailDeliveryResult(success=True, message_id=f"msg_{len(sent)}", status_code=200)

    monkeypatch.setattr(email_service, "_api_key", lambda: "re_test_key")
    monkeypatch.setattr(email_service, "_post_email", fake_post)
    return sent


def _upload(client, job, **overrides):
    draft, _ = _parse(client, job)
    assert draft.status_code == 200, draft.text
    response = _confirm(client, job, draft.json(), **overrides)
    assert response.status_code == 201, response.text
    return response.json()


def _job(client, headers, **overrides):
    response = client.post("/api/jobs", json={**JOB_PAYLOAD, **overrides}, headers=headers)
    assert response.status_code == 201, response.text
    body = response.json()
    return {"id": body["id"], "data": body, "headers": headers}


def _notification(db_session, application_id) -> CandidateNotification:
    db_session.expire_all()
    return db_session.query(CandidateNotification).filter_by(application_id=application_id).one()


def _tokens(db_session, application_id):
    notification = _notification(db_session, application_id)
    eh = candidate_notifications.email_hash(notification.email)

    def make(purpose, days=30):
        return create_candidate_email_token(
            notification.id, purpose=purpose, email_hash=eh, expires_delta=timedelta(days=days)
        )

    return make(TOKEN_PURPOSE_CANDIDATE_TRACK), make(TOKEN_PURPOSE_CANDIDATE_OPTOUT)


def _link_token(payload, path):
    """The token inside a link of a sent email."""
    marker = f"{path}?token="
    start = payload["html"].index(marker) + len(marker)
    end = min(i for i in (payload["html"].find(c, start) for c in "&\"") if i != -1)
    return payload["html"][start:end]


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------


class TestSending:
    def test_saving_an_upload_emails_the_candidate(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)

        assert len(outbox) == 1
        message = outbox[0]
        assert message["to"] == [CV_EMAIL]
        assert message["subject"] == f"«{JOB_PAYLOAD['position']}» vakansiyasi bo'yicha CV ingiz ko'rib chiqilmoqda"
        assert f"{JOB_PAYLOAD['company_name']}</strong> HR jamoasi" in message["html"]
        assert "Arizani kuzatish" in message["html"] and "Bu men emasman / xabar olmaslik" in message["html"]
        assert "Русский" in message["html"] and "English" in message["html"]
        assert "/candidate/track?token=" in message["html"] and "/candidate/email-settings?token=" in message["html"]
        assert message["text"].startswith("Assalomu alaykum, Aziz Karimov!")
        unsubscribe = message["headers"]["List-Unsubscribe"]
        assert unsubscribe.startswith(f"<{settings.FRONTEND_BASE_URL}/api/public/candidate-email/unsubscribe?token=")
        assert message["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

        notification = _notification(db_session, saved["id"])
        assert (notification.status, notification.provider_message_id) == ("sent", "msg_1")
        detail = client.get(f"/api/applications/{saved['id']}", headers=sample_job["headers"]).json()
        assert detail["candidate_notified_at"] is not None
        assert detail["candidate_notification"]["status"] == "sent"
        listed = client.get("/api/applications", headers=sample_job["headers"]).json()
        assert listed[0]["candidate_notification"]["status"] == "sent"

    def test_hidden_company_and_form_language(self, client, db_session, user, outbox):
        job = _job(client, user["headers"], hide_company_in_emails=True)
        db_session.add(ApplicationForm(job_id=job["id"], public_token=uuid.uuid4().hex, fields=[], language="ru"))
        db_session.commit()

        _upload(client, job)

        html = outbox[0]["html"]
        assert outbox[0]["subject"] == f"Ваше резюме на вакансию «{JOB_PAYLOAD['position']}» рассматривается"
        assert "HR-команда одной компании" in html
        assert JOB_PAYLOAD["company_name"] not in html and JOB_PAYLOAD["company_name"] not in outbox[0]["text"]
        assert "O&#x27;zbekcha" in html and "English" in html and '<html lang="ru">' in html

    def test_hr_can_save_without_notifying_and_notify_later(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job, notify_candidate=False)
        assert outbox == [] and saved["candidate_notification"] is None

        response = client.post(f"/api/applications/{saved['id']}/notify-candidate", headers=sample_job["headers"])

        assert response.status_code == 200, response.text
        assert response.json()["candidate_notification"]["status"] == "sent"
        assert len(outbox) == 1
        again = client.post(f"/api/applications/{saved['id']}/notify-candidate", headers=sample_job["headers"])
        assert again.status_code == 409
        assert len(outbox) == 1

    def test_no_email_means_no_notification(self, client, sample_job, outbox):
        saved = _upload(client, sample_job, email="")
        assert saved["candidate_notification"] is None and outbox == []
        response = client.post(f"/api/applications/{saved['id']}/notify-candidate", headers=sample_job["headers"])
        assert response.status_code == 409

    def test_only_hr_uploads_and_own_applications(self, client, sample_job, other_user, application_factory, outbox):
        form_application = application_factory(sample_job["id"]).json()
        response = client.post(
            f"/api/applications/{form_application['id']}/notify-candidate", headers=sample_job["headers"]
        )
        assert response.status_code == 409
        saved = _upload(client, sample_job, notify_candidate=False)
        response = client.post(f"/api/applications/{saved['id']}/notify-candidate", headers=other_user["headers"])
        assert response.status_code == 404
        assert outbox == []

    def test_suppressed_address_is_skipped(self, client, db_session, sample_job, outbox):
        db_session.add(CandidateEmailOptOut(email=CV_EMAIL, reason="opt_out"))
        db_session.commit()

        saved = _upload(client, sample_job)

        assert outbox == []
        assert saved["candidate_notification"]["status"] == "skipped"
        assert saved["candidate_notification"]["reason"] == "suppressed"
        assert saved["candidate_notified_at"] is None

    def test_domain_without_mail_server_is_skipped(self, client, sample_job, monkeypatch, outbox):
        monkeypatch.setattr(cv_upload, "check_email_domain", lambda email: cv_upload.EMAIL_NO_MAIL_SERVER)
        saved = _upload(client, sample_job)
        assert outbox == []
        assert saved["candidate_notification"]["reason"] == "bad_email"

    def test_one_email_per_address_and_vacancy(self, client, user, outbox):
        job = _job(client, user["headers"])
        other_job = _job(client, user["headers"], position="Data engineer")

        _upload(client, job)
        second = _upload(client, job)
        third = _upload(client, other_job)

        assert second["candidate_notification"]["reason"] == "duplicate"
        assert third["candidate_notification"]["status"] == "sent"
        assert len(outbox) == 2

    def test_daily_limit_per_hr(self, client, user, monkeypatch, outbox):
        monkeypatch.setattr(settings, "CANDIDATE_EMAILS_PER_HR_PER_DAY", 1)
        first = _upload(client, _job(client, user["headers"]))
        second_job = _job(client, user["headers"], position="Data engineer")
        second = _upload(client, second_job)

        assert first["candidate_notification"]["status"] == "sent"
        assert second["candidate_notification"]["reason"] == "daily_limit"
        assert len(outbox) == 1

        # Next day (the window is rolling): HR presses "Notify" and it goes out.
        monkeypatch.setattr(settings, "CANDIDATE_EMAILS_PER_HR_PER_DAY", 2)
        response = client.post(f"/api/applications/{second['id']}/notify-candidate", headers=user["headers"])
        assert response.json()["candidate_notification"]["status"] == "sent"

    def test_unconfigured_email_fails_visibly_then_resends(self, client, sample_job, monkeypatch):
        monkeypatch.setattr(email_service, "_api_key", lambda: None)
        saved = _upload(client, sample_job)
        assert saved["candidate_notification"]["status"] == "failed"
        assert saved["candidate_notification"]["reason"] == "email_not_configured"

        sent = []
        monkeypatch.setattr(email_service, "_api_key", lambda: "re_test_key")
        monkeypatch.setattr(
            email_service, "_post_email", lambda payload, *, context: sent.append(payload) or EmailDeliveryResult(True, "m1")
        )
        response = client.post(f"/api/applications/{saved['id']}/notify-candidate", headers=sample_job["headers"])
        assert response.json()["candidate_notification"]["status"] == "sent"
        assert len(sent) == 1

    def test_provider_refusal_is_recorded(self, client, sample_job, monkeypatch):
        monkeypatch.setattr(email_service, "_api_key", lambda: "re_test_key")
        monkeypatch.setattr(
            email_service,
            "_post_email",
            lambda payload, *, context: EmailDeliveryResult(False, error="bad", status_code=422),
        )
        saved = _upload(client, sample_job)
        assert saved["candidate_notification"]["status"] == "failed"
        assert saved["candidate_notification"]["reason"] == "provider_422"
        assert saved["candidate_notified_at"] is None

    def test_unexpected_error_does_not_leave_it_sending(self, client, sample_job, monkeypatch):
        monkeypatch.setattr(email_service, "_api_key", lambda: "re_test_key")

        def boom(payload, *, context):
            raise RuntimeError("provider client bug")

        monkeypatch.setattr(email_service, "_post_email", boom)
        saved = _upload(client, sample_job)
        assert saved["candidate_notification"]["status"] == "failed"
        assert saved["candidate_notification"]["reason"] == "error"

    def test_redelivered_event_sends_once(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        notification = _notification(db_session, saved["id"])

        assert candidate_notifications.deliver(db_session, notification.id) == "not_queued"
        assert len(outbox) == 1

    def test_an_application_with_an_email_can_be_deleted(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        response = client.delete(f"/api/applications/{saved['id']}", headers=sample_job["headers"])
        assert response.status_code == 204, response.text
        assert db_session.query(CandidateNotification).count() == 0

    def test_outbox_carries_only_the_row_id(self, client, db_session, sample_job, outbox):
        from app.models.outbox import OutboxEvent

        _upload(client, sample_job)
        events = db_session.query(OutboxEvent).filter_by(event_type="candidate_notification").all()
        assert [event.payload for event in events] == [{"notification_id": events[0].payload["notification_id"]}]


class TestRendering:
    def test_values_are_escaped_and_single_line(self):
        message = candidate_emails.render_review_started(
            language="en",
            name='<img src=x onerror="alert(1)">',
            position="Dev\r\nBcc: victim@example.com",
            company="<b>Evil</b>",
            track_url="https://app.example/candidate/track?token=a&lang=en",
            optout_url="https://app.example/candidate/email-settings?token=b",
            language_urls={"uz": "https://app.example/t?lang=uz", "ru": "https://app.example/t?lang=ru"},
        )
        assert "<img src=x" not in message.html and "<b>Evil</b>" not in message.html
        assert "&lt;img" in message.html
        assert "\n" not in message.subject and "\r" not in message.subject
        assert message.subject == "Your CV for “Dev Bcc: victim@example.com” is being reviewed"
        assert "token=a&amp;lang=en" in message.html

    def test_every_language_has_every_text(self):
        keys = set(candidate_emails._TEXTS["uz"])
        for language in candidate_emails.LANGUAGES:
            assert set(candidate_emails._TEXTS[language]) == keys
        assert candidate_emails.normalize_language("xx") == "uz"


# ---------------------------------------------------------------------------
# Links in the email
# ---------------------------------------------------------------------------


class TestLinks:
    def test_track_link_from_the_email(self, client, sample_job, outbox):
        _upload(client, sample_job)
        token = _link_token(outbox[0], "/candidate/track")

        response = client.post(TRACK, json={"token": token})

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["position"] == JOB_PAYLOAD["position"]
        assert body["company_name"] == JOB_PAYLOAD["company_name"]
        assert body["status"] == "submitted"
        assert body["language"] == "uz"
        assert (body["emails_stopped"], body["linked"]) == (False, False)
        # Nothing about the CV or the HR side leaks.
        assert set(body) == {"position", "company_name", "status", "submitted_at", "language", "emails_stopped", "linked", "interviews"}
        assert body["interviews"] == []

    def test_track_hides_the_company_when_the_vacancy_does(self, client, db_session, user, outbox):
        job = _job(client, user["headers"], hide_company_in_emails=True)
        saved = _upload(client, job)
        track, _ = _tokens(db_session, saved["id"])
        assert client.post(TRACK, json={"token": track}).json()["company_name"] is None

    def test_bad_tokens_are_gone(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        track, optout = _tokens(db_session, saved["id"])
        notification = _notification(db_session, saved["id"])
        expired = create_candidate_email_token(
            notification.id,
            purpose=TOKEN_PURPOSE_CANDIDATE_TRACK,
            email_hash=candidate_notifications.email_hash(notification.email),
            expires_delta=timedelta(seconds=-1),
        )
        other_address = create_candidate_email_token(
            notification.id,
            purpose=TOKEN_PURPOSE_CANDIDATE_TRACK,
            email_hash=candidate_notifications.email_hash("someone@example.com"),
            expires_delta=timedelta(days=1),
        )
        session = create_access_token(subject=1)
        for token in (optout, expired, other_address, session, track[:-4] + "AAAA", "x" * 40):
            response = client.post(TRACK, json={"token": token})
            assert response.status_code == 410, token
            assert response.json()["detail"] == "This link is no longer valid."
        # A track token cannot opt anyone out.
        assert client.post(OPT_OUT, json={"token": track, "reason": "unsubscribe"}).status_code == 410
        assert client.post(TRACK, json={"token": track, "extra": 1}).status_code == 422

    def test_not_me(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        track, optout = _tokens(db_session, saved["id"])

        response = client.post(OPT_OUT, json={"token": optout, "reason": "not_me"})

        assert response.status_code == 200 and response.json() == {"status": "not_me"}
        assert _notification(db_session, saved["id"]).status == "not_me"
        assert db_session.query(CandidateEmailOptOut).filter_by(email=CV_EMAIL).one().reason == "not_me"
        assert client.post(TRACK, json={"token": track}).status_code == 410
        detail = client.get(f"/api/applications/{saved['id']}", headers=sample_job["headers"]).json()
        assert detail["candidate_notification"]["status"] == "not_me"
        assert client.post(
            f"/api/applications/{saved['id']}/notify-candidate", headers=sample_job["headers"]
        ).status_code == 409
        # Idempotent.
        assert client.post(OPT_OUT, json={"token": optout, "reason": "not_me"}).status_code == 200

    def test_unsubscribe_keeps_tracking(self, client, db_session, user, outbox):
        job = _job(client, user["headers"])
        saved = _upload(client, job)
        track, optout = _tokens(db_session, saved["id"])

        assert client.post(OPT_OUT, json={"token": optout, "reason": "unsubscribe"}).json() == {"status": "opted_out"}

        body = client.post(TRACK, json={"token": track}).json()
        assert body["emails_stopped"] is True
        # Another vacancy of any HR: the address gets nothing more.
        other = _upload(client, _job(client, user["headers"], position="QA"))
        assert other["candidate_notification"]["reason"] == "suppressed"
        assert len(outbox) == 1

    def test_one_click_unsubscribe(self, client, db_session, sample_job, outbox):
        _upload(client, sample_job)
        url = outbox[0]["headers"]["List-Unsubscribe"].strip("<>")
        path = url[len(settings.FRONTEND_BASE_URL):]

        assert client.get(path).status_code == 405  # Link scanners only GET.
        response = client.post(path, data={"List-Unsubscribe": "One-Click"})

        assert response.status_code == 200
        assert db_session.query(CandidateEmailOptOut).filter_by(email=CV_EMAIL).one().reason == "opt_out"
        assert client.post(f"{UNSUBSCRIBE}?token={'x' * 40}").status_code == 410

    def test_link_endpoints_are_rate_limited(self, client, monkeypatch):
        monkeypatch.setattr(
            candidate_email_router, "_link_limiter", candidate_email_router.SlidingWindowLimiter(2, 60)
        )
        for _ in range(2):
            assert client.post(TRACK, json={"token": "x" * 40}).status_code == 410
        response = client.post(TRACK, json={"token": "x" * 40})
        assert response.status_code == 429 and int(response.headers["Retry-After"]) >= 1


# ---------------------------------------------------------------------------
# Linking the application to an account
# ---------------------------------------------------------------------------


class TestClaim:
    def test_verified_owner_of_the_address_links_it(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        track, _ = _tokens(db_session, saved["id"])
        candidate = _register(client, CV_EMAIL.upper()).json()
        headers = _bearer(candidate["access_token"])

        response = client.post(CLAIM, json={"token": track}, headers=headers)

        assert response.status_code == 200, response.text
        assert response.json() == {"application_id": saved["id"]}
        assert client.post(CLAIM, json={"token": track}, headers=headers).status_code == 200  # idempotent
        assert client.post(TRACK, json={"token": track}).json()["linked"] is True
        apps = client.get("/api/candidate/applications", headers=headers).json()
        assert [a["id"] for a in apps] == [saved["id"]]
        # The CV HR uploaded is not handed to whoever owns the address.
        detail = client.get(f"/api/candidate/applications/{saved['id']}", headers=headers).json()
        assert detail["has_resume"] is False
        assert client.get(f"/api/candidate/applications/{saved['id']}/resume", headers=headers).status_code == 404

    def test_other_address_or_unverified_account_cannot(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        track, _ = _tokens(db_session, saved["id"])
        stranger = _bearer(_register(client, "stranger@example.com").json()["access_token"])
        unverified = _bearer(_register_raw(client, CV_EMAIL).json()["access_token"])

        assert client.post(CLAIM, json={"token": track}, headers=stranger).status_code == 403
        assert client.post(CLAIM, json={"token": track}, headers=unverified).status_code == 403
        assert client.post(CLAIM, json={"token": track}, headers=sample_job["headers"]).status_code == 401
        assert client.post(CLAIM, json={"token": track}).status_code == 401
        db_session.expire_all()
        assert db_session.get(Application, saved["id"]).candidate_account_id is None

    def test_not_me_unlinks_and_blocks_claims(self, client, db_session, sample_job, outbox):
        saved = _upload(client, sample_job)
        track, optout = _tokens(db_session, saved["id"])
        headers = _bearer(_register(client, CV_EMAIL).json()["access_token"])
        assert client.post(CLAIM, json={"token": track}, headers=headers).status_code == 200

        client.post(OPT_OUT, json={"token": optout, "reason": "not_me"})

        db_session.expire_all()
        assert db_session.get(Application, saved["id"]).candidate_account_id is None
        assert client.post(CLAIM, json={"token": track}, headers=headers).status_code == 410


# ---------------------------------------------------------------------------
# Resend webhook
# ---------------------------------------------------------------------------


def _webhook(client, event, *, secret=WEBHOOK_SECRET, timestamp=None, signature=None):
    body = json.dumps(event).encode()
    message_id = "msg_" + uuid.uuid4().hex
    timestamp = str(int(time.time()) if timestamp is None else timestamp)
    headers = {
        "svix-id": message_id,
        "svix-timestamp": timestamp,
        "svix-signature": signature or resend_webhook.sign(secret, message_id, timestamp, body),
        "content-type": "application/json",
    }
    return client.post(WEBHOOK, content=body, headers=headers)


class TestWebhook:
    def test_off_without_a_secret(self, client):
        assert _webhook(client, {"type": "email.delivered"}).status_code == 404

    def test_events_update_the_email(self, client, db_session, sample_job, monkeypatch, outbox):
        monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", WEBHOOK_SECRET)
        saved = _upload(client, sample_job)

        assert _webhook(client, {"type": "email.delivered", "data": {"email_id": "msg_1"}}).status_code == 204
        assert _notification(db_session, saved["id"]).status == "delivered"

        transient = {"type": "email.bounced", "data": {"email_id": "msg_1", "bounce": {"type": "Transient"}}}
        assert _webhook(client, transient).status_code == 204
        assert _notification(db_session, saved["id"]).status == "delivered"

        bounce = {"type": "email.bounced", "data": {"email_id": "msg_1", "bounce": {"type": "Permanent"}}}
        assert _webhook(client, bounce).status_code == 204
        assert _notification(db_session, saved["id"]).status == "bounced"
        assert db_session.query(CandidateEmailOptOut).filter_by(email=CV_EMAIL).one().reason == "bounced"

        # Unknown emails and event types are accepted and ignored.
        assert _webhook(client, {"type": "email.opened", "data": {"email_id": "msg_1"}}).status_code == 204
        assert _webhook(client, {"type": "email.bounced", "data": {"email_id": "nope"}}).status_code == 204

    def test_complaint_suppresses(self, client, db_session, sample_job, monkeypatch, outbox):
        monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", WEBHOOK_SECRET)
        saved = _upload(client, sample_job)
        assert _webhook(client, {"type": "email.complained", "data": {"email_id": "msg_1"}}).status_code == 204
        assert _notification(db_session, saved["id"]).status == "complained"
        assert candidate_notifications.is_suppressed(db_session, CV_EMAIL)

    def test_refuses_forged_old_or_huge_requests(self, client, monkeypatch):
        monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", WEBHOOK_SECRET)
        event = {"type": "email.delivered", "data": {"email_id": "msg_1"}}
        other_secret = "whsec_" + "b3RoZXItc2VjcmV0LWtleQ=="

        assert _webhook(client, event, secret=other_secret).status_code == 401
        assert _webhook(client, event, signature="v1,AAAA").status_code == 401
        assert _webhook(client, event, timestamp=int(time.time()) - 600).status_code == 401
        assert client.post(WEBHOOK, json=event).status_code == 401  # no headers
        huge = {"type": "x", "data": {"pad": "a" * (candidate_email_router.MAX_WEBHOOK_BODY_BYTES + 1)}}
        assert _webhook(client, huge).status_code == 413
        not_json = b"not json"
        ts = str(int(time.time()))
        response = client.post(
            WEBHOOK,
            content=not_json,
            headers={"svix-id": "m", "svix-timestamp": ts, "svix-signature": resend_webhook.sign(WEBHOOK_SECRET, "m", ts, not_json)},
        )
        assert response.status_code == 400

    def test_signature_helpers(self):
        body = b'{"a":1}'
        signature = resend_webhook.sign(WEBHOOK_SECRET, "id1", "1700000000", body)
        resend_webhook.verify(
            WEBHOOK_SECRET, message_id="id1", timestamp="1700000000",
            signature_header=f"v1,bogus {signature}", body=body, now=1700000100,
        )
        with pytest.raises(resend_webhook.WebhookSignatureError):
            resend_webhook.verify(
                WEBHOOK_SECRET, message_id="id1", timestamp="1700000000",
                signature_header=signature, body=body + b" ", now=1700000100,
            )
        with pytest.raises(resend_webhook.WebhookSignatureError):
            resend_webhook.verify(
                WEBHOOK_SECRET, message_id="id1", timestamp="soon",
                signature_header=signature, body=body, now=1700000100,
            )


# ---------------------------------------------------------------------------
# Vacancy setting
# ---------------------------------------------------------------------------


def test_hide_company_flag_on_jobs(client, user):
    job = _job(client, user["headers"])
    assert job["data"]["hide_company_in_emails"] is False

    updated = client.put(f"/api/jobs/{job['id']}", json={"hide_company_in_emails": True}, headers=user["headers"])
    assert updated.status_code == 200, updated.text
    assert updated.json()["hide_company_in_emails"] is True
    # null leaves the flag alone.
    again = client.put(f"/api/jobs/{job['id']}", json={"hide_company_in_emails": None}, headers=user["headers"])
    assert again.json()["hide_company_in_emails"] is True
    # The old id-based public lookup is gone: jobs are never listed by id.
    assert client.get(f"/api/public/jobs/{job['id']}").status_code == 404
