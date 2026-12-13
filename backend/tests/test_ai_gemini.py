"""Gemini requests leave room for thinking, and cut-off replies are reported.

Gemini thinking tokens count against ``maxOutputTokens``: with a 1000-token
budget gemini-3.5-flash spent ~950 tokens thinking and the vacancy JSON was
cut off inside ``"description"``. These tests pin the payload that prevents
that and the ``finishReason`` handling that explains it when it happens.
"""

import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.ai.application_analyzer import _ANALYSIS_MAX_TOKENS, analyze_application
from app.services.ai.errors import AIEmptyResponseError, AIInvalidResponseError
from app.services.ai.job_analyzer import analyze_vacancy
from app.services.ai.transport import (
    _DEFAULT_MAX_TOKENS,
    _GEMINI_THINKING_HEADROOM,
    _build_payload,
    _parse_response,
)
from tests.test_ai_rate_limit import (
    AI_ANALYSIS_RESPONSE,
    VACANCY_CONTENT,
    _FakeResponse,
    _make_cfg,
    _run,
)
from tests.test_auto_analyze_filters import ANALYSIS

MODEL = "gemini-3.5-flash"

#: The reply from the incident: thinking used the budget, the JSON stops early.
TRUNCATED_TEXT = (
    '{\n  "company_name": "Halinda",\n  "position": "Senior Machine Learning '
    'Engineer",\n  "description": "We are seeking an experienced Senior Machine Learning'
)


def _gemini_reply(*parts: dict, finish_reason: str | None = "STOP", usage: dict | None = None) -> _FakeResponse:
    candidate: dict = {"content": {"role": "model", "parts": list(parts)}}
    if finish_reason is not None:
        candidate["finishReason"] = finish_reason
    body: dict = {"candidates": [candidate]}
    if usage is not None:
        body["usageMetadata"] = usage
    return _FakeResponse(json_data=body)


def _client(*replies: _FakeResponse) -> MagicMock:
    client = MagicMock()
    client.post = AsyncMock(side_effect=list(replies))
    return client


def _cfg(model: str = MODEL) -> dict:
    return _make_cfg(provider="gemini", model=model)


def _vacancy(client, model: str = MODEL):
    with patch("app.services.ai.job_analyzer._get_client", return_value=client):
        return _run(analyze_vacancy(VACANCY_CONTENT, cfg=_cfg(model)))


def _application(client, model: str = MODEL):
    with patch("app.services.ai.application_analyzer._get_client", return_value=client):
        return _run(
            analyze_application(
                job_requirements="Python developer",
                form_answers="Name: Ann",
                resume_text="Python, FastAPI",
                cfg=_cfg(model),
            )
        )


def _sent_payload(client) -> dict:
    return client.post.await_args.kwargs["json"]


class TestGeminiPayload:
    def test_answer_budget_gets_thinking_headroom(self):
        config = _build_payload(_cfg(), "Prompt", system_prompt="Sys", max_tokens=1000)["generationConfig"]

        assert config["maxOutputTokens"] == 1000 + _GEMINI_THINKING_HEADROOM
        assert config["responseMimeType"] == "application/json"
        assert config["temperature"] == 0.1

    @pytest.mark.parametrize(
        "model",
        [
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
            "gemini-3.1-pro-preview",
            "gemini-3.8-flash",
            "models/gemini-3.6-flash",
        ],
    )
    def test_gemini_3_models_think_at_a_low_level(self, model):
        config = _build_payload(_cfg(model), "Prompt", system_prompt="Sys")["generationConfig"]

        assert config["thinkingConfig"] == {"thinkingLevel": "low"}

    @pytest.mark.parametrize(
        "model",
        [
            # Gemma rejects any thinkingConfig with a 400.
            "gemma-4-31b-it",
            # Older and unknown models may reject thinkingLevel: headroom only.
            "gemini-2.5-flash",
            "gemini-flash-latest",
            "gemini-4-neon",
            "gemini-30-flash",
        ],
    )
    def test_other_models_get_no_thinking_config(self, model):
        config = _build_payload(_cfg(model), "Prompt", system_prompt="Sys", max_tokens=500)["generationConfig"]

        assert "thinkingConfig" not in config
        assert config["maxOutputTokens"] == 500 + _GEMINI_THINKING_HEADROOM

    @pytest.mark.parametrize("provider", ["openrouter", "groq", "openai", "anthropic"])
    def test_other_providers_keep_their_budget(self, provider):
        payload = _build_payload(_make_cfg(provider=provider), "Prompt", system_prompt="Sys", max_tokens=700)

        assert payload["max_tokens"] == 700

    def test_vacancy_analysis_sends_the_thinking_settings(self):
        client = _client(_gemini_reply({"text": json.dumps(AI_ANALYSIS_RESPONSE)}))

        result = _vacancy(client)

        assert result.company_name == "Acme Corp"
        config = _sent_payload(client)["generationConfig"]
        assert config["maxOutputTokens"] == _DEFAULT_MAX_TOKENS + _GEMINI_THINKING_HEADROOM
        assert config["thinkingConfig"] == {"thinkingLevel": "low"}

    def test_application_analysis_sends_the_thinking_settings(self):
        client = _client(_gemini_reply({"text": json.dumps(ANALYSIS)}))

        result = _application(client)

        assert result.match_percentage == ANALYSIS["match_percentage"]
        assert result.model == MODEL
        config = _sent_payload(client)["generationConfig"]
        assert config["maxOutputTokens"] == _ANALYSIS_MAX_TOKENS + _GEMINI_THINKING_HEADROOM
        assert config["thinkingConfig"] == {"thinkingLevel": "low"}


class TestGeminiReplyParsing:
    def test_thought_parts_are_not_the_answer(self):
        # Gemma sends its thinking first, as a "thought" part.
        reply = _gemini_reply(
            {"text": "* Task: extract the vacancy fields...", "thought": True},
            {"text": '{"ok": true}', "thoughtSignature": "abc"},
        )

        assert _parse_response(reply, _cfg("gemma-4-31b-it")) == '{"ok": true}'

    def test_split_text_parts_are_joined(self):
        reply = _gemini_reply({"text": '{"ok": '}, {"text": "true}"})

        assert _parse_response(reply, _cfg()) == '{"ok": true}'

    def test_a_complete_reply_logs_no_warning(self, caplog):
        reply = _gemini_reply({"text": '{"ok": true}'})

        with caplog.at_level(logging.WARNING, logger="app.services.ai.job_analyzer"):
            _parse_response(reply, _cfg())

        assert caplog.text == ""

    def test_truncated_vacancy_reply_is_logged_with_finish_reason(self, caplog):
        client = _client(
            _gemini_reply(
                {"text": TRUNCATED_TEXT, "thoughtSignature": "abc"},
                finish_reason="MAX_TOKENS",
                usage={"promptTokenCount": 695, "candidatesTokenCount": 39, "thoughtsTokenCount": 957},
            ),
            _gemini_reply({"text": json.dumps(AI_ANALYSIS_RESPONSE)}),
        )

        with caplog.at_level(logging.WARNING), pytest.raises(AIInvalidResponseError) as exc:
            _vacancy(client)

        assert not isinstance(exc.value, AIEmptyResponseError)
        assert client.post.await_count == 1  # a cut-off answer is not retried
        assert "cut off at maxOutputTokens (finishReason=MAX_TOKENS)" in caplog.text
        assert f"model={MODEL}" in caplog.text
        assert "thoughts_tokens=957 answer_tokens=39" in caplog.text
        assert "not valid JSON" in caplog.text

    def test_truncated_application_reply_is_logged_with_finish_reason(self, caplog):
        client = _client(_gemini_reply({"text": '{"match_percentage": 80, "summ'}, finish_reason="MAX_TOKENS"))

        with caplog.at_level(logging.WARNING), pytest.raises(AIInvalidResponseError):
            _application(client)

        assert "finishReason=MAX_TOKENS" in caplog.text

    def test_budget_spent_on_thinking_alone_is_not_retried_as_empty(self, caplog):
        client = _client(
            _gemini_reply({"text": "thinking...", "thought": True}, finish_reason="MAX_TOKENS"),
            _gemini_reply({"text": json.dumps(AI_ANALYSIS_RESPONSE)}),
        )

        with caplog.at_level(logging.WARNING), pytest.raises(AIInvalidResponseError) as exc:
            _vacancy(client)

        assert not isinstance(exc.value, AIEmptyResponseError)
        assert client.post.await_count == 1
        assert "answer_chars=0" in caplog.text

    def test_blocked_reply_logs_the_finish_reason(self, caplog):
        reply = _FakeResponse(json_data={"candidates": [{"finishReason": "SAFETY"}]})

        with caplog.at_level(logging.WARNING), pytest.raises(AIInvalidResponseError):
            _parse_response(reply, _cfg())

        assert "finishReason=SAFETY" in caplog.text

    def test_empty_answer_is_still_retried_once(self):
        client = _client(
            _gemini_reply({"text": "  "}),
            _gemini_reply({"text": json.dumps(AI_ANALYSIS_RESPONSE)}),
        )

        assert _vacancy(client).company_name == "Acme Corp"
        assert client.post.await_count == 2

    @pytest.mark.parametrize(
        "body",
        [
            {"candidates": []},
            {"candidates": ["not a candidate"]},
            {"candidates": [{"content": {"parts": ["not a part"]}}]},
            ["not", "an", "object"],
        ],
    )
    def test_malformed_replies_are_invalid(self, body):
        with pytest.raises(AIInvalidResponseError):
            _parse_response(_FakeResponse(json_data=body), _cfg())
