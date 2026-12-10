"""Brute-force guard on password sign-in (app.services.login_throttle).

Defaults: 5 wrong passwords per email and 30 per IP within 15 minutes; a
locked request answers 429 with Retry-After before any password is checked.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.core.config import settings
from app.core.rate_limit import SlidingWindowLimiter
from app.services import login_throttle
from tests.conftest import TEST_USER_EMAIL, TEST_USER_PASSWORD

HR_LOGIN = "/api/auth/login"
CANDIDATE_LOGIN = "/api/candidate/auth/login"
MAX_ACCOUNT = settings.LOGIN_MAX_FAILURES_PER_ACCOUNT


def _hr_login(client, email=TEST_USER_EMAIL, password=TEST_USER_PASSWORD):
    return client.post(HR_LOGIN, json={"email": email, "password": password})


def _candidate_login(client, email, password):
    return client.post(CANDIDATE_LOGIN, json={"email": email, "password": password})


def _fail(login, times, email):
    for _ in range(times):
        assert login(email=email, password="wrong-password-123").status_code == 401


class TestHrLogin:
    def test_locks_email_after_repeated_wrong_passwords(self, client, user_factory):
        user_factory()
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT, TEST_USER_EMAIL)

        locked = _hr_login(client)  # even the right password is refused now
        assert locked.status_code == 429
        assert int(locked.headers["Retry-After"]) >= 1
        assert "Too many failed sign-in attempts" in locked.json()["detail"]

    def test_lock_is_checked_before_the_password(self, client, user_factory):
        user_factory()
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT, TEST_USER_EMAIL)
        with patch("app.services.auth.verify_password") as verify:
            assert _hr_login(client).status_code == 429
        verify.assert_not_called()

    def test_unknown_email_is_locked_the_same_way(self, client):
        """No account enumeration: a missing account locks exactly like a real one."""
        ghost = "ghost@example.com"
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT, ghost)
        assert _hr_login(client, email=ghost, password="anything-123").status_code == 429

    def test_email_is_matched_case_insensitively(self, client, user_factory):
        user_factory()
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT, TEST_USER_EMAIL.upper())
        assert _hr_login(client).status_code == 429

    def test_success_clears_the_account_window(self, client, user_factory):
        user_factory()
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT - 1, TEST_USER_EMAIL)
        assert _hr_login(client).status_code == 200
        # A fresh budget: the earlier failures no longer count.
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT - 1, TEST_USER_EMAIL)
        assert _hr_login(client).status_code == 200

    def test_other_accounts_are_not_affected(self, client, user_factory):
        user_factory()
        user_factory(email="other@example.com")
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT, TEST_USER_EMAIL)
        assert _hr_login(client, email="other@example.com").status_code == 200

    def test_ip_is_locked_after_spraying_many_emails(self, client, user_factory, monkeypatch):
        user_factory()
        monkeypatch.setitem(
            login_throttle._scopes,
            login_throttle.HR,
            login_throttle._ScopeLimiters(
                account=SlidingWindowLimiter(100, 900),
                ip=SlidingWindowLimiter(3, 900),
            ),
        )
        for i in range(3):
            _hr_login(client, email=f"victim{i}@example.com", password="Password-123")
        # The address is locked for every email, the real one included.
        assert _hr_login(client).status_code == 429

    def test_email_never_stored_in_clear(self, client, monkeypatch):
        limiter = SlidingWindowLimiter(5, 900)
        monkeypatch.setitem(
            login_throttle._scopes,
            login_throttle.HR,
            login_throttle._ScopeLimiters(account=limiter, ip=SlidingWindowLimiter(30, 900)),
        )
        _hr_login(client, email="secret.person@example.com", password="wrong-pass-1")
        keys = list(limiter._memory._events)
        assert keys and all("secret" not in key and "@" not in key for key in keys)


class TestCandidateLogin:
    EMAIL = "candidate.lock@example.com"
    PASSWORD = "CandidatePass1"

    @pytest.fixture
    def candidate(self, client):
        response = client.post(
            "/api/candidate/auth/register",
            json={"email": self.EMAIL, "full_name": "Jane Candidate", "password": self.PASSWORD},
        )
        assert response.status_code == 201

    def test_locks_after_repeated_wrong_passwords(self, client, candidate):
        _fail(lambda **kw: _candidate_login(client, **kw), MAX_ACCOUNT, self.EMAIL)
        locked = _candidate_login(client, self.EMAIL, self.PASSWORD)
        assert locked.status_code == 429
        assert int(locked.headers["Retry-After"]) >= 1

    def test_hr_and_candidate_windows_are_separate(self, client, candidate):
        _fail(lambda **kw: _hr_login(client, **kw), MAX_ACCOUNT, self.EMAIL)
        assert _candidate_login(client, self.EMAIL, self.PASSWORD).status_code == 200
