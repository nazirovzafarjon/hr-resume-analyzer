"""Sign-up cannot be used to take over, guess or mail-bomb an address.

Security review 2026-12-15:

* confirming an email never activates a password its owner did not choose;
* the attempts of a 6-digit code hold under parallel requests;
* sign-ups and wrong codes are paced per address and per client.
"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import create_candidate_email_verification_token, hash_password
from app.crud import pending_registration as pending_crud
from app.crud.query_utils import take_attempt
from app.crud.user import get_user_by_email
from app.models.pending_registration import PendingRegistration
from app.services import signup_throttle
from app.services.email import EmailDeliveryResult

VICTIM = "victim@example.com"
STRANGER_PASSWORD = "StrangerPass123"
OWNER_PASSWORD = "OwnerPass12345"


@pytest.fixture
def emails(monkeypatch):
    sent: list[dict] = []

    def fake_send(email, token, code=None, path="/verify-email"):
        sent.append({"email": email, "token": token, "code": code})
        return EmailDeliveryResult(success=True, message_id="m")

    monkeypatch.setattr("app.services.auth.send_hr_registration_email", fake_send)
    return sent


def _hr_register(client, email=VICTIM, password=STRANGER_PASSWORD):
    return client.post(
        "/api/auth/register", json={"email": email, "full_name": "Someone", "password": password}
    )


def _hr_verify(client, **body):
    return client.post("/api/auth/verify-email", json=body)


def _hr_login(client, password, email=VICTIM):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _candidate_register(client, email=VICTIM, password=STRANGER_PASSWORD):
    return client.post(
        "/api/candidate/auth/register", json={"email": email, "full_name": "Someone", "password": password}
    )


# --- Whose password does a confirmed email get? ------------------------------------


def test_hr_owner_confirming_a_strangers_signup_sets_their_own_password(client, db_session, emails):
    owner_key = _hr_register(client, password=OWNER_PASSWORD).json()["registration_key"]
    # A stranger signs up with the same address afterwards: newest email wins.
    _hr_register(client, password=STRANGER_PASSWORD)
    token = emails[-1]["token"]

    for body in ({"token": token}, {"token": token, "registration_key": owner_key}):
        response = _hr_verify(client, **body)
        assert response.status_code == 409
        assert response.json()["code"] == "PASSWORD_REQUIRED"
    assert get_user_by_email(db_session, VICTIM) is None

    assert _hr_verify(client, token=token, password=OWNER_PASSWORD).status_code == 200
    assert _hr_login(client, STRANGER_PASSWORD).status_code == 401
    assert _hr_login(client, OWNER_PASSWORD).status_code == 200


def test_hr_signup_browser_confirms_without_a_password(client, emails):
    key = _hr_register(client, password=OWNER_PASSWORD).json()["registration_key"]
    assert _hr_verify(client, token=emails[-1]["token"], registration_key=key).status_code == 200
    assert _hr_login(client, OWNER_PASSWORD).status_code == 200


def test_hr_correct_code_survives_the_password_question(client, db_session, emails):
    _hr_register(client)
    pending = pending_crud.get_by_email(db_session, VICTIM)
    pending.attempts = settings.EMAIL_VERIFICATION_MAX_ATTEMPTS - 1
    db_session.commit()
    code = emails[-1]["code"]
    assert _hr_verify(client, email=VICTIM, code=code).status_code == 409
    assert _hr_verify(client, email=VICTIM, code=code, password=OWNER_PASSWORD).status_code == 200


def test_candidate_owner_confirming_a_strangers_signup_ends_their_access(client):
    stranger = _candidate_register(client).json()
    token = create_candidate_email_verification_token(stranger["candidate"]["id"])
    url = "/api/candidate/auth/verify-email"

    refused = client.post(url, json={"token": token})
    assert refused.status_code == 409 and refused.json()["code"] == "PASSWORD_REQUIRED"

    owner = client.post(url, json={"token": token, "password": OWNER_PASSWORD})
    assert owner.status_code == 200
    profile = "/api/candidate/profile"
    bearer = {"Authorization": f"Bearer {owner.json()['access_token']}"}
    assert client.get(profile, headers=bearer).status_code == 200
    # The stranger's session, refresh token and password are all dead.
    assert client.get(profile, headers={"Authorization": f"Bearer {stranger['access_token']}"}).status_code == 401
    refresh = client.post("/api/candidate/auth/refresh", json={"refresh_token": stranger["refresh_token"]})
    assert refresh.status_code == 401
    login = client.post("/api/candidate/auth/login", json={"email": VICTIM, "password": STRANGER_PASSWORD})
    assert login.status_code == 401


def test_candidate_same_password_on_another_device_keeps_the_session(client):
    created = _candidate_register(client, password=OWNER_PASSWORD).json()
    token = create_candidate_email_verification_token(created["candidate"]["id"])
    verified = client.post(
        "/api/candidate/auth/verify-email", json={"token": token, "password": OWNER_PASSWORD}
    )
    assert verified.status_code == 200
    assert verified.json()["registration_key"] is None
    bearer = {"Authorization": f"Bearer {created['access_token']}"}
    assert client.get("/api/candidate/profile", headers=bearer).status_code == 200


# --- Code attempts ------------------------------------------------------------------


def test_parallel_guesses_cannot_exceed_the_attempt_limit(client, db_session, emails):
    _hr_register(client)
    pending_id = pending_crud.get_by_email(db_session, VICTIM).id
    db_session.rollback()
    limit = settings.EMAIL_VERIFICATION_MAX_ATTEMPTS

    def guess(_):
        with SessionLocal() as db:
            return take_attempt(db, PendingRegistration, pending_id, limit)

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(guess, range(40))) == limit


def test_wrong_codes_do_not_kill_the_emailed_link(client, emails):
    key = _hr_register(client).json()["registration_key"]
    for _ in range(settings.EMAIL_VERIFICATION_MAX_ATTEMPTS + 1):
        assert _hr_verify(client, email=VICTIM, code="000000").status_code == 400
    assert _hr_verify(client, token=emails[-1]["token"], registration_key=key).status_code == 200


def test_new_signups_do_not_buy_new_guesses(client, db_session, emails):
    _hr_register(client)
    for attempt in range(signup_throttle.CODE_FAILURES_PER_ADDRESS):
        # What another sign-up does: a new code with fresh attempts.
        pending = pending_crud.get_by_email(db_session, VICTIM)
        pending.attempts = 0
        pending.code_hash = hash_password("123456")
        db_session.commit()
        assert _hr_verify(client, email=VICTIM, code="000000").status_code == 400, attempt
    locked = _hr_verify(client, email=VICTIM, code="123456", password=OWNER_PASSWORD)
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0


# --- Pace -----------------------------------------------------------------------------


def test_hr_signups_for_one_address_are_limited(client, emails):
    for _ in range(signup_throttle.SIGNUPS_PER_ADDRESS):
        assert _hr_register(client).status_code == 201
    refused = _hr_register(client)
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0
    assert len(emails) == signup_throttle.SIGNUPS_PER_ADDRESS
    assert _hr_register(client, email="other@example.com").status_code == 201


@pytest.mark.parametrize("register", [_hr_register, _candidate_register])
def test_signups_from_one_client_are_limited(client, register):
    for n in range(signup_throttle.SIGNUPS_PER_CLIENT):
        assert register(client, email=f"person{n}@example.com").status_code == 201
    assert register(client, email="one-more@example.com").status_code == 429


def test_candidate_resend_has_an_hourly_limit(client, monkeypatch):
    from app.services import candidate_auth

    _candidate_register(client)
    body = {"email": VICTIM}
    url = "/api/candidate/auth/resend-verification"
    for _ in range(settings.EMAIL_VERIFICATION_MAX_PER_HOUR):
        assert client.post(url, json=body).status_code == 200
        candidate_auth._resend_limiter.reset()  # the 60 s cooldown has passed
    assert client.post(url, json=body).status_code == 429
