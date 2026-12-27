"""External channel provider protocol."""

from __future__ import annotations

from typing import Any, Protocol

from messaging_gateway.domain.entities import (
    MediaSourceInfo,
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)


class ChannelAdapter(Protocol):
    """Pluggable channel adapter interface (WhatsApp v1)."""

    channel_name: str

    def verify_webhook_signature(
        self, raw_body: bytes, signature_header: str
    ) -> bool: ...

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]: ...

    async def resolve_media_download(
        self, provider_media_id: str
    ) -> MediaSourceInfo: ...

    async def send_text(
        self, channel_user_id: str, text: str
    ) -> ProviderSendResult: ...

    async def send_voice(
        self, channel_user_id: str, audio_bytes: bytes, mime_type: str
    ) -> ProviderSendResult: ...

    async def send_image(
        self,
        channel_user_id: str,
        image_bytes: bytes,
        mime_type: str,
        caption: str | None,
    ) -> ProviderSendResult: ...

    async def send_interactive(
        self, channel_user_id: str, interactive: dict[str, Any]
    ) -> ProviderSendResult: ...

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None: ...
