"""GET /api/auth/me/ai-usage: the AI limit the CRM shows on every page."""

from datetime import datetime, timezone

import pytest

from app.core.config import settings
from tests.test_ai_daily_limit import _add_runs, _prev_month_dt
from tests.test_ai_provider import _save

URL = "/api/auth/me/ai-usage"


@pytest.fixture(autouse=True)
def free_tier(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 20)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_JOB_LIMIT", 2)


def _usage(client, user):
    response = client.get(URL, headers=user["headers"])
    assert response.status_code == 200, response.text
    return response.json()


def test_a_new_account_on_the_free_tier(client, user):
    body = _usage(client, user)
    assert body["mode"] == "platform"
    assert body["cv_checks"] == {"limit": 20, "used": 0, "remaining": 20}
    assert body["job_analyses"] == {"limit": 2, "used": 0, "remaining": 2}
    assert body["resets_at"] is not None
    assert (body["cv_check_cost"], body["cv_upload_cost"]) == (1, 0.5)


def test_resets_at_the_start_of_next_month(client, user):
    resets_at = datetime.fromisoformat(_usage(client, user)["resets_at"])
    now = datetime.now(timezone.utc)
    assert resets_at > now
    assert (resets_at - now).days <= 31


def test_successful_runs_count_and_an_upload_read_is_half_a_check(client, db_session, user):
    _add_runs(db_session, user["id"], 3)
    _add_runs(db_session, user["id"], 1, kind="cv_parse")
    _add_runs(db_session, user["id"], 1, kind="vacancy")

    body = _usage(client, user)
    assert body["cv_checks"] == {"limit": 20, "used": 3.5, "remaining": 16.5}
    assert body["job_analyses"] == {"limit": 2, "used": 1, "remaining": 1}


def test_failed_runs_last_month_and_own_key_runs_do_not_count(client, db_session, user):
    _add_runs(db_session, user["id"], 2, status="failed")
    _add_runs(db_session, user["id"], 2, when=_prev_month_dt())
    _add_runs(db_session, user["id"], 2, source="custom")

    assert _usage(client, user)["cv_checks"] == {"limit": 20, "used": 0, "remaining": 20}


def test_running_work_lowers_what_is_left_but_is_not_used_yet(client, db_session, user):
    _add_runs(db_session, user["id"], 1, kind="vacancy", status="analyzing")
    _add_runs(db_session, user["id"], 1, kind="cv_parse", status="analyzing")

    body = _usage(client, user)
    assert body["job_analyses"] == {"limit": 2, "used": 0, "remaining": 1}
    assert body["cv_checks"] == {"limit": 20, "used": 0, "remaining": 19.5}


def test_nothing_left_shows_zero(client, db_session, user):
    _add_runs(db_session, user["id"], 20)
    _add_runs(db_session, user["id"], 3, kind="vacancy")

    body = _usage(client, user)
    assert body["cv_checks"]["remaining"] == 0
    assert body["job_analyses"] == {"limit": 2, "used": 3, "remaining": 0}


def test_each_user_sees_only_their_own_usage(client, db_session, user, other_user):
    _add_runs(db_session, other_user["id"], 5)
    _add_runs(db_session, other_user["id"], 2, kind="vacancy")

    body = _usage(client, user)
    assert body["cv_checks"]["used"] == 0 and body["job_analyses"]["used"] == 0


def test_own_key_has_no_limit(client, db_session, user):
    _add_runs(db_session, user["id"], 20)
    _save(client, user["headers"])

    body = _usage(client, user)
    assert body["mode"] == "custom"
    assert body["cv_checks"] is None and body["job_analyses"] is None and body["resets_at"] is None


def test_own_key_required_but_missing(monkeypatch, client, user):
    monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", True)
    assert _usage(client, user)["mode"] == "unavailable"

    _save(client, user["headers"])
    assert _usage(client, user)["mode"] == "custom"


def test_zero_limits_mean_unlimited(monkeypatch, client, db_session, user):
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 0)
    monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_JOB_LIMIT", 0)
    _add_runs(db_session, user["id"], 50)

    body = _usage(client, user)
    assert body["mode"] == "platform"
    assert body["cv_checks"] == {"limit": None, "used": 0, "remaining": None}
    assert body["job_analyses"] == {"limit": None, "used": 0, "remaining": None}
    assert body["resets_at"] is None


def test_needs_a_signed_in_user(client):
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_the_response_has_no_provider_details(client, user):
    _save(client, user["headers"])
    body = _usage(client, user)
    assert set(body) == {"mode", "cv_checks", "job_analyses", "resets_at", "cv_check_cost", "cv_upload_cost"}
