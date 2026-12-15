"""Refresh tokens in an HttpOnly cookie (app.core.refresh_cookie).

A client that sends ``X-Refresh-Token-Transport: cookie`` gets the refresh
token only as an HttpOnly, SameSite=Strict, path-scoped cookie; everyone else
keeps getting it in the JSON body.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_candidate_email_verification_token
from tests.conftest import TEST_USER_EMAIL, TEST_USER_PASSWORD

OPT_IN = {"X-Refresh-Token-Transport": "cookie"}
HR_COOKIE = "yl_refresh"
CANDIDATE_COOKIE = "yl_candidate_refresh"


def _set_cookies(response) -> list[str]:
    return response.headers.get_list("set-cookie")


def _hr_login(client, headers=OPT_IN):
    return client.post(
        "/api/auth/login",
        json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD},
        headers=headers,
    )


class TestHrCookie:
    def test_opted_in_login_moves_token_to_cookie(self, client, user_factory):
        user_factory()
        response = _hr_login(client)
        assert response.status_code == 200
        body = response.json()
        assert body["access_token"]
        assert body["refresh_token"] is None
        (cookie,) = [c for c in _set_cookies(response) if c.startswith(f"{HR_COOKIE}=")]
        assert "HttpOnly" in cookie
        assert "SameSite=Strict" in cookie
        assert "Path=/api/auth" in cookie
        assert "Secure" not in cookie  # plain http here
        assert int(cookie.split("Max-Age=")[1].split(";")[0]) > 6 * 24 * 3600

    def test_without_opt_in_nothing_changes(self, client, user_factory):
        user_factory()
        response = _hr_login(client, headers={})
        assert response.json()["refresh_token"]
        assert not [c for c in _set_cookies(response) if c.startswith(HR_COOKIE)]

    def test_refresh_from_cookie_rotates_it(self, client, user_factory):
        user_factory()
        _hr_login(client)
        first = client.cookies.get(HR_COOKIE)
        assert first

        refreshed = client.post("/api/auth/refresh", json={}, headers=OPT_IN)
        assert refreshed.status_code == 200
        assert refreshed.json()["access_token"]
        assert refreshed.json()["refresh_token"] is None
        second = client.cookies.get(HR_COOKIE)
        assert second and second != first

        # The consumed token cannot be replayed, and a refusal clears the cookie.
        replay = client.post("/api/auth/refresh", json={"refresh_token": first}, headers=OPT_IN)
        assert replay.status_code == 401
        assert any(c.startswith(f"{HR_COOKIE}=;") and "Max-Age=0" in c for c in _set_cookies(replay))

    def test_refresh_without_any_token_is_401(self, client):
        assert client.post("/api/auth/refresh", json={}, headers=OPT_IN).status_code == 401

    def test_logout_revokes_cookie_token_and_clears_it(self, client, user_factory):
        user_factory()
        access = _hr_login(client).json()["access_token"]
        token = client.cookies.get(HR_COOKIE)

        response = client.post(
            "/api/auth/logout", headers={**OPT_IN, "Authorization": f"Bearer {access}"}
        )
        assert response.status_code == 204
        assert any(c.startswith(f"{HR_COOKIE}=;") and "Max-Age=0" in c for c in _set_cookies(response))
        # The refresh token from the cookie was revoked server-side too.
        again = client.post("/api/auth/refresh", json={"refresh_token": token})
        assert again.status_code == 401

    def test_https_sets_secure(self, client, user_factory):
        user_factory()
        # Same app (already started by `client`), reached over https.
        secure_client = TestClient(client.app, base_url="https://testserver")
        response = _hr_login(secure_client)
        (cookie,) = [c for c in _set_cookies(response) if c.startswith(f"{HR_COOKIE}=")]
        assert "Secure" in cookie

    def test_other_endpoints_untouched(self, client, user):
        response = client.get("/api/auth/me", headers={**user["headers"], **OPT_IN})
        assert response.status_code == 200
        assert not _set_cookies(response)


class TestCandidateCookie:
    EMAIL = "cookie.candidate@example.com"
    PASSWORD = "CandidatePass1"

    @pytest.fixture
    def registered(self, client):
        response = client.post(
            "/api/candidate/auth/register",
            json={"email": self.EMAIL, "full_name": "Jane Candidate", "password": self.PASSWORD},
            headers=OPT_IN,
        )
        assert response.status_code == 201
        return response

    def test_register_and_refresh_use_the_candidate_cookie(self, client, registered):
        assert registered.json()["refresh_token"] is None
        (cookie,) = [c for c in _set_cookies(registered) if c.startswith(f"{CANDIDATE_COOKIE}=")]
        assert "Path=/api/candidate/auth" in cookie and "HttpOnly" in cookie
        assert client.cookies.get(HR_COOKIE) is None

        refreshed = client.post("/api/candidate/auth/refresh", json={}, headers=OPT_IN)
        assert refreshed.status_code == 200
        assert refreshed.json()["refresh_token"] is None

    def test_candidate_logout_clears_cookie(self, client, registered):
        # The portal (logout included) needs a confirmed email.
        candidate_id = registered.json()["candidate"]["id"]
        token = create_candidate_email_verification_token(candidate_id)
        key = registered.json()["registration_key"]
        verified = client.post("/api/candidate/auth/verify-email", json={"token": token, "registration_key": key})
        assert verified.status_code == 200
        login = client.post(
            "/api/candidate/auth/login",
            json={"email": self.EMAIL, "password": self.PASSWORD},
            headers=OPT_IN,
        )
        access = login.json()["access_token"]
        response = client.post(
            "/api/candidate/auth/logout",
            headers={**OPT_IN, "Authorization": f"Bearer {access}"},
        )
        assert response.status_code == 204
        assert any(c.startswith(f"{CANDIDATE_COOKIE}=;") for c in _set_cookies(response))
        assert client.post("/api/candidate/auth/refresh", json={}, headers=OPT_IN).status_code == 401
