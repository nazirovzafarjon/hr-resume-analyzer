"""Forgot-password requests are paced and never reveal whether an account exists.

Security audit 2026-12-13: without a limit anyone could mail-bomb an address
through ``/forgot-password``, and the reset email was sent inside the request,
so a registered address answered noticeably slower than an unknown one.
"""

import pytest

from app.services import reset_request_throttle

HR_URL = "/api/auth/forgot-password"
CANDIDATE_URL = "/api/candidate/auth/forgot-password"


@pytest.mark.parametrize("url", [HR_URL, CANDIDATE_URL])
@pytest.mark.parametrize("email", ["someone@example.com", "nobody-registered@example.com"])
def test_one_address_is_paced_whether_or_not_it_exists(client, url, email):
    for _ in range(reset_request_throttle.RESET_REQUESTS_PER_ADDRESS):
        assert client.post(url, json={"email": email}).status_code == 200
    throttled = client.post(url, json={"email": email})
    assert throttled.status_code == 429
    assert int(throttled.headers["Retry-After"]) > 0
    # Another address from the same client is still served.
    assert client.post(url, json={"email": "other@example.com"}).status_code == 200


@pytest.mark.parametrize("url", [HR_URL, CANDIDATE_URL])
def test_one_client_cannot_spray_many_addresses(client, url):
    for index in range(reset_request_throttle.RESET_REQUESTS_PER_CLIENT):
        assert client.post(url, json={"email": f"user{index}@example.com"}).status_code == 200
    assert client.post(url, json={"email": "one-more@example.com"}).status_code == 429


def test_hr_and_candidate_windows_are_separate(client):
    for _ in range(reset_request_throttle.RESET_REQUESTS_PER_ADDRESS):
        client.post(HR_URL, json={"email": "both@example.com"})
    assert client.post(HR_URL, json={"email": "both@example.com"}).status_code == 429
    assert client.post(CANDIDATE_URL, json={"email": "both@example.com"}).status_code == 200


def test_hr_reset_email_is_delivered_after_the_response(client, user, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        "app.services.auth.send_reset_password_email",
        lambda email, token: calls.append(email) or True,
    )
    assert client.post(HR_URL, json={"email": user["email"]}).status_code == 200
    assert client.post(HR_URL, json={"email": "nobody@example.com"}).status_code == 200
    # The TestClient runs background tasks before returning: one email, to the real account.
    assert calls == [user["email"]]
