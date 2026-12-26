"""Environment settings for voice-speech."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class VoiceSpeechSettings(BaseSettings):
    """Typed environment settings with safe local defaults."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    service_name: str = "voice-speech"
    port: int = 8002
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice"
    internal_api_key: str = ""
    admin_api_key: str = ""
    media_storage_base_url: str = "http://media-storage:8007"
    llm_base_url: str = "http://llm:8003"
    alert_webhook_url: str = ""
    navana_mode: Literal["real", "fake"] = "real"
    navana_base_url: str = "https://tts.navana.ai"
    navana_stt_base_url: str = "https://stt.navana.ai"
    navana_tts_base_url: str = "https://tts.navana.ai"
    navana_stt_model: str = "hi-banking-v2-8khz"
    navana_api_key: str = ""
    bolna_mode: Literal["real", "fake"] = "real"
    bolna_base_url: str = "https://api.bolna.ai"
    bolna_api_key: str = ""
    local_voice_mode: Literal["real", "fake"] = "fake"
    local_voice_base_url: str = ""
