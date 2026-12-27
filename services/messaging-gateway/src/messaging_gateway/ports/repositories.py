"""Repository and UnitOfWork protocols for messaging-gateway."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from types import TracebackType
from typing import Any, Protocol

from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
    OutboundMessage,
    OutboxEvent,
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
    async def prune_older_than(self, cutoff: datetime) -> int: ...


class BurstRepository(Protocol):
    async def acquire_user_lock(self, channel: str, channel_user_id: str) -> None: ...
    async def get_collecting_for_user(
        self, channel: str, channel_user_id: str
    ) -> BurstBuffer | None: ...
    async def create_buffer(self, buffer: BurstBuffer) -> BurstBuffer: ...
    async def update_buffer(self, buffer: BurstBuffer) -> BurstBuffer: ...
    async def add_item(self, item: BurstItem) -> BurstItem: ...
    async def prune_older_than(self, cutoff: datetime) -> int: ...


class WorkerBurstRepository(BurstRepository, Protocol):
    async def claim_pending_voice_items(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[BurstItem]: ...
    async def update_item_media_fetch(
        self,
        item_id: str,
        *,
        status: str,
        audio_media_id: str | None,
        fetch_locked_until: datetime | None,
    ) -> None: ...
    async def get_buffer_with_items(
        self, burst_id: str
    ) -> tuple[BurstBuffer | None, list[BurstItem]]: ...
    async def has_pending_voice_items(self, burst_id: str) -> bool: ...
    async def claim_due_bursts(
        self,
        *,
        now: datetime,
        stt_lease_until: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[tuple[BurstBuffer, list[BurstItem]]]: ...
    async def claim_stuck_transcribing_bursts(
        self,
        *,
        now: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[BurstBuffer]: ...
    async def update_item_transcript(
        self,
        item_id: str,
        *,
        text: str,
        detected_language: str | None,
        audio_duration_sec: float | None,
    ) -> None: ...


class OutboundMessageRepository(Protocol):
    async def try_reserve_pending(self, record: OutboundMessage) -> bool: ...
    async def get_by_idempotency_key(
        self, idempotency_key: str
    ) -> OutboundMessage | None: ...
    async def update_outcome(
        self,
        message_id: str,
        *,
        status: str,
        provider_message_id: str | None,
        used_text_fallback: bool,
        failure_reason: str | None,
        response_json: dict[str, Any],
        updated_at: datetime,
    ) -> None: ...
    async def get_by_provider_message_id(
        self, channel: str, provider_message_id: str
    ) -> OutboundMessage | None: ...
    async def update_delivery_status(
        self,
        message_id: str,
        *,
        status: str,
        failure_reason: str | None,
        updated_at: datetime,
    ) -> None: ...
    async def prune_older_than(self, cutoff: datetime) -> int: ...


class OutboxEventLike(Protocol):
    event_id: str
    event_type: str
    target_path: str
    payload_json: dict[str, Any]
    trace_id: str
    turn_id: str | None
    status: str
    attempts: int
    run_at: datetime | None
    locked_until: datetime | None
    last_error: str | None
    created_at: datetime | None


class OutboxRepository(Protocol):
    async def enqueue(self, event: OutboxEvent) -> Any: ...
    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> Sequence[OutboxEventLike]: ...
    async def mark_delivered(self, event_id: str) -> None: ...
    async def mark_retry(
        self,
        event_id: str,
        *,
        attempts: int,
        run_at: datetime,
        last_error: str,
    ) -> None: ...
    async def mark_dead_letter(
        self,
        event_id: str,
        *,
        attempts: int,
        last_error: str,
    ) -> None: ...
    async def count_by_status(self) -> dict[str, int]: ...
    async def prune_older_than(self, cutoff: datetime) -> int: ...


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
    @property
    def blocklist(self) -> BlocklistRepository: ...
    @property
    def allowlist(self) -> AllowlistRepository: ...
    @property
    def sessions(self) -> SessionStateRepository: ...
    @property
    def dedup(self) -> InboundDedupRepository: ...
    @property
    def bursts(self) -> BurstRepository: ...
    @property
    def outbound(self) -> OutboundMessageRepository: ...
    @property
    def outbox(self) -> OutboxRepository: ...
    @property
    def cooldowns(self) -> NoticeCooldownRepository: ...
    @property
    def config(self) -> ConfigRepository: ...

    async def __aenter__(self) -> GatewayUnitOfWork: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...
    async def commit(self) -> None: ...
    async def rollback(self) -> None: ...


class WorkerGatewayUnitOfWork(GatewayUnitOfWork, Protocol):
    @property
    def bursts(self) -> WorkerBurstRepository: ...
    @property
    def outbox(self) -> OutboxRepository: ...

    async def __aenter__(self) -> WorkerGatewayUnitOfWork: ...
