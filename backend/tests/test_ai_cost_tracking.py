"""AI token/cost accounting per attempt and the admin usage report."""

import json
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import Settings, settings
from app.services.ai import application_analyzer, cv_parser, job_analyzer, transport
from app.services.ai import usage as ai_usage
from app.services.ai.application_analyzer import analyze_application
from app.services.ai.usage import extract_tokens, fingerprint, measure_usage, price_cost, record_reply
from tests.test_ai_rate_limit import _FakeResponse, _make_cfg, _run
from tests.test_auto_analyze_filters import ANALYSIS


def _openai_reply(content: str, usage: dict | None) -> _FakeResponse:
    body: dict = {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
    if usage is not None:
        body["usage"] = usage
    return _FakeResponse(json_data=body)


# ---------------------------------------------------------------------------
# Reading usage from provider replies
# ---------------------------------------------------------------------------


class TestExtractTokens:
    def test_openrouter_reports_its_own_cost(self):
        data = {"usage": {"prompt_tokens": 1200, "completion_tokens": 300, "cost": 0.00042}}
        assert extract_tokens("openrouter", data) == (1200, 300, Decimal("0.00042"))

    def test_openai_compatible_has_tokens_but_no_cost(self):
        data = {"usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 9.0}}
        # Only OpenRouter's ``cost`` field is trusted as a price.
        assert extract_tokens("groq", data) == (10, 5, None)

    def test_anthropic(self):
        assert extract_tokens("anthropic", {"usage": {"input_tokens": 7, "output_tokens": 3}}) == (7, 3, None)

    def test_gemini_counts_thinking_as_output(self):
        data = {"usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20, "thoughtsTokenCount": 80}}
        assert extract_tokens("gemini", data) == (100, 100, None)

    @pytest.mark.parametrize(
        "data",
        [
            None,
            "oops",
            {},
            {"usage": "x"},
            {"usage": {"prompt_tokens": -1, "completion_tokens": True, "cost": "1"}},
            {"usage": {"prompt_tokens": 10**12, "completion_tokens": 1.5, "cost": float("nan")}},
            {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 5000}},
        ],
    )
    def test_malformed_usage_is_ignored_not_trusted(self, data):
        input_tokens, output_tokens, cost = extract_tokens("openrouter", data)
        assert cost is None
        assert input_tokens in (None, 1) and output_tokens in (None, 1)


class TestPricing:
    def test_price_table(self, monkeypatch):
        monkeypatch.setattr(settings, "AI_MODEL_PRICES", {"m": (0.5, 2.0)})
        assert price_cost("m", 1_000_000, 500_000) == Decimal("1.5")

    def test_unknown_model_or_tokens_has_no_cost(self, monkeypatch):
        monkeypatch.setattr(settings, "AI_MODEL_PRICES", {"m": (0.5, 2.0)})
        assert price_cost("other", 10, 10) is None
        assert price_cost("m", None, 10) is None

    @pytest.mark.parametrize("prices", [{"m": (-1.0, 1.0)}, {"m": (1.0, float("nan"))}, {" ": (1.0, 1.0)}])
    def test_config_rejects_bad_prices(self, prices):
        with pytest.raises(ValueError):
            Settings._non_negative_prices(prices)


class TestRecordReply:
    def test_outside_a_block_nothing_is_collected(self):
        record_reply(_make_cfg(), {"usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    def test_sums_replies_and_keeps_the_first_prompt_version(self):
        cfg = _make_cfg()
        with measure_usage() as usage:
            record_reply(cfg, {"usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.1}}, version="a@v1")
            record_reply(cfg, {"usage": {"prompt_tokens": 5, "completion_tokens": 1, "cost": 0.2}}, version="b@v1")
        assert (usage.replies, usage.input_tokens, usage.output_tokens) == (2, 15, 3)
        assert usage.total_cost_usd == Decimal("0.3")
        assert usage.prompt_version == "a@v1"

    def test_one_unpriced_reply_makes_the_total_unknown(self):
        cfg = _make_cfg(provider="groq")
        with measure_usage() as usage:
            record_reply(cfg, {"usage": {"prompt_tokens": 10, "completion_tokens": 2}})
        assert usage.input_tokens == 10
        assert usage.total_cost_usd is None

    def test_blocks_nest_without_leaking(self):
        cfg = _make_cfg()
        with measure_usage() as outer:
            with measure_usage() as inner:
                record_reply(cfg, {"usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0}})
        assert inner.replies == 1 and outer.replies == 0


def test_every_billed_reply_is_counted_including_an_empty_retry():
    client = MagicMock()
    client.post = AsyncMock(
        side_effect=[
            _openai_reply("{}", {"prompt_tokens": 900, "completion_tokens": 2, "cost": 0.001}),
            _openai_reply(json.dumps(ANALYSIS), {"prompt_tokens": 900, "completion_tokens": 400, "cost": 0.002}),
        ]
    )
    with patch("app.services.ai.application_analyzer._get_client", return_value=client):
        with measure_usage() as usage:
            _run(
                analyze_application(
                    job_requirements="Python developer",
                    form_answers="Name: Ann",
                    resume_text="Python",
                    cfg=_make_cfg(),
                )
            )
    assert (usage.replies, usage.input_tokens, usage.output_tokens) == (2, 1800, 402)
    assert usage.total_cost_usd == Decimal("0.003")
    assert usage.prompt_version == application_analyzer.PROMPT_VERSION


# ---------------------------------------------------------------------------
# Prompt versions are pinned to the prompt text
# ---------------------------------------------------------------------------

_BUMP = "Prompt changed: bump PROMPT_VERSION in {module} and update the fingerprint here."


@pytest.mark.parametrize(
    ("module", "texts", "expected_version", "expected_fingerprint"),
    [
        (
            application_analyzer,
            lambda: (application_analyzer._SYSTEM_PROMPT, application_analyzer.build_prompt("JOB", "FORM", "CV")),
            "application@v2",
            "9a112d91e306",
        ),
        (
            cv_parser,
            lambda: (cv_parser._SYSTEM_PROMPT, cv_parser.build_prompt("CV", date(2026, 1, 1))),
            "cv_parse@v2",
            "b836551b0967",
        ),
        (
            job_analyzer,
            lambda: (
                job_analyzer._SYSTEM_PROMPT,
                job_analyzer._build_prompt("VACANCY", "uz"),
                job_analyzer._TRANSLATION_SYSTEM_PROMPT,
                job_analyzer._TRANSLATION_PROMPT_TEMPLATE,
            ),
            "vacancy@v2",
            "f143190ce5c4",
        ),
    ],
)
def test_prompt_version_is_bumped_with_the_prompt(module, texts, expected_version, expected_fingerprint):
    assert module.PROMPT_VERSION == expected_version, _BUMP.format(module=module.__name__)
    # Generation settings change scores as much as the wording does.
    assert fingerprint(*texts(), f"temperature={transport.TEMPERATURE}") == expected_fingerprint, _BUMP.format(module=module.__name__)


# ---------------------------------------------------------------------------
# Stored on the run and reported to admins
# ---------------------------------------------------------------------------


class TestAdminUsageReport:
    def _analyze(self, client, application, usage_body):
        reply = _openai_reply(json.dumps(ANALYSIS), usage_body)
        fake = MagicMock()
        fake.post = AsyncMock(return_value=reply)
        with patch("app.services.ai.application_analyzer._get_client", return_value=fake):
            response = client.post(
                f"/api/applications/{application['id']}/analyze?force=true", headers=application["headers"]
            )
        assert response.status_code in (200, 202), response.text

    @pytest.fixture(autouse=True)
    def _platform_openrouter(self, monkeypatch):
        monkeypatch.setattr(settings, "AI_PROVIDER", "openrouter")
        monkeypatch.setattr(settings, "AI_MODEL", "test/model")
        monkeypatch.setattr(settings, "AI_API_KEY", "sk-or-SuperSecretKey123456")
        monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)

    def test_run_carries_tokens_cost_and_prompt_version(self, client, admin, sample_application):
        self._analyze(client, sample_application, {"prompt_tokens": 1000, "completion_tokens": 250, "cost": 0.0021})

        run = client.get("/api/admin/ai-analysis/runs", headers=admin["headers"]).json()["items"][0]
        assert run["status"] == "completed"
        assert (run["input_tokens"], run["output_tokens"]) == (1000, 250)
        assert run["cost_usd"] == pytest.approx(0.0021)
        assert run["prompt_version"] == "application@v2"

        report = client.get("/api/admin/ai-analysis/usage?days=7", headers=admin["headers"])
        assert report.status_code == 200
        body = report.json()
        assert body["totals"]["runs"] == 1
        assert body["totals"]["input_tokens"] == 1000
        assert body["totals"]["cost_usd"] == pytest.approx(0.0021)
        assert body["cost_per_1000_cv_usd"] == pytest.approx(2.1)
        assert body["by_kind"][0]["key"] == "application"
        assert body["by_model"][0]["model"] == "test/model"
        assert body["top_owners"][0]["owner_email"] is not None
        assert body["prompt_versions"] == [{"prompt_version": "application@v2", "runs": 1, "avg_score": ANALYSIS["match_percentage"]}]
        assert "SuperSecretKey" not in report.text

    def test_unpriced_runs_are_counted_not_guessed(self, client, admin, sample_application):
        self._analyze(client, sample_application, {"prompt_tokens": 50, "completion_tokens": 5})

        body = client.get("/api/admin/ai-analysis/usage", headers=admin["headers"]).json()
        assert body["totals"]["cost_usd"] is None
        assert body["totals"]["unpriced_runs"] == 1
        assert body["cost_per_1000_cv_usd"] is None

    def test_empty_period(self, client, admin):
        body = client.get("/api/admin/ai-analysis/usage", headers=admin["headers"]).json()
        assert body["totals"]["runs"] == 0 and body["by_kind"] == []

    @pytest.mark.parametrize("days", [0, 366, "x"])
    def test_days_is_bounded(self, client, admin, days):
        response = client.get(f"/api/admin/ai-analysis/usage?days={days}", headers=admin["headers"])
        assert response.status_code == 422

    def test_hr_users_cannot_read_it(self, client, user):
        response = client.get("/api/admin/ai-analysis/usage", headers=user["headers"])
        assert response.status_code in (401, 403)


def test_usage_module_has_no_import_cycle():
    assert ai_usage.AIUsage().total_cost_usd is None
