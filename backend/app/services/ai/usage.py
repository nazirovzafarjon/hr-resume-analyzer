"""Tokens and cost of AI provider replies, collected per attempt.

Every billed reply passes through :func:`record_reply` (called by the
transport for each successful HTTP response, so an empty answer that is
retried counts twice, as the provider bills it). The figures land in the
:class:`AIUsage` of the innermost :func:`measure_usage` block; outside such a
block nothing is collected.

The collector is a mutable object held in a context variable, so it works
across ``await`` and through ``run_in_threadpool`` / ``asyncio.run`` (both
copy the context, and the copy still points at the same object).

Cost is the provider's own figure when it reports one (OpenRouter's
``usage.cost``), otherwise tokens times ``AI_MODEL_PRICES``. A model with
neither gets ``cost_usd=None``: an unknown cost is shown as unknown, never
estimated.
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_PER_MILLION = Decimal(1_000_000)
#: Sanity cap for one reply; larger numbers are a malformed payload.
_MAX_TOKENS_PER_REPLY = 10_000_000
_MAX_COST_PER_REPLY = Decimal(1_000)


@dataclass
class AIUsage:
    """What one attempt used. ``None`` means "not reported"."""

    replies: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: Decimal | None = None
    #: Some billed reply had no known cost, so ``cost_usd`` would understate.
    cost_incomplete: bool = False
    prompt_version: str | None = None

    @property
    def total_cost_usd(self) -> Decimal | None:
        """The attempt's cost, or ``None`` when any billed reply's cost is unknown."""
        return None if self.cost_incomplete else self.cost_usd


_current: ContextVar[AIUsage | None] = ContextVar("ai_usage", default=None)


@contextmanager
def measure_usage() -> Iterator[AIUsage]:
    """Collect the usage of every AI reply made inside the block."""
    usage = AIUsage()
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def prompt_version(feature: str, version: str) -> str:
    """``feature@version``, the value stored with a run (max 40 chars)."""
    return f"{feature}@{version}"[:40]


def fingerprint(*texts: str) -> str:
    """Short, stable hash of prompt text; tests pin it to a PROMPT_VERSION."""
    digest = hashlib.sha256("\x00".join(texts).encode("utf-8")).hexdigest()
    return digest[:12]


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or value > _MAX_TOKENS_PER_REPLY:
        return None
    return value


def _add(a: int | None, b: int | None) -> int | None:
    if b is None:
        return a
    return b if a is None else a + b


def extract_tokens(provider: str, data: Any) -> tuple[int | None, int | None, Decimal | None]:
    """``(input_tokens, output_tokens, reported_cost_usd)`` from a reply body."""
    if not isinstance(data, dict):
        return None, None, None
    if provider == "gemini":
        meta = data.get("usageMetadata")
        if not isinstance(meta, dict):
            return None, None, None
        # Thinking tokens are billed as output.
        output = _add(_count(meta.get("candidatesTokenCount")), _count(meta.get("thoughtsTokenCount")))
        return _count(meta.get("promptTokenCount")), output, None

    usage = data.get("usage")
    if not isinstance(usage, dict):
        return None, None, None
    if provider == "anthropic":
        return _count(usage.get("input_tokens")), _count(usage.get("output_tokens")), None

    # OpenAI-compatible (OpenRouter, Groq, OpenAI, DeepSeek, Generic).
    reported: Decimal | None = None
    if provider == "openrouter":
        cost = usage.get("cost")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost):
            value = Decimal(str(cost))
            if Decimal(0) <= value <= _MAX_COST_PER_REPLY:
                reported = value
    return _count(usage.get("prompt_tokens")), _count(usage.get("completion_tokens")), reported


def price_cost(model: str | None, input_tokens: int | None, output_tokens: int | None) -> Decimal | None:
    """Cost from ``AI_MODEL_PRICES``, or ``None`` when the model or a count is unknown."""
    prices = settings.AI_MODEL_PRICES.get(model or "")
    if prices is None or input_tokens is None or output_tokens is None:
        return None
    input_price, output_price = (Decimal(str(p)) for p in prices)
    return (input_tokens * input_price + output_tokens * output_price) / _PER_MILLION


def record_reply(cfg: dict[str, Any], data: Any, *, version: str | None = None) -> None:
    """Add one billed reply to the active :func:`measure_usage` block, if any.

    Never raises: usage accounting must not break an analysis.
    """
    usage = _current.get()
    if usage is None:
        return
    try:
        input_tokens, output_tokens, reported = extract_tokens(cfg.get("provider") or "", data)
        cost = reported if reported is not None else price_cost(cfg.get("model"), input_tokens, output_tokens)
        usage.replies += 1
        usage.input_tokens = _add(usage.input_tokens, input_tokens)
        usage.output_tokens = _add(usage.output_tokens, output_tokens)
        if cost is None:
            usage.cost_incomplete = True
        else:
            usage.cost_usd = cost if usage.cost_usd is None else usage.cost_usd + cost
        if version and usage.prompt_version is None:
            # The attempt's main prompt is the first one sent.
            usage.prompt_version = version
    except Exception:  # noqa: BLE001 -- accounting must never break analysis
        logger.exception("Could not record AI usage")
