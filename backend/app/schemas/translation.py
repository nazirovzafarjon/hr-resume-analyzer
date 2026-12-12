"""Pydantic schemas for dynamic AI analysis translation.

These schemas model presentation-layer translations of candidate/application
analysis results. The database is never mutated by these operations.
"""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Largest payload accepted, as compact JSON characters. A real analysis is a
#: few thousand; the cap keeps the endpoint from being a general translator.
MAX_TRANSLATION_PAYLOAD_CHARS = 30_000


class TranslateAnalysisRequest(BaseModel):
    """Request payload for POST /api/translations/translate-analysis."""

    #: Only the CRM's own languages: the value goes into the AI prompt.
    target_language: Literal["uz", "kiril", "ru", "en"] = Field(
        description="Target language code: 'uz', 'kiril', 'ru' or 'en'."
    )
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured analysis details to translate (summary, strengths, weaknesses, etc.).",
    )

    model_config = ConfigDict(extra="ignore")

    @field_validator("target_language", mode="before")
    @classmethod
    def _normalize_language(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("payload")
    @classmethod
    def _limit_payload_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        size = len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
        if size > MAX_TRANSLATION_PAYLOAD_CHARS:
            raise ValueError(
                f"payload is too large to translate (at most {MAX_TRANSLATION_PAYLOAD_CHARS} characters)"
            )
        return value


class TranslateAnalysisResponse(BaseModel):
    """Response returned by POST /api/translations/translate-analysis."""

    target_language: str
    translated_payload: dict[str, Any]
    cached: bool = False

    model_config = ConfigDict(extra="ignore")
