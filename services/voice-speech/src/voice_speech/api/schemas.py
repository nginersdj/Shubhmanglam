"""Pydantic v2 request and response DTOs for voice-speech API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, field_validator


class SttRequest(BaseModel):
    """Request payload for POST /v1/stt."""

    model_config = ConfigDict(extra="ignore")

    audio_media_id: str
    language_hint: str | None = None
    turn_id: str | None = None
    part_index: int | None = None

    @field_validator("audio_media_id")
    @classmethod
    def _validate_audio_media_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("audio_media_id must not be empty")
        return stripped


class SttData(BaseModel):
    """Data payload for SttEnvelope."""

    model_config = ConfigDict(extra="ignore")

    transcript: str
    detected_language: str | None = None
    audio_duration_sec: float | None = None
    from_cache: bool
    turn_id: str | None = None
    part_index: int | None = None
