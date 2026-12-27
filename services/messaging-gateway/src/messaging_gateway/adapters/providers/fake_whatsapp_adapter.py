"""Deterministic fake WhatsApp adapter for automated tests."""

from __future__ import annotations

from typing import Any

from shared.auth import verify_whatsapp_signature

from messaging_gateway.adapters.providers.whatsapp_adapter import (
    parse_whatsapp_webhook,
)
from messaging_gateway.domain.entities import (
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)


class FakeWhatsAppAdapter:
    """In-memory test double implementing ChannelAdapter."""

    channel_name = "whatsapp"

    def __init__(
        self,
        *,
        app_secret: str = "test-app-secret",
        fake_media_base_url: str | None = None,
    ) -> None:
        self.app_secret = app_secret
        self.fake_media_base_url = (
            fake_media_base_url.rstrip("/") if fake_media_base_url else None
        )
        self.sent_texts: list[tuple[str, str]] = []
        self.sent_voices: list[tuple[str, bytes, str]] = []
        self.sent_images: list[tuple[str, bytes, str, str | None]] = []
        self.sent_interactives: list[tuple[str, dict[str, Any]]] = []
        self.typing_calls: list[tuple[str, str]] = []
        self.send_counter = 0

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str) -> bool:
        return verify_whatsapp_signature(raw_body, signature_header, self.app_secret)

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
        return parse_whatsapp_webhook(payload, channel_name=self.channel_name)

    async def resolve_media_download(self, provider_media_id: str) -> MediaSourceInfo:
        if self.fake_media_base_url and not provider_media_id.startswith(
            "force_media_fetch_error_"
        ):
            source_url = f"{self.fake_media_base_url}/{provider_media_id}"
        else:
            source_url = f"https://fake.whatsapp.test/media/{provider_media_id}"
        return MediaSourceInfo(
            source_url=source_url,
            auth_header="Bearer fake-token",
            mime_type="audio/ogg",
        )

    async def send_text(self, channel_user_id: str, text: str) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_texts.append((channel_user_id, text))
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_voices.append((channel_user_id, audio_bytes, mime_type))
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_images.append((channel_user_id, image_bytes, mime_type, caption))
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )

    async def send_interactive(
        self, channel_user_id: str, interactive: dict[str, Any]
    ) -> ProviderSendResult:
        self.send_counter += 1
        self.sent_interactives.append((channel_user_id, interactive))
        return ProviderSendResult(
            status="Accepted",
            provider_message_id=f"wamid.fake.{self.send_counter}",
        )

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None:
        self.typing_calls.append((channel_user_id, provider_message_id))
