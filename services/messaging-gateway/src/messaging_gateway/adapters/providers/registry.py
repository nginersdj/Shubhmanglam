"""ChannelAdapterRegistry for looking up isolated provider adapters by channel."""

from __future__ import annotations

from collections.abc import Sequence

from messaging_gateway.domain.errors import UnknownChannelError
from messaging_gateway.ports.providers import ChannelAdapter


class DuplicateChannelError(ValueError):
    """Raised when registering a channel name that already exists."""


class ChannelAdapterRegistry:
    """Registry mapping channel name -> channel adapter."""

    def __init__(self, adapters: Sequence[ChannelAdapter] | None = None) -> None:
        self._adapters: dict[str, ChannelAdapter] = {}
        if adapters:
            for adapter in adapters:
                self.register(adapter)

    def register(self, adapter: ChannelAdapter) -> None:
        channel = adapter.channel_name.strip().lower()
        if channel in self._adapters:
            raise DuplicateChannelError(f"Channel already registered: {channel}")
        self._adapters[channel] = adapter

    def get(self, channel: str) -> ChannelAdapter:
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
    "UnknownChannelError",
]
