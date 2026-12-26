"""Pure domain entities for voice-speech."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from voice_speech.domain.state_machine import ProviderHealthState, VoiceStatus


@dataclass(frozen=True)
class PersonaProfile:
    """Separable TTS persona configuration."""

    persona_id: str
    display_name: str
    is_default: bool
    is_active: bool
    tone_description: str
    speaking_pace: Decimal
    pronunciation_dict_json: dict[str, str]
    pause_timings_json: dict[str, float]
    language_rules_json: dict[str, Any] = field(default_factory=dict)
    provider_voice_map_json: dict[str, str] = field(default_factory=dict)
    updated_by: str = "system"


@dataclass(frozen=True)
class SttCacheEntry:
    """Cached STT transcript keyed by audio_media_id."""

    audio_media_id: str
    status: VoiceStatus
    transcript: str | None
    detected_language: str | None
    audio_duration_sec: Decimal | None
    provider_id: str
    expires_at: datetime
    created_at: datetime


@dataclass
class DailyVoiceCounter:
    """Daily STT/TTS usage counters keyed by Asia/Kolkata date."""

    ist_date: date
    tts_chars_used_total: int = 0
    tts_chars_used_paid: int = 0
    tts_chars_used_free: int = 0
    stt_seconds_used: Decimal = Decimal("0.00")
    tts_requests_count: int = 0
    stt_requests_count: int = 0
    estimated_cost_usd_micros: int = 0


@dataclass(frozen=True)
class VoiceUsageLog:
    """Privacy-safe usage log entry (no raw transcript/script)."""

    log_id: str
    operation: str
    status: VoiceStatus
    provider_id: str | None
    priority: str | None
    language: str | None
    persona_id: str | None
    chars_billed: int
    audio_duration_sec: Decimal | None
    estimated_cost_usd_micros: int
    latency_ms: int
    attempts_count: int
    from_cache: bool
    trace_id: str
    turn_id: str | None
    part_index: int | None
    created_at: datetime


@dataclass
class VoiceProviderHealth:
    """Provider health row for circuit breaking."""

    provider_id: str
    operation: str
    state: ProviderHealthState = ProviderHealthState.HEALTHY
    consecutive_failures: int = 0
    cooldown_until: datetime | None = None
    last_error_code: str | None = None


DEFAULT_PANDIT_JI_PERSONA = PersonaProfile(
    persona_id="pandit_ji_v1",
    display_name="Pandit Vishnu Dwivedi Ji",
    is_default=True,
    is_active=True,
    tone_description="Calm, warm, elder family-mentor tone",
    speaking_pace=Decimal("0.85"),
    pronunciation_dict_json={
        "dharm": "dharam",
        "karm": "karam",
        "vivah": "biyah",
        "samay": "samai",
        "janm": "janam",
    },
    pause_timings_json={
        "paragraph_sec": 1.3,
        "question_sec": 1.0,
        "sentence_sec": 0.8,
        "ellipsis_sec": 0.65,
        "comma_sec": 0.28,
    },
    language_rules_json={},
    provider_voice_map_json={},
    updated_by="system",
)

DEFAULT_VOICE_CONFIG: dict[str, Any] = {
    "stt_enabled": True,
    "tts_enabled": True,
    "stt_retry_window_sec": 180,
    "tts_retry_window_sec": 180,
    "provider_failure_threshold": 3,
    "provider_cooldown_sec": 60,
    "stt_provider_order": ["navana_stt", "bolna_stt"],
    "tts_provider_order": ["navana_tts", "bolna_tts"],
    "supported_languages": ["hindi", "hinglish", "english"],
    "stt_max_file_bytes": 6291456,
    "stt_max_duration_sec": 180,
    "stt_max_transcript_chars": 3000,
    "tts_max_chars_standard": 4000,
    "tts_max_chars_extended": 12000,
    "tts_daily_char_cap": 120000,
    "tts_paid_reserve_pct": 30,
    "stt_daily_cap_minutes": 1000,
    "bypassed_providers": [],
    "provider_models_json": {
        "navana_stt": "bodhi-v2",
        "bolna_stt": "bolna-stt-v1",
        "navana_tts": "navana-tts-v1",
        "bolna_tts": "bolna-tts-v1",
    },
    "provider_pricing_usd_micros": {
        "navana_stt_per_min": 10000,
        "bolna_stt_per_min": 12000,
        "navana_tts_per_1k_chars": 15000,
        "bolna_tts_per_1k_chars": 18000,
        "local_stt_per_min": 0,
        "local_tts_per_1k_chars": 0,
    },
}
