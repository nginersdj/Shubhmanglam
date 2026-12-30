"""Service settings and runtime config defaults for conversation-brain."""

from __future__ import annotations

from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_RUNTIME_CONFIG: dict[str, Any] = {
    "default_flow": "legacy",
    "tester_flow_overrides": {},
    "agent_trial_mode": "off",
    "default_language": "hinglish",
    "language_auto_switch_streak": 2,
    "default_reply_mode": "voice",
    "english_voice_enabled": False,
    "in_chat_birth_form_enabled": True,
    "consent_decline_cooldown_hours": 24,
    "auto_confirm_readback_count": 2,
    "max_city_disambiguation_attempts": 2,
    "max_free_probes": 2,
    "max_free_followups_per_reading": 5,
    "paid_probe_enabled": True,
    "paid_probe_timeout_sec": 120,
    "post_payment_settle_sec": 90,
    "hold_heartbeat_interval_sec": 60,
    "hold_max_ceiling_sec": 900,
    "voice_fallback_timeout_sec": 180,
    "voice_part_max_chars": 4000,
    "context_compaction_threshold_pct": 60,
    "paywall_daily_cap": 3,
    "paywall_min_gap_hours": 6,
    "abuse_handover_strikes": 2,
    "abuse_window_hours": 24,
    "underage_cutoff_years": 18,
    "child_safe_cutoff_years": 12,
    "crisis_helplines": {
        "self_harm": "14416",
        "emergency": "112",
        "women": "181",
    },
    "birth_uncertainty_defaults": {
        "morning": "09:00:00",
        "afternoon": "14:00:00",
        "evening": "19:00:00",
        "night": "22:00:00",
        "unknown": "12:00:00",
        "month_only_day": 15,
        "year_only_month_day": "07-01",
    },
}


class BrainSettings(BaseSettings):
    """Environment settings for conversation-brain.

    Note: ``shared.auth`` reads ``INTERNAL_API_KEY`` and ``ADMIN_API_KEY``
    directly from ``os.environ``; these fields mirror them for outbound clients.
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain"
    internal_api_key: str = ""
    admin_api_key: str = ""
    messaging_gateway_url: str = "http://messaging-gateway:8001"
    voice_speech_url: str = "http://voice-speech:8002"
    llm_service_url: str = "http://llm:8003"
    astrology_kundli_url: str = "http://astrology-kundli:8005"
    orders_payments_url: str = "http://orders-payments:8006"
    media_storage_url: str = "http://media-storage:8007"
    alert_webhook_url: str = ""
    log_level: str = "INFO"
    enable_workers: bool = False
    strict_stage_transitions: bool = False
    turn_worker_concurrency: int = 20
    reading_concurrency: int = 5
    db_pool_size: int = 20
    db_max_overflow: int = 10
    worker_shutdown_drain_sec: int = 30
