"""Nobody can prepare a takeover of an account for an address they do not own.

Security audit 2026-12-13. Google sign-in links to an existing account by
email, so two things must hold:

* a profile email changes only with the code mailed to the new address
  (otherwise: put victim@company.com on your own account and wait for the
  victim's Google sign-in);
* an account whose email was never confirmed loses the creator's password,
  sessions and links when the real owner signs in with Google.
"""

import pytest

from app.core.security import hash_password
from app.models.ai_provider_config import UserAIProviderConfig
from app.models.candidate_account import CandidateAccount
from app.models.user import User
from app.services.google_auth import GoogleUserProfile
from tests.helpers import EMAIL_CHANGE_CODES

CANDIDATE_PASSWORD = "CandidatePass1"


def _google(monkeypatch, module, email, google_id="google-victim-1"):
    async def fake_authenticate(code, redirect_uri=None):  # noqa: ARG001
        return GoogleUserProfile(google_id=google_id, email=email, full_name="Real Owner", picture=None)

    monkeypatch.setattr(module, "authenticate_with_google", fake_authenticate)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Candidate Portal
# ---------------------------------------------------------------------------


def test_unverified_candidate_account_is_cleared_on_owners_google_sign_in(client, monkeypatch, db_session):
    from app.services import candidate_auth

    # A stranger registers the victim's address and never confirms it.
    stranger = client.post(
        "/api/candidate/auth/register",
        json={"email": "victim@example.com", "full_name": "Stranger", "password": CANDIDATE_PASSWORD},
    )
    assert stranger.status_code == 201
    stranger_refresh = stranger.json()["refresh_token"]

    _google(monkeypatch, candidate_auth, "victim@example.com")
    owner = client.post("/api/candidate/auth/google", json={"code": "c"})
    assert owner.status_code == 200
    assert owner.json()["candidate"]["is_email_verified"] is True

    # The stranger's password and refresh token no longer work...
    login = client.post(
        "/api/candidate/auth/login", json={"email": "victim@example.com", "password": CANDIDATE_PASSWORD}
    )
    assert login.status_code == 401
    assert client.post("/api/candidate/auth/refresh", json={"refresh_token": stranger_refresh}).status_code == 401
    # ...while the owner's Google session does.
    assert client.get("/api/candidate/profile", headers=_bearer(owner.json()["access_token"])).status_code == 200
    account = db_session.query(CandidateAccount).filter_by(email="victim@example.com").one()
    assert account.hashed_password is None


def test_verified_candidate_keeps_password_when_linking_google(client, monkeypatch):
    from app.services import candidate_auth
    from app.core.security import create_candidate_email_verification_token

    created = client.post(
        "/api/candidate/auth/register",
        json={"email": "owner@example.com", "full_name": "Owner", "password": CANDIDATE_PASSWORD},
    ).json()
    client.post(
        "/api/candidate/auth/verify-email",
        json={
            "token": create_candidate_email_verification_token(created["candidate"]["id"]),
            "registration_key": created["registration_key"],
        },
    )
    _google(monkeypatch, candidate_auth, "owner@example.com")
    assert client.post("/api/candidate/auth/google", json={"code": "c"}).status_code == 200
    login = client.post(
        "/api/candidate/auth/login", json={"email": "owner@example.com", "password": CANDIDATE_PASSWORD}
    )
    assert login.status_code == 200


def test_candidate_email_change_needs_the_code(client):
    from app.core.security import create_candidate_email_verification_token

    created = client.post(
        "/api/candidate/auth/register",
        json={"email": "me@example.com", "full_name": "Me", "password": CANDIDATE_PASSWORD},
    ).json()
    client.post(
        "/api/candidate/auth/verify-email",
        json={
            "token": create_candidate_email_verification_token(created["candidate"]["id"]),
            "registration_key": created["registration_key"],
        },
    )
    headers = _bearer(
        client.post("/api/candidate/auth/login", json={"email": "me@example.com", "password": CANDIDATE_PASSWORD}).json()[
            "access_token"
        ]
    )

    pending = client.patch("/api/candidate/profile",
        json={"email": "victim@example.com", "current_password": CANDIDATE_PASSWORD},
        headers=headers,
    )
    assert pending.status_code == 200
    assert pending.json()["email"] == "me@example.com"
    assert pending.json()["pending_email"] == "victim@example.com"
    # Not yet the account's email: the victim can still register it.
    assert client.post(
        "/api/candidate/auth/login", json={"email": "victim@example.com", "password": CANDIDATE_PASSWORD}
    ).status_code == 401

    address, code = EMAIL_CHANGE_CODES[-1]
    assert address == "victim@example.com"
    confirmed = client.post("/api/candidate/profile/email/confirm", json={"code": code}, headers=headers)
    assert confirmed.status_code == 200
    assert confirmed.json()["email"] == "victim@example.com" and confirmed.json()["pending_email"] is None
    # Older sessions end; this device continues with the pair it was given.
    assert client.get("/api/candidate/profile", headers=headers).status_code == 401
    fresh = _bearer(confirmed.json()["access_token"])
    assert client.get("/api/candidate/profile", headers=fresh).status_code == 200


def test_candidate_email_change_needs_the_current_password(client):
    from app.core.security import create_candidate_email_verification_token

    created = client.post(
        "/api/candidate/auth/register",
        json={"email": "me@example.com", "full_name": "Me", "password": CANDIDATE_PASSWORD},
    ).json()
    session = client.post(
        "/api/candidate/auth/verify-email",
        json={
            "token": create_candidate_email_verification_token(created["candidate"]["id"]),
            "registration_key": created["registration_key"],
        },
    ).json()
    headers = _bearer(session["access_token"])
    for body in ({}, {"current_password": "WrongPassword1"}):
        refused = client.patch("/api/candidate/profile", json={"email": "new@example.com", **body}, headers=headers)
        assert refused.status_code == 400
    # With the cookie transport the fresh refresh token never reaches the page.
    changed = client.patch(
        "/api/candidate/profile/password",
        json={"current_password": CANDIDATE_PASSWORD, "new_password": "AnotherPass123"},
        headers={**headers, "X-Refresh-Token-Transport": "cookie"},
    )
    assert changed.status_code == 200
    assert changed.json()["refresh_token"] is None
    assert "yl_candidate_refresh=" in changed.headers["set-cookie"]
    client.cookies.clear()


# ---------------------------------------------------------------------------
# HR panel
# ---------------------------------------------------------------------------


def test_hr_email_change_cannot_squat_an_address(client, user, monkeypatch):
    from app.services import auth as auth_service

    started = client.patch(
        "/api/auth/me",
        json={"email": "victim@company.com", "current_password": "StrongPassword123"},
        headers=user["headers"],
    )
    assert started.status_code == 200
    # Without the code the account keeps its email, so the victim's Google
    # sign-in creates their own new account instead of entering this one.
    _google(monkeypatch, auth_service, "victim@company.com")
    victim = client.post("/api/auth/google", json={"code": "c"})
    assert victim.status_code == 200
    me = client.get("/api/auth/me", headers=_bearer(victim.json()["access_token"])).json()
    assert me["id"] != user["id"]
    # And the code mailed to the victim cannot be used by the requester any more.
    code = EMAIL_CHANGE_CODES[-1][1]
    taken = client.post("/api/auth/me/email/confirm", json={"code": code}, headers=user["headers"])
    assert taken.status_code == 400


def test_unverified_hr_account_is_cleared_on_owners_google_sign_in(client, monkeypatch, db_session):
    from app.services import auth as auth_service

    legacy = User(
        email="legacy@company.com",
        full_name="Stranger",
        hashed_password=hash_password("StrangerPass123"),
        is_active=True,
        is_email_verified=False,
    )
    db_session.add(legacy)
    db_session.commit()
    db_session.add(
        UserAIProviderConfig(user_id=legacy.id, provider="openai", model_id="gpt-x", api_key_encrypted="x", api_key_last4="abcd")
    )
    db_session.commit()
    stranger = client.post("/api/auth/login", json={"email": "legacy@company.com", "password": "StrangerPass123"})

    _google(monkeypatch, auth_service, "legacy@company.com", google_id="google-legacy")
    owner = client.post("/api/auth/google", json={"code": "c"})
    assert owner.status_code == 200

    assert client.post(
        "/api/auth/login", json={"email": "legacy@company.com", "password": "StrangerPass123"}
    ).status_code == 401
    if stranger.status_code == 200 and stranger.json().get("access_token"):
        assert client.get("/api/auth/me", headers=_bearer(stranger.json()["access_token"])).status_code == 401
    db_session.expire_all()
    assert db_session.query(UserAIProviderConfig).filter_by(user_id=legacy.id).count() == 0
    assert db_session.get(User, legacy.id).is_email_verified is True


@pytest.mark.parametrize("bad", ["12345", "abcdef", "1234567"])
def test_confirm_code_shape_is_validated(client, user, bad):
    response = client.post("/api/auth/me/email/confirm", json={"code": bad}, headers=user["headers"])
    assert response.status_code == 422
