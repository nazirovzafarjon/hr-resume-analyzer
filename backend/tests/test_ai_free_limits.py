"""Free plan: 100 CV checks + 3 AI job creations a month; own API keys switched off."""

import pytest

from app.core.config import Settings, settings
from app.models.ai_analysis_run import AIAnalysisRun
from app.services.ai import provider as service
from tests.test_ai_daily_limit import _add_runs
from tests.test_ai_provider import SECRET, URL, _row, _save

USAGE_URL = "/api/auth/me/ai-usage"


def test_default_free_limits_are_100_checks_and_3_jobs():
    fresh = Settings(_env_file=None)
    assert fresh.PLATFORM_AI_MONTHLY_CV_LIMIT == 100
    assert fresh.PLATFORM_AI_MONTHLY_JOB_LIMIT == 3


def test_own_provider_is_off_by_default():
    # The field default, not the value: conftest turns the feature on for the suite.
    assert Settings.model_fields["USER_AI_CONFIG_ENABLED"].default is False


class TestOwnProviderDisabled:
    @pytest.fixture(autouse=True)
    def off(self, monkeypatch):
        monkeypatch.setattr(settings, "USER_AI_CONFIG_ENABLED", False)
        monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)

    def test_saving_a_key_is_refused_by_the_server(self, client, db_session, user):
        response = _save(client, user["headers"])
        assert response.status_code == 403
        assert "not available yet" in response.json()["detail"]
        assert SECRET not in response.text
        assert _row(db_session, user["id"]) is None

    def test_testing_a_key_is_refused_too(self, client, user):
        response = client.post(
            f"{URL}/test",
            json={"provider": "openrouter", "model_id": "m/x", "api_key": SECRET},
            headers=user["headers"],
        )
        assert response.status_code == 403

    def test_status_tells_the_ui_the_feature_is_off(self, client, user):
        body = client.get(URL, headers=user["headers"]).json()
        assert body["user_config_enabled"] is False
        assert body["source"] == "default"

    def test_a_key_saved_earlier_is_ignored_and_the_limits_apply(self, monkeypatch, client, db_session, user):
        monkeypatch.setattr(settings, "USER_AI_CONFIG_ENABLED", True)
        assert _save(client, user["headers"]).status_code == 200
        monkeypatch.setattr(settings, "USER_AI_CONFIG_ENABLED", False)

        assert service.resolve_for_user(db_session, user["id"])["source"] == "default"
        usage = client.get(USAGE_URL, headers=user["headers"]).json()
        assert usage["mode"] == "platform"
        assert usage["cv_checks"]["limit"] == settings.PLATFORM_AI_MONTHLY_CV_LIMIT
        assert client.get(URL, headers=user["headers"]).json()["source"] == "default"

    def test_requiring_own_keys_cannot_lock_everyone_out(self, monkeypatch, db_session, user):
        monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", True)
        assert service.resolve_for_user(db_session, user["id"])["source"] == "default"

    def test_a_saved_key_can_still_be_removed(self, monkeypatch, client, db_session, user):
        monkeypatch.setattr(settings, "USER_AI_CONFIG_ENABLED", True)
        _save(client, user["headers"])
        monkeypatch.setattr(settings, "USER_AI_CONFIG_ENABLED", False)
        assert client.delete(URL, headers=user["headers"]).status_code == 200
        assert _row(db_session, user["id"]) is None

    def test_limits_hold_without_a_key_escape_hatch(self, monkeypatch, client, db_session, user):
        monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_CV_LIMIT", 100)
        monkeypatch.setattr(settings, "PLATFORM_AI_MONTHLY_JOB_LIMIT", 3)
        _add_runs(db_session, user["id"], 100)
        _add_runs(db_session, user["id"], 3, kind="vacancy")
        cfg = service.resolve_for_user(db_session, user["id"])
        assert service.remaining_cv_checks(db_session, user["id"], cfg) == 0
        assert service.remaining_job_analyses(db_session, user["id"], cfg) == 0
        # Deleting the history is not possible through the API, and the rows
        # outlive their job/application.
        assert db_session.query(AIAnalysisRun).filter_by(owner_id=user["id"]).count() == 103
