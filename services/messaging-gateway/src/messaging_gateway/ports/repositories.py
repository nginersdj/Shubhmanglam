"""Repository and UnitOfWork protocols for messaging-gateway."""

from __future__ import annotations

from datetime import datetime
from types import TracebackType
from typing import Any, Protocol

from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
)


class BlocklistRepository(Protocol):
    async def exists(self, channel_user_id: str) -> bool: ...
    async def upsert(
        self, channel_user_id: str, reason: str | None, created_by: str
    ) -> BlocklistEntry: ...
    async def remove(self, channel_user_id: str) -> bool: ...


class AllowlistRepository(Protocol):
    async def get(self, channel_user_id: str) -> AllowlistEntry | None: ...
    async def upsert(
        self,
        channel_user_id: str,
        is_tester: bool,
        note: str | None,
        updated_by: str,
    ) -> AllowlistEntry: ...
    async def remove(self, channel_user_id: str) -> bool: ...


class SessionStateRepository(Protocol):
    async def get(
        self, channel: str, channel_user_id: str
    ) -> ChannelSessionState | None: ...
    async def upsert(self, state: ChannelSessionState) -> ChannelSessionState: ...


class InboundDedupRepository(Protocol):
    async def insert_if_new(
        self, channel: str, provider_message_id: str, received_at: datetime
    ) -> bool: ...


class BurstRepository(Protocol):
    async def acquire_user_lock(self, channel: str, channel_user_id: str) -> None: ...
    async def get_collecting_for_user(
        self, channel: str, channel_user_id: str
    ) -> BurstBuffer | None: ...
    async def create_buffer(self, buffer: BurstBuffer) -> BurstBuffer: ...
    async def update_buffer(self, buffer: BurstBuffer) -> BurstBuffer: ...
    async def add_item(self, item: BurstItem) -> BurstItem: ...


class NoticeCooldownRepository(Protocol):
    async def get_last_sent_at(
        self, channel: str, channel_user_id: str, notice_category: str
    ) -> datetime | None: ...
    async def upsert_last_sent_at(
        self,
        channel: str,
        channel_user_id: str,
        notice_category: str,
        last_sent_at: datetime,
    ) -> None: ...


class ConfigRepository(Protocol):
    async def get_all(self) -> dict[str, Any]: ...
    async def set_many(
        self, updates: dict[str, Any], updated_by: str
    ) -> dict[str, Any]: ...


class GatewayUnitOfWork(Protocol):
    blocklist: BlocklistRepository
    allowlist: AllowlistRepository
    sessions: SessionStateRepository
    dedup: InboundDedupRepository
    bursts: BurstRepository
    cooldowns: NoticeCooldownRepository
    config: ConfigRepository

    async def __aenter__(self) -> GatewayUnitOfWork: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...
