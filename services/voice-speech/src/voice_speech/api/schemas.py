"""Pydantic v2 request and response DTOs for voice-speech API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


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


class VoiceConfigPatch(BaseModel):
    """Validated patch payload for PATCH /v1/admin/config (voice-speech.yaml)."""

    model_config = ConfigDict(extra="forbid")

    stt_enabled: bool | None = None
    tts_enabled: bool | None = None
    stt_retry_window_sec: int | None = Field(default=None, ge=10)
    tts_retry_window_sec: int | None = Field(default=None, ge=10)
    provider_failure_threshold: int | None = Field(default=None, ge=1)
    provider_cooldown_sec: int | None = Field(default=None, ge=5)
    stt_provider_order: list[str] | None = Field(default=None, min_length=1)
    tts_provider_order: list[str] | None = Field(default=None, min_length=1)
    bypassed_providers: list[str] | None = None
    provider_models_json: dict[str, str] | None = None
    provider_pricing_usd_micros: dict[str, int] | None = None
    supported_languages: list[str] | None = Field(default=None, min_length=1)
    stt_max_file_bytes: int | None = Field(default=None, ge=1024)
    stt_max_duration_sec: int | None = Field(default=None, ge=1)
    stt_max_transcript_chars: int | None = Field(default=None, ge=1)
    tts_max_chars_standard: int | None = Field(default=None, ge=1)
    tts_max_chars_extended: int | None = Field(default=None, ge=1)
    tts_daily_char_cap: int | None = Field(default=None, ge=0)
    tts_paid_reserve_pct: int | None = Field(default=None, ge=0, le=100)
    stt_daily_cap_minutes: int | None = Field(default=None, ge=0)

    @field_validator("provider_pricing_usd_micros")
    @classmethod
    def _validate_pricing_nonneg(
        cls, value: dict[str, int] | None
    ) -> dict[str, int] | None:
        if value is not None:
            for k, v in value.items():
                if v < 0:
                    raise ValueError(f"Pricing for {k} must be >= 0")
        return value


class PersonaProfileInput(BaseModel):
    """Input/output payload for /v1/admin/personas (voice-speech.yaml)."""

    model_config = ConfigDict(extra="ignore")

    persona_id: str = Field(..., min_length=1)
    display_name: str = Field(..., min_length=1)
    is_default: bool = False
    is_active: bool = True
    tone_description: str
    speaking_pace: float = Field(default=0.85, ge=0.5, le=2.0)
    pronunciation_dict_json: dict[str, str] = Field(default_factory=dict)
    pause_timings_json: dict[str, float]
    language_rules_json: dict[str, Any] = Field(default_factory=dict)
    provider_voice_map_json: dict[str, str] = Field(default_factory=dict)


class ProviderHealthItem(BaseModel):
    """Single provider health item inside VoiceMetricsData."""

    model_config = ConfigDict(extra="ignore")

    provider_id: str
    operation: str
    state: str
    consecutive_failures: int
    cooldown_until: str | None = None


class VoiceMetricsData(BaseModel):
    """Data payload for VoiceMetricsEnvelope."""

    model_config = ConfigDict(extra="ignore")

    ist_date: str
    stt_seconds_used: float
    stt_seconds_remaining: float
    tts_chars_used_total: int
    tts_chars_used_paid: int
    tts_chars_used_free: int
    tts_free_remaining: int
    tts_total_remaining: int
    estimated_cost_usd_micros: int
    stt_cache_hit_rate: float
    provider_health: list[ProviderHealthItem]
