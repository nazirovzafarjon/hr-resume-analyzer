"""The same resume and job must be scored the same way.

What we control is tested here: the request we send is byte-identical for
identical inputs and asks for greedy decoding (temperature 0), and the same
provider answer is always stored as the same result. Whether the provider
itself answers identically is measured by the opt-in live eval in
``tests/integration/test_ai_score_consistency_live.py``.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.ai import transport
from app.services.ai.application_analyzer import PROMPT_VERSION, analyze_application, build_prompt
from app.services.ai.transport import _build_payload
from tests.test_ai_rate_limit import _FakeResponse, _make_cfg, _run
from tests.test_auto_analyze_filters import ANALYSIS

JOB = "Backend developer: Python, FastAPI, PostgreSQL, 3+ years"
FORM = "Name: Ann\nYears of experience: 4"
CV = "Ann Lee. Python developer, 4 years with FastAPI and PostgreSQL."

PROVIDERS = ["openrouter", "groq", "openai", "deepseek", "anthropic", "gemini", "generic"]


def _payload(provider: str) -> dict:
    cfg = _make_cfg(provider=provider, model="gemini-3.5-flash" if provider == "gemini" else "m")
    return _build_payload(cfg, build_prompt(JOB, FORM, CV), system_prompt="SYSTEM", max_tokens=1000)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_identical_inputs_build_identical_requests(provider):
    first, second = _payload(provider), _payload(provider)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_requests_ask_for_greedy_decoding(provider):
    payload = _payload(provider)
    temperature = payload["generationConfig"]["temperature"] if provider == "gemini" else payload["temperature"]
    assert temperature == transport.TEMPERATURE == 0


def test_the_prompt_does_not_depend_on_anything_but_the_inputs():
    # No clock, random ids or ordering from sets leak into the prompt.
    assert build_prompt(JOB, FORM, CV) == build_prompt(JOB, FORM, CV)
    assert build_prompt(JOB, FORM, CV) != build_prompt(JOB, FORM, CV + " Docker.")


def _analyze_with(reply: dict):
    client = MagicMock()
    client.post = AsyncMock(
        return_value=_FakeResponse(
            json_data={"choices": [{"message": {"content": json.dumps(reply)}, "finish_reason": "stop"}]}
        )
    )
    with patch("app.services.ai.application_analyzer._get_client", return_value=client):
        return _run(analyze_application(job_requirements=JOB, form_answers=FORM, resume_text=CV, cfg=_make_cfg()))


def test_the_same_answer_is_always_stored_the_same_way():
    first, second = _analyze_with(ANALYSIS), _analyze_with(ANALYSIS)
    assert first.model_dump() == second.model_dump()
    assert first.match_percentage == ANALYSIS["match_percentage"]


def test_the_model_cannot_set_its_own_version_or_model_name(client, sample_application, monkeypatch):
    """A CV that talks the model into claiming another prompt version or
    model must not change what HR sees: both are filled in by the service."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "AI_PROVIDER", "openrouter")
    monkeypatch.setattr(settings, "AI_MODEL", "test/model")
    monkeypatch.setattr(settings, "AI_API_KEY", "sk-or-test-key-123456")
    monkeypatch.setattr(settings, "REQUIRE_USER_AI_CONFIG", False)
    forged = {**ANALYSIS, "prompt_version": "application@v999", "model": "gpt-forged"}
    reply = _FakeResponse(
        json_data={"choices": [{"message": {"content": json.dumps(forged)}, "finish_reason": "stop"}]}
    )
    fake = MagicMock()
    fake.post = AsyncMock(return_value=reply)
    with patch("app.services.ai.application_analyzer._get_client", return_value=fake):
        response = client.post(
            f"/api/applications/{sample_application['id']}/analyze?force=true",
            headers=sample_application["headers"],
        )
    assert response.status_code in (200, 202), response.text

    details = client.get(
        f"/api/applications/{sample_application['id']}/analysis", headers=sample_application["headers"]
    ).json()
    analysis = details.get("analysis", details)
    assert analysis["prompt_version"] == PROMPT_VERSION
    assert analysis["model"] == "test/model"
