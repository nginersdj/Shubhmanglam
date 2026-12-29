"""ChannelAdapterRegistry for looking up isolated provider adapters by channel."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from messaging_gateway.domain.entities import (
    NormalizedDeliveryEvent,
    NormalizedInboundEvent,
    ProviderSendResult,
)
from messaging_gateway.domain.errors import UnknownChannelError
from messaging_gateway.domain.messages import (
    InteractivePayload,
    MediaResolveResult,
    SendMessageCommand,
)


class RegisteredChannelAdapter(Protocol):
    """Structural interface for channel adapters registered in C1.1.

    Matches the C1.2 ChannelAdapter contract without mutating ports/providers.py
    before cutover.
    """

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


class DuplicateChannelError(ValueError):
    """Raised when registering a channel name that already exists."""


class ChannelAdapterRegistry:
    """Registry mapping channel name -> channel adapter."""

    def __init__(
        self, adapters: Sequence[RegisteredChannelAdapter] | None = None
    ) -> None:
        self._adapters: dict[str, RegisteredChannelAdapter] = {}
        if adapters:
            for adapter in adapters:
                self.register(adapter)

    def register(self, adapter: RegisteredChannelAdapter) -> None:
        channel = adapter.channel_name.strip().lower()
        if channel in self._adapters:
            raise DuplicateChannelError(f"Channel already registered: {channel}")
        self._adapters[channel] = adapter

    def get(self, channel: str) -> RegisteredChannelAdapter:
        key = channel.strip().lower()
        adapter = self._adapters.get(key)
        if adapter is None:
            raise UnknownChannelError(channel)
        return adapter

    def contains(self, channel: str) -> bool:
        return channel.strip().lower() in self._adapters

    def list_channels(self) -> list[str]:
        return list(self._adapters.keys())


__all__ = [
    "ChannelAdapterRegistry",
    "DuplicateChannelError",
    "RegisteredChannelAdapter",
    "UnknownChannelError",
]
