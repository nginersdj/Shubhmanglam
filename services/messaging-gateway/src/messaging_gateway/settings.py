"""Environment settings for messaging-gateway."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class GatewaySettings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway"
    )
    internal_api_key: str = ""
    admin_api_key: str = ""
    default_channel: str = ""
    media_storage_url: str = "http://media-storage:8007"
    voice_speech_url: str = "http://voice-speech:8002"
    conversation_brain_url: str = "http://conversation-brain:8004"
    alert_webhook_url: str = ""
    log_level: str = "INFO"
