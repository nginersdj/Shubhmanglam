"""Environment settings for media-storage."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class MediaStorageSettings(BaseSettings):
    """Typed environment settings with safe local defaults."""

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_media"
    media_storage_backend: str = "local_volume"
    media_storage_root: str = "/data/media"
    media_internal_base_url: str = "http://media-storage:8007"
    media_allow_private_source_urls: bool = False
    internal_api_key: str = ""
    admin_api_key: str = ""
    alert_webhook_url: str | None = None
    log_level: str = "INFO"
