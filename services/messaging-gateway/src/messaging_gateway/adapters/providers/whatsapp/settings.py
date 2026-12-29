"""WhatsApp provider settings loaded from GATEWAY_WHATSAPP__* env vars."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class WhatsAppSettings(BaseSettings):
    """Nested settings loaded from GATEWAY_WHATSAPP__* env vars."""

    model_config = SettingsConfigDict(
        env_prefix="GATEWAY_WHATSAPP__",
        extra="ignore",
    )

    mode: str = "real"
    verify_token: str = ""
    app_secret: str = ""
    phone_number_id: str = ""
    access_token: str = ""
    api_base_url: str = "https://graph.facebook.com"
    api_version: str = "v21.0"
    timeout_sec: float = 9.0
    fake_media_base_url: str | None = None
