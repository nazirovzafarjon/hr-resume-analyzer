"""Per-client limit on public application submissions.

Apply links are public, and the duplicate guard is per email, so the limit is
what stops a script from filling the disk with CVs and flooding the HR owner
with new-application notifications (OWASP API4, unrestricted resource use).
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.rate_limit import hashed_key
from app.routers import public as public_router
from tests.test_application_forms import create_job_with_form, submit_application

LIMIT = public_router.PUBLIC_SUBMITS_PER_CLIENT


def _form(client, headers):
    job = create_job_with_form(client, headers)
    form = job["application_form"]
    return form["public_token"], form["fields"]


def _apply(client, token, fields, n: int):
    values = {fields[0]["id"]: f"Candidate {n}", fields[1]["id"]: f"c{n}@example.com"}
    files = {fields[2]["id"]: ("cv.pdf", b"%PDF-1.4 test", "application/pdf")}
    return submit_application(client, token, values, files=files)


def _applications(client, headers):
    response = client.get("/api/applications", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_over_the_limit_gets_429_and_stores_nothing(client, user):
    token, fields = _form(client, user["headers"])
    for n in range(LIMIT):
        assert _apply(client, token, fields, n).status_code == 201

    resumes = Path(settings.UPLOAD_DIR) / "resumes"
    stored_before = set(resumes.iterdir())
    refused = _apply(client, token, fields, LIMIT)

    assert refused.status_code == 429
    assert refused.json()["detail"] == public_router._TOO_MANY_SUBMISSIONS
    retry_after = int(refused.headers["Retry-After"])
    assert 1 <= retry_after <= public_router.PUBLIC_SUBMIT_WINDOW_SECONDS
    assert len(_applications(client, user["headers"])) == LIMIT
    assert set(resumes.iterdir()) == stored_before


def test_limit_spans_every_form_of_the_client(client, user):
    """The budget is per client, not per link: hopping jobs does not reset it."""
    first_token, first_fields = _form(client, user["headers"])
    second_token, second_fields = _form(client, user["headers"])
    for n in range(LIMIT):
        assert _apply(client, first_token, first_fields, n).status_code == 201

    assert _apply(client, second_token, second_fields, 99).status_code == 429


def test_malformed_attempts_count_too(client, user):
    """Checked before the body is parsed, so junk floods are limited as well."""
    token, fields = _form(client, user["headers"])
    for _ in range(LIMIT):
        bad = submit_application(client, token, {"not-a-field": "x"})
        assert bad.status_code == 422

    assert _apply(client, token, fields, 1).status_code == 429


def test_unknown_link_does_not_spend_the_budget(client, user):
    token, fields = _form(client, user["headers"])
    for _ in range(LIMIT + 5):
        missing = submit_application(client, "no-such-token-0000000000000000", {})
        assert missing.status_code == 404

    assert _apply(client, token, fields, 1).status_code == 201


def _request(host: str | None):
    return SimpleNamespace(client=SimpleNamespace(host=host) if host else None)


def test_clients_are_counted_apart_and_keys_are_hashed(monkeypatch):
    seen: list[str] = []
    original = public_router._submit_limiter.check

    def spy(key: str) -> bool:
        seen.append(key)
        return original(key)

    monkeypatch.setattr(public_router._submit_limiter, "check", spy)

    for _ in range(LIMIT):
        public_router._check_submit_pace(_request("203.0.113.7"))
    with pytest.raises(HTTPException) as exc:
        public_router._check_submit_pace(_request("203.0.113.7"))
    assert exc.value.status_code == 429

    # Another address still has its whole budget.
    public_router._check_submit_pace(_request("198.51.100.20"))

    assert "203.0.113.7" not in "".join(seen)
    assert seen[0] == hashed_key("203.0.113.7")
    assert seen[-1] == hashed_key("198.51.100.20")


def test_request_without_client_address_is_still_limited():
    for _ in range(LIMIT):
        public_router._check_submit_pace(_request(None))
    with pytest.raises(HTTPException) as exc:
        public_router._check_submit_pace(_request(None))
    assert exc.value.status_code == 429
