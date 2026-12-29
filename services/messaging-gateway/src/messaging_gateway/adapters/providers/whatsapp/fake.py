"""In-memory fake WhatsApp adapter implementing the isolated ChannelAdapter contract."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from messaging_gateway.adapters.providers.whatsapp.payloads import (
    WHATSAPP_WINDOW_HOURS,
    validate_whatsapp_outbound,
)
from messaging_gateway.adapters.providers.whatsapp.webhook import (
    normalize_whatsapp_user_id,
    parse_whatsapp_webhook,
    verify_whatsapp_challenge,
    verify_whatsapp_signature_headers,
)
from messaging_gateway.domain.entities import (
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)


class FakeWhatsAppAdapter:
    """In-memory fake WhatsApp adapter for automated tests."""

    channel_name: str = "whatsapp"
    session_window_hours: int | None = WHATSAPP_WINDOW_HOURS

    def __init__(
        self,
        *,
        verify_token: str = "test-verify-token",
        app_secret: str = "test-app-secret",
        fake_media_base_url: str | None = None,
    ) -> None:
        self.verify_token = verify_token
        self.app_secret = app_secret
        self.fake_media_base_url = (
            fake_media_base_url.rstrip("/") if fake_media_base_url else None
        )
        self.sent_texts: list[tuple[str, str]] = []
        self.sent_voices: list[tuple[str, bytes, str]] = []
        self.sent_images: list[tuple[str, bytes, str, str | None]] = []
        self.sent_interactives: list[tuple[str, InteractivePayload]] = []
        self.typing_calls: list[tuple[str, str]] = []
        self.send_counter = 0

    def normalize_user_id(self, raw_id: str) -> str:
        return normalize_whatsapp_user_id(raw_id)

    def validate_outbound(self, command: SendMessageCommand) -> None:
        validate_whatsapp_outbound(command)

    def verify_challenge(self, query_params: Mapping[str, str]) -> str:
        return verify_whatsapp_challenge(query_params, self.verify_token)

    def verify_webhook_signature(
        self, headers: Mapping[str, str], raw_body: bytes
    ) -> bool:
        return verify_whatsapp_signature_headers(headers, raw_body, self.app_secret)

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]:
        return parse_whatsapp_webhook(payload, channel_name=self.channel_name)

    async def resolve_media_download(
        self, provider_media_id: str
    ) -> MediaResolveResult:
        if provider_media_id.startswith("force_media_fetch_error_"):
            return MediaResolveResult(
                ok=False,
                retryable=False,
                error_code="forced_media_fetch_error",
                source=None,
            )
        if self.fake_media_base_url:
            source_url = f"{self.fake_media_base_url}/{provider_media_id}"
        else:
            source_url = f"https://fake.whatsapp.test/media/{provider_media_id}"
        return MediaResolveResult(
            ok=True,
            retryable=False,
            error_code=None,
            source=MediaSourceInfo(
                source_url=source_url,
                auth_header="Bearer fake-token",
                mime_type="audio/ogg",
            ),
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
        self, channel_user_id: str, interactive: InteractivePayload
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
