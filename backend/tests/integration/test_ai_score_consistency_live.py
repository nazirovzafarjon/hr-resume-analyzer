"""Opt-in live eval: does the real provider score the same CV the same way?

Costs real tokens, so it never runs by default (not even with the other
integration tests). Run it before switching the platform model or after a
PROMPT_VERSION bump:

    AI_EVAL_PROVIDER=openrouter AI_EVAL_MODEL=<model id> AI_EVAL_API_KEY=<key> \\
    python -m pytest tests/integration/test_ai_score_consistency_live.py -s

Each case is analysed AI_EVAL_RUNS times (default 3); the spread of the
match score must stay within AI_EVAL_MAX_SPREAD points (default 5). The
weak and strong cases must also stay ordered, so a model that cannot tell a
fitting CV from an unrelated one fails even when it is consistent.
"""

from __future__ import annotations

import asyncio
import os

import pytest

from app.core.config import AI_PROVIDER_BASE_URLS, settings
from app.services.ai import transport
from app.services.ai.application_analyzer import analyze_application

PROVIDER = os.environ.get("AI_EVAL_PROVIDER", "")
MODEL = os.environ.get("AI_EVAL_MODEL", "")
API_KEY = os.environ.get("AI_EVAL_API_KEY", "")
RUNS = int(os.environ.get("AI_EVAL_RUNS", "3"))
MAX_SPREAD = float(os.environ.get("AI_EVAL_MAX_SPREAD", "5"))

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (PROVIDER and MODEL and API_KEY),
        reason="live AI eval: set AI_EVAL_PROVIDER, AI_EVAL_MODEL and AI_EVAL_API_KEY",
    ),
]

JOB = (
    "Position: Backend Developer\n"
    "Required skills: Python, FastAPI, PostgreSQL, Docker\n"
    "Required experience: 3+ years building REST APIs"
)
CASES = {
    "strong": (
        "Name: Aziz Karimov\nYears of experience: 5",
        "Backend developer, 5 years. Python, FastAPI, PostgreSQL, Docker, Redis. "
        "Built and ran REST APIs for a payments company; led a migration to FastAPI.",
    ),
    "weak": (
        "Name: Dilnoza Rahimova\nYears of experience: 1",
        "Graphic designer, 1 year. Figma, Photoshop, Illustrator. Brand identities and posters.",
    ),
}


def _cfg() -> dict:
    """The platform config (timeouts, retries) with the eval provider swapped in."""
    return {
        **settings.ai_provider_config(),
        "provider": PROVIDER,
        "model": MODEL,
        "api_key": API_KEY,
        "base_url": os.environ.get("AI_EVAL_BASE_URL") or AI_PROVIDER_BASE_URLS.get(PROVIDER, ""),
        "source": "eval",
    }


async def _scores(form: str, cv: str) -> list[float]:
    cfg = _cfg()
    results = []
    for _ in range(RUNS):
        analysis = await analyze_application(job_requirements=JOB, form_answers=form, resume_text=cv, cfg=cfg)
        results.append(float(analysis.match_percentage))
    await transport.close_ai_client()
    return results


def test_live_scores_are_consistent_and_ordered():
    scores = {name: asyncio.run(_scores(*case)) for name, case in CASES.items()}
    print(f"\nlive eval {PROVIDER}/{MODEL}: {scores}")
    for name, values in scores.items():
        spread = max(values) - min(values)
        assert spread <= MAX_SPREAD, f"{name}: scores {values} spread {spread} > {MAX_SPREAD}"
    assert min(scores["strong"]) > max(scores["weak"]), f"strong CV not ranked above weak: {scores}"
