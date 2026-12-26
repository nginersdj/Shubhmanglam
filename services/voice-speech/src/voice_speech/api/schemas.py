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


class TtsRequest(BaseModel):
    """Request payload for POST /v1/tts."""

    model_config = ConfigDict(extra="ignore")

    text: str
    language: str = "hinglish"
    persona_profile_id: str | None = None
    priority: str = "free"
    extended_mode: bool = False
    include_final_script: bool = False
    protected_terms: list[str] = []
    turn_id: str | None = None
    part_index: int | None = None

    @field_validator("text")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text must not be empty")
        return stripped

    @field_validator("priority")
    @classmethod
    def _validate_priority(cls, value: str) -> str:
        norm = value.strip().lower()
        if norm not in ("paid", "free"):
            raise ValueError("priority must be 'paid' or 'free'")
        return norm


class TtsData(BaseModel):
    """Data payload for TtsEnvelope."""

    model_config = ConfigDict(extra="ignore")

    audio_media_id: str | None = None
    audio_duration_sec: float | None = None
    final_spoken_script: str | None = None
    turn_id: str | None = None
    part_index: int | None = None
