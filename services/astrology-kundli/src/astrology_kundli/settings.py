"""Settings and default runtime configuration for astrology-kundli."""

from __future__ import annotations

from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_RUNTIME_CONFIG: dict[str, Any] = {
    "service_enabled": True,
    "primary_provider": "prokerala",
    "backup_engine_enabled": True,
    "prokerala_timeout_seconds": 15,
    "prokerala_daily_limit": 500,
    "prokerala_monthly_limit": 10000,
    "quota_fallback_on_cap": True,
    "transits_module_enabled": True,
    "marriage_windows_module_enabled": True,
    "chart_image_module_enabled": True,
    "boundary_review_mode": "pass-with-caution",
    "planet_cusp_degrees": 0.025,
    "ascendant_cusp_degrees": 0.1,
}


class AstrologySettings(BaseSettings):
    """Environment configuration for astrology-kundli.

    Note: ``INTERNAL_API_KEY`` and ``ADMIN_API_KEY`` are also read directly from
    ``os.environ`` by ``shared.auth`` (failing closed with 401 when empty).
    """

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology"
    )
    internal_api_key: str = ""
    admin_api_key: str = ""
    media_storage_base_url: str = "http://media-storage:8007"
    prokerala_mode: str = "real"
    prokerala_client_id: str = ""
    prokerala_client_secret: str = ""
    prokerala_base_url: str = "https://api.prokerala.com"
    swisseph_ephe_path: str = "services/astrology-kundli/data/ephe"
    gazetteer_path: str = "services/astrology-kundli/data/indian_gazetteer.json"
    fonts_dir: str = "services/astrology-kundli/data/fonts"
    alert_webhook_url: str = ""
    log_level: str = "INFO"
