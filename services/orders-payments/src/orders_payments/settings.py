"""Pydantic settings for orders-payments."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class OrdersSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders"
    )
    port: int = 8006
    internal_api_key: str = "dev-internal-key"
    admin_api_key: str = "dev-admin-key"
    conversation_brain_base_url: str = "http://conversation-brain:8004"
    razorpay_mode: str = "fake"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    approval_token_secret: str = "dev-approval-token-secret"
    anonymization_salt: str = "dev-anonymization-salt"
    public_admin_base_url: str = "http://localhost:8006"
    alert_webhook_url: str = ""
    log_level: str = "INFO"
