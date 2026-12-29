"""External channel provider protocol and registry port."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from messaging_gateway.domain.entities import (
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)


class ChannelAdapter(Protocol):
    """Pluggable channel adapter interface."""

    channel_name: str
    session_window_hours: int | None

    def normalize_user_id(self, raw_id: str) -> str: ...

    def validate_outbound(self, command: SendMessageCommand) -> None: ...

    def verify_challenge(self, query_params: Mapping[str, str]) -> str: ...

    def verify_webhook_signature(
        self, headers: Mapping[str, str], raw_body: bytes
    ) -> bool: ...

    def parse_webhook(
        self, payload: dict[str, Any]
    ) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]: ...

    async def resolve_media_download(
        self, provider_media_id: str
    ) -> MediaResolveResult: ...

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
        self, channel_user_id: str, interactive: InteractivePayload
    ) -> ProviderSendResult: ...

    async def mark_read_and_typing(
        self, channel_user_id: str, provider_message_id: str
    ) -> None: ...


class ChannelAdapterRegistry(Protocol):
    """Port for looking up registered channel adapters by channel name."""

    def get(self, channel: str) -> ChannelAdapter: ...

    def contains(self, channel: str) -> bool: ...

    def list_channels(self) -> list[str]: ...
