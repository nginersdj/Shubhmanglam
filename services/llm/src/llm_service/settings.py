"""Environment configuration for llm_service."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class LlmSettings(BaseSettings):
    """Settings from docs/tech/services/llm.md §12.

    Note: INTERNAL_API_KEY and ADMIN_API_KEY are read directly from os.environ
    by shared.auth; log_level is reserved for future log-level wiring.
    """

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm"
    internal_api_key: str = ""
    admin_api_key: str = ""
    llm_key_encryption_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""
    cerebras_api_key: str = ""
    llm_provider_mode: str = "real"
    alert_webhook_url: str = ""
    log_level: str = "INFO"
    port: int = 8003
