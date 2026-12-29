"""WhatsApp provider subpackage (isolated under adapters/providers/whatsapp/)."""

from __future__ import annotations

import httpx

from messaging_gateway.adapters.providers.whatsapp.adapter import WhatsAppAdapter
from messaging_gateway.adapters.providers.whatsapp.fake import FakeWhatsAppAdapter
from messaging_gateway.adapters.providers.whatsapp.settings import WhatsAppSettings


def build_whatsapp_adapter(
    settings: WhatsAppSettings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> WhatsAppAdapter | FakeWhatsAppAdapter:
    """Construct WhatsApp or FakeWhatsApp adapter from GATEWAY_WHATSAPP__* settings."""
    cfg = settings if settings is not None else WhatsAppSettings()
    mode = cfg.mode.strip().lower()
    if mode == "real":
        missing = [
            name
            for name, val in (
                ("GATEWAY_WHATSAPP__PHONE_NUMBER_ID", cfg.phone_number_id),
                ("GATEWAY_WHATSAPP__ACCESS_TOKEN", cfg.access_token),
                ("GATEWAY_WHATSAPP__APP_SECRET", cfg.app_secret),
                ("GATEWAY_WHATSAPP__VERIFY_TOKEN", cfg.verify_token),
            )
            if not val.strip()
        ]
        if missing:
            raise ValueError(
                "Missing required WhatsApp real-mode settings: " + ", ".join(missing)
            )
        return WhatsAppAdapter(
            verify_token=cfg.verify_token,
            app_secret=cfg.app_secret,
            phone_number_id=cfg.phone_number_id,
            access_token=cfg.access_token,
            api_base_url=cfg.api_base_url,
            api_version=cfg.api_version,
            timeout_sec=cfg.timeout_sec,
            http_client=http_client,
        )
    if mode == "fake":
        return FakeWhatsAppAdapter(
            verify_token=cfg.verify_token,
            app_secret=cfg.app_secret,
            fake_media_base_url=cfg.fake_media_base_url,
        )
    raise ValueError(
        f"Unsupported GATEWAY_WHATSAPP__MODE: {cfg.mode!r} (expected 'real' or 'fake')"
    )


__all__ = [
    "FakeWhatsAppAdapter",
    "WhatsAppAdapter",
    "WhatsAppSettings",
    "build_whatsapp_adapter",
]
