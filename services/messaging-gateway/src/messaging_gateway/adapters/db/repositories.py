"""Async SQLAlchemy repository implementations for db_gateway."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from shared.ids import generate_id
from sqlalchemy import (
    CursorResult,
    and_,
    delete,
    exists,
    func,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from messaging_gateway.adapters.db.models import (
    AllowlistEntryModel,
    BlocklistEntryModel,
    BurstBufferModel,
    BurstItemModel,
    CallbackOutboxModel,
    ChannelSessionStateModel,
    InboundDedupRecordModel,
    NoticeCooldownModel,
    OutboundMessageModel,
    ServiceConfigModel,
)
from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
    OutboundMessage,
    OutboxEvent,
)
from messaging_gateway.domain.state_machine import BurstStatus, OutboxStatus


class SqlAlchemyBlocklistRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def exists(self, channel_user_id: str) -> bool:
        stmt = (
            select(BlocklistEntryModel.id)
            .where(BlocklistEntryModel.channel_user_id == channel_user_id)
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def upsert(
        self, channel_user_id: str, reason: str | None, created_by: str
    ) -> BlocklistEntry:
        now = datetime.now(UTC)
        new_id = generate_id("blk_")
        insert_stmt = pg_insert(BlocklistEntryModel).values(
            id=new_id,
            channel_user_id=channel_user_id,
            reason=reason,
            created_at=now,
            created_by=created_by,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["channel_user_id"],
            set_={
                "reason": insert_stmt.excluded.reason,
                "created_by": insert_stmt.excluded.created_by,
            },
        ).returning(BlocklistEntryModel)
        row = (await self._session.execute(stmt)).scalar_one()
        return BlocklistEntry(
            id=row.id,
            channel_user_id=row.channel_user_id,
            reason=row.reason,
            created_at=row.created_at,
            created_by=row.created_by,
        )

    async def remove(self, channel_user_id: str) -> bool:
        stmt = (
            delete(BlocklistEntryModel)
            .where(BlocklistEntryModel.channel_user_id == channel_user_id)
            .returning(BlocklistEntryModel.id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None


class SqlAlchemyAllowlistRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, channel_user_id: str) -> AllowlistEntry | None:
        stmt = select(AllowlistEntryModel).where(
            AllowlistEntryModel.channel_user_id == channel_user_id
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return AllowlistEntry(
            id=row.id,
            channel_user_id=row.channel_user_id,
            is_tester=row.is_tester,
            note=row.note,
            created_at=row.created_at,
            updated_at=row.updated_at,
            updated_by=row.updated_by,
        )

    async def upsert(
        self,
        channel_user_id: str,
        is_tester: bool,
        note: str | None,
        updated_by: str,
    ) -> AllowlistEntry:
        now = datetime.now(UTC)
        new_id = generate_id("alw_")
        insert_stmt = pg_insert(AllowlistEntryModel).values(
            id=new_id,
            channel_user_id=channel_user_id,
            is_tester=is_tester,
            note=note,
            created_at=now,
            updated_at=now,
            updated_by=updated_by,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["channel_user_id"],
            set_={
                "is_tester": insert_stmt.excluded.is_tester,
                "note": insert_stmt.excluded.note,
                "updated_at": insert_stmt.excluded.updated_at,
                "updated_by": insert_stmt.excluded.updated_by,
            },
        ).returning(AllowlistEntryModel)
        row = (await self._session.execute(stmt)).scalar_one()
        return AllowlistEntry(
            id=row.id,
            channel_user_id=row.channel_user_id,
            is_tester=row.is_tester,
            note=row.note,
            created_at=row.created_at,
            updated_at=row.updated_at,
            updated_by=row.updated_by,
        )

    async def remove(self, channel_user_id: str) -> bool:
        stmt = (
            delete(AllowlistEntryModel)
            .where(AllowlistEntryModel.channel_user_id == channel_user_id)
            .returning(AllowlistEntryModel.id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None


class SqlAlchemySessionStateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self, channel: str, channel_user_id: str
    ) -> ChannelSessionState | None:
        stmt = select(ChannelSessionStateModel).where(
            ChannelSessionStateModel.channel == channel,
            ChannelSessionStateModel.channel_user_id == channel_user_id,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return ChannelSessionState(
            channel=row.channel,
            channel_user_id=row.channel_user_id,
            last_inbound_at=row.last_inbound_at,
            last_activity_at=row.last_activity_at,
            last_inbound_provider_msg_id=row.last_inbound_provider_msg_id,
            updated_at=row.updated_at,
        )

    async def upsert(self, state: ChannelSessionState) -> ChannelSessionState:
        now = datetime.now(UTC)
        insert_stmt = pg_insert(ChannelSessionStateModel).values(
            channel=state.channel,
            channel_user_id=state.channel_user_id,
            last_inbound_at=state.last_inbound_at,
            last_activity_at=state.last_activity_at,
            last_inbound_provider_msg_id=state.last_inbound_provider_msg_id,
            updated_at=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["channel", "channel_user_id"],
            set_={
                "last_inbound_at": insert_stmt.excluded.last_inbound_at,
                "last_activity_at": insert_stmt.excluded.last_activity_at,
                "last_inbound_provider_msg_id": (
                    insert_stmt.excluded.last_inbound_provider_msg_id
                ),
                "updated_at": insert_stmt.excluded.updated_at,
            },
        ).returning(ChannelSessionStateModel)
        row = (await self._session.execute(stmt)).scalar_one()
        return ChannelSessionState(
            channel=row.channel,
            channel_user_id=row.channel_user_id,
            last_inbound_at=row.last_inbound_at,
            last_activity_at=row.last_activity_at,
            last_inbound_provider_msg_id=row.last_inbound_provider_msg_id,
            updated_at=row.updated_at,
        )


class SqlAlchemyInboundDedupRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_if_new(
        self, channel: str, provider_message_id: str, received_at: datetime
    ) -> bool:
        stmt = (
            pg_insert(InboundDedupRecordModel)
            .values(
                channel=channel,
                provider_message_id=provider_message_id,
                received_at=received_at,
            )
            .on_conflict_do_nothing(index_elements=["channel", "provider_message_id"])
            .returning(InboundDedupRecordModel.provider_message_id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def prune_older_than(self, cutoff: datetime) -> int:
        stmt = delete(InboundDedupRecordModel).where(
            InboundDedupRecordModel.received_at < cutoff
        )
        res = await self._session.execute(stmt)
        return int(cast(CursorResult[Any], res).rowcount or 0)


class SqlAlchemyBurstRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def acquire_user_lock(self, channel: str, channel_user_id: str) -> None:
        lock_key = f"{channel}:{channel_user_id}"
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(lock_key)))
        )

    async def get_collecting_for_user(
        self, channel: str, channel_user_id: str
    ) -> BurstBuffer | None:
        stmt = select(BurstBufferModel).where(
            BurstBufferModel.channel == channel,
            BurstBufferModel.channel_user_id == channel_user_id,
            BurstBufferModel.status == BurstStatus.COLLECTING,
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        return _to_burst_buffer(row)

    async def create_buffer(self, buffer: BurstBuffer) -> BurstBuffer:
        now = datetime.now(UTC)
        model = BurstBufferModel(
            burst_id=buffer.burst_id,
            turn_id=buffer.turn_id,
            channel=buffer.channel,
            channel_user_id=buffer.channel_user_id,
            status=buffer.status,
            item_count=buffer.item_count,
            voice_count=buffer.voice_count,
            first_item_at=buffer.first_item_at,
            last_item_at=buffer.last_item_at,
            run_at=buffer.run_at,
            stt_started_at=buffer.stt_started_at,
            locked_until=buffer.locked_until,
            trace_id=buffer.trace_id,
            failure_reason=buffer.failure_reason,
            created_at=buffer.created_at or now,
            updated_at=buffer.updated_at or now,
        )
        self._session.add(model)
        await self._session.flush()
        return _to_burst_buffer(model)

    async def update_buffer(self, buffer: BurstBuffer) -> BurstBuffer:
        model = await self._session.get(BurstBufferModel, buffer.burst_id)
        if model is None:
            return await self.create_buffer(buffer)
        model.status = buffer.status
        model.item_count = buffer.item_count
        model.voice_count = buffer.voice_count
        model.last_item_at = buffer.last_item_at
        model.run_at = buffer.run_at
        model.stt_started_at = buffer.stt_started_at
        model.locked_until = buffer.locked_until
        model.failure_reason = buffer.failure_reason
        model.updated_at = datetime.now(UTC)
        await self._session.flush()
        return _to_burst_buffer(model)

    async def add_item(self, item: BurstItem) -> BurstItem:
        model = BurstItemModel(
            id=item.id,
            burst_id=item.burst_id,
            item_index=item.item_index,
            provider_message_id=item.provider_message_id,
            original_modality=item.original_modality,
            text=item.text,
            audio_media_id=item.audio_media_id,
            provider_media_id=item.provider_media_id,
            media_fetch_status=item.media_fetch_status,
            fetch_locked_until=item.fetch_locked_until,
            audio_duration_sec=item.audio_duration_sec,
            detected_language=item.detected_language,
            interactive_reply_json=item.interactive_reply_json,
            arrived_at=item.arrived_at,
        )
        self._session.add(model)
        await self._session.flush()
        return item

    async def claim_pending_voice_items(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[BurstItem]:
        stmt = (
            select(BurstItemModel)
            .where(
                BurstItemModel.media_fetch_status == "pending",
                or_(
                    BurstItemModel.fetch_locked_until.is_(None),
                    BurstItemModel.fetch_locked_until <= now,
                ),
            )
            .order_by(BurstItemModel.arrived_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        claimed: list[BurstItem] = []
        for row in rows:
            row.fetch_locked_until = lease_until
            claimed.append(_to_burst_item(row))
        await self._session.flush()
        return claimed

    async def update_item_media_fetch(
        self,
        item_id: str,
        *,
        status: str,
        audio_media_id: str | None,
        fetch_locked_until: datetime | None,
    ) -> None:
        stmt = (
            update(BurstItemModel)
            .where(BurstItemModel.id == item_id)
            .values(
                media_fetch_status=status,
                audio_media_id=audio_media_id,
                fetch_locked_until=fetch_locked_until,
            )
        )
        await self._session.execute(stmt)

    async def get_buffer_with_items(
        self, burst_id: str
    ) -> tuple[BurstBuffer | None, list[BurstItem]]:
        row = await self._session.get(BurstBufferModel, burst_id)
        if row is None:
            return None, []
        items_stmt = (
            select(BurstItemModel)
            .where(BurstItemModel.burst_id == burst_id)
            .order_by(BurstItemModel.item_index.asc())
        )
        item_rows = (await self._session.execute(items_stmt)).scalars().all()
        return _to_burst_buffer(row), [_to_burst_item(r) for r in item_rows]

    async def has_pending_voice_items(self, burst_id: str) -> bool:
        stmt = (
            select(BurstItemModel.id)
            .where(
                BurstItemModel.burst_id == burst_id,
                BurstItemModel.media_fetch_status == "pending",
            )
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def claim_due_bursts(
        self,
        *,
        now: datetime,
        stt_lease_until: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[tuple[BurstBuffer, list[BurstItem]]]:
        no_pending_items = ~exists(
            select(1).where(
                and_(
                    BurstItemModel.burst_id == BurstBufferModel.burst_id,
                    BurstItemModel.media_fetch_status == "pending",
                )
            )
        )
        collecting_due = and_(
            BurstBufferModel.status == BurstStatus.COLLECTING,
            BurstBufferModel.run_at <= now,
            or_(
                BurstBufferModel.locked_until.is_(None),
                BurstBufferModel.locked_until <= now,
            ),
            no_pending_items,
        )
        stale_cutoff = now - timedelta(seconds=stuck_timeout_sec)
        stale_transcribing = and_(
            BurstBufferModel.status == BurstStatus.TRANSCRIBING,
            BurstBufferModel.locked_until.is_not(None),
            BurstBufferModel.locked_until <= now,
            BurstBufferModel.stt_started_at.is_not(None),
            BurstBufferModel.stt_started_at > stale_cutoff,
        )
        stmt = (
            select(BurstBufferModel)
            .where(or_(collecting_due, stale_transcribing))
            .order_by(BurstBufferModel.run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        items_by_burst: dict[str, list[BurstItem]] = {}
        if rows:
            burst_ids = [row.burst_id for row in rows]
            items_stmt = (
                select(BurstItemModel)
                .where(BurstItemModel.burst_id.in_(burst_ids))
                .order_by(
                    BurstItemModel.burst_id.asc(), BurstItemModel.item_index.asc()
                )
            )
            for item_row in (await self._session.execute(items_stmt)).scalars().all():
                items_by_burst.setdefault(item_row.burst_id, []).append(
                    _to_burst_item(item_row)
                )

        results: list[tuple[BurstBuffer, list[BurstItem]]] = []
        for row in rows:
            items = items_by_burst.get(row.burst_id, [])
            has_failed_fetch = any(it.media_fetch_status == "failed" for it in items)
            if row.status == BurstStatus.COLLECTING and not has_failed_fetch:
                if row.voice_count > 0:
                    row.status = BurstStatus.TRANSCRIBING
                    row.stt_started_at = now
                row.locked_until = stt_lease_until
                row.updated_at = now
            elif row.status == BurstStatus.COLLECTING and has_failed_fetch:
                row.status = BurstStatus.FAILED
                row.failure_reason = "voice_store_error"
                row.locked_until = stt_lease_until
                row.updated_at = now
            elif row.status == BurstStatus.TRANSCRIBING:
                row.locked_until = stt_lease_until
                row.updated_at = now
            results.append((_to_burst_buffer(row), items))
        await self._session.flush()
        return results

    async def claim_stuck_transcribing_bursts(
        self,
        *,
        now: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[BurstBuffer]:
        cutoff = now - timedelta(seconds=stuck_timeout_sec)
        stmt = (
            select(BurstBufferModel)
            .where(
                BurstBufferModel.status == BurstStatus.TRANSCRIBING,
                BurstBufferModel.stt_started_at.is_not(None),
                BurstBufferModel.stt_started_at <= cutoff,
            )
            .order_by(BurstBufferModel.stt_started_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        claimed: list[BurstBuffer] = []
        for row in rows:
            row.status = BurstStatus.FAILED
            row.failure_reason = "stuck_voice_timeout"
            row.locked_until = None
            row.updated_at = now
            claimed.append(_to_burst_buffer(row))
        await self._session.flush()
        return claimed

    async def update_item_transcript(
        self,
        item_id: str,
        *,
        text: str,
        detected_language: str | None,
        audio_duration_sec: float | None,
    ) -> None:
        stmt = (
            update(BurstItemModel)
            .where(BurstItemModel.id == item_id)
            .values(
                text=text,
                detected_language=detected_language,
                audio_duration_sec=audio_duration_sec,
            )
        )
        await self._session.execute(stmt)

    async def prune_older_than(self, cutoff: datetime) -> int:
        stmt = delete(BurstBufferModel).where(
            BurstBufferModel.status.in_([BurstStatus.COMPLETED, BurstStatus.FAILED]),
            BurstBufferModel.created_at < cutoff,
        )
        res = await self._session.execute(stmt)
        return int(cast(CursorResult[Any], res).rowcount or 0)


class SqlAlchemyOutboundMessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def try_reserve_pending(self, record: OutboundMessage) -> bool:
        now = datetime.now(UTC)
        stmt = (
            pg_insert(OutboundMessageModel)
            .values(
                message_id=record.message_id,
                idempotency_key=record.idempotency_key,
                turn_id=record.turn_id,
                channel=record.channel,
                channel_user_id=record.channel_user_id,
                message_type=record.message_type,
                media_id=record.media_id,
                provider_message_id=record.provider_message_id,
                status=record.status,
                used_text_fallback=record.used_text_fallback,
                failure_reason=record.failure_reason,
                response_json=record.response_json,
                trace_id=record.trace_id,
                created_at=record.created_at or now,
                updated_at=record.updated_at or now,
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
            .returning(OutboundMessageModel.message_id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def get_by_idempotency_key(
        self, idempotency_key: str
    ) -> OutboundMessage | None:
        stmt = select(OutboundMessageModel).where(
            OutboundMessageModel.idempotency_key == idempotency_key
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_outbound_message(row) if row is not None else None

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
    ) -> None:
        stmt = (
            update(OutboundMessageModel)
            .where(OutboundMessageModel.message_id == message_id)
            .values(
                status=status,
                provider_message_id=provider_message_id,
                used_text_fallback=used_text_fallback,
                failure_reason=failure_reason,
                response_json=response_json,
                updated_at=updated_at,
            )
        )
        await self._session.execute(stmt)

    async def get_by_provider_message_id(
        self, channel: str, provider_message_id: str
    ) -> OutboundMessage | None:
        stmt = (
            select(OutboundMessageModel)
            .where(
                OutboundMessageModel.channel == channel,
                OutboundMessageModel.provider_message_id == provider_message_id,
            )
            .limit(1)
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_outbound_message(row) if row is not None else None

    async def update_delivery_status(
        self,
        message_id: str,
        *,
        status: str,
        failure_reason: str | None,
        updated_at: datetime,
    ) -> None:
        stmt = (
            update(OutboundMessageModel)
            .where(OutboundMessageModel.message_id == message_id)
            .values(
                status=status,
                failure_reason=failure_reason,
                updated_at=updated_at,
            )
        )
        await self._session.execute(stmt)

    async def prune_older_than(self, cutoff: datetime) -> int:
        stmt = delete(OutboundMessageModel).where(
            OutboundMessageModel.created_at < cutoff
        )
        res = await self._session.execute(stmt)
        return int(cast(CursorResult[Any], res).rowcount or 0)


class SqlAlchemyOutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def enqueue(self, event: OutboxEvent) -> OutboxEvent:
        now = datetime.now(UTC)
        model = CallbackOutboxModel(
            event_id=event.event_id,
            event_type=event.event_type,
            target_path=event.target_path,
            payload_json=event.payload_json,
            trace_id=event.trace_id,
            turn_id=event.turn_id,
            status=event.status,
            attempts=event.attempts,
            run_at=event.run_at or now,
            locked_until=event.locked_until,
            last_error=event.last_error,
            created_at=event.created_at or now,
        )
        self._session.add(model)
        await self._session.flush()
        return _to_outbox_event(model)

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[OutboxEvent]:
        stmt = (
            select(CallbackOutboxModel)
            .where(
                CallbackOutboxModel.status == OutboxStatus.PENDING,
                CallbackOutboxModel.run_at <= now,
                or_(
                    CallbackOutboxModel.locked_until.is_(None),
                    CallbackOutboxModel.locked_until <= now,
                ),
            )
            .order_by(CallbackOutboxModel.run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        claimed: list[OutboxEvent] = []
        for row in rows:
            row.locked_until = lease_until
            claimed.append(_to_outbox_event(row))
        await self._session.flush()
        return claimed

    async def mark_delivered(self, event_id: str) -> None:
        stmt = (
            update(CallbackOutboxModel)
            .where(CallbackOutboxModel.event_id == event_id)
            .values(status=OutboxStatus.DELIVERED, locked_until=None)
        )
        await self._session.execute(stmt)

    async def mark_retry(
        self,
        event_id: str,
        *,
        attempts: int,
        run_at: datetime,
        last_error: str,
    ) -> None:
        stmt = (
            update(CallbackOutboxModel)
            .where(CallbackOutboxModel.event_id == event_id)
            .values(
                status=OutboxStatus.PENDING,
                attempts=attempts,
                run_at=run_at,
                locked_until=None,
                last_error=last_error,
            )
        )
        await self._session.execute(stmt)

    async def mark_dead_letter(
        self,
        event_id: str,
        *,
        attempts: int,
        last_error: str,
    ) -> None:
        stmt = (
            update(CallbackOutboxModel)
            .where(CallbackOutboxModel.event_id == event_id)
            .values(
                status=OutboxStatus.DEAD_LETTER,
                attempts=attempts,
                locked_until=None,
                last_error=last_error,
            )
        )
        await self._session.execute(stmt)

    async def count_by_status(self) -> dict[str, int]:
        stmt = select(
            CallbackOutboxModel.status, func.count(CallbackOutboxModel.event_id)
        ).group_by(CallbackOutboxModel.status)
        rows = (await self._session.execute(stmt)).all()
        return {str(status): int(count) for status, count in rows}

    async def prune_older_than(self, cutoff: datetime) -> int:
        stmt = delete(CallbackOutboxModel).where(
            CallbackOutboxModel.status.in_(
                [OutboxStatus.DELIVERED, OutboxStatus.DEAD_LETTER]
            ),
            CallbackOutboxModel.created_at < cutoff,
        )
        res = await self._session.execute(stmt)
        return int(cast(CursorResult[Any], res).rowcount or 0)


class SqlAlchemyNoticeCooldownRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_last_sent_at(
        self, channel: str, channel_user_id: str, notice_category: str
    ) -> datetime | None:
        stmt = select(NoticeCooldownModel.last_sent_at).where(
            NoticeCooldownModel.channel == channel,
            NoticeCooldownModel.channel_user_id == channel_user_id,
            NoticeCooldownModel.notice_category == notice_category,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def upsert_last_sent_at(
        self,
        channel: str,
        channel_user_id: str,
        notice_category: str,
        last_sent_at: datetime,
    ) -> None:
        insert_stmt = pg_insert(NoticeCooldownModel).values(
            channel=channel,
            channel_user_id=channel_user_id,
            notice_category=notice_category,
            last_sent_at=last_sent_at,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["channel", "channel_user_id", "notice_category"],
            set_={"last_sent_at": insert_stmt.excluded.last_sent_at},
        )
        await self._session.execute(stmt)


class SqlAlchemyConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_all(self) -> dict[str, Any]:
        stmt = select(ServiceConfigModel.key, ServiceConfigModel.value_json)
        rows = (await self._session.execute(stmt)).all()
        return {str(row.key): row.value_json for row in rows}

    async def set_many(
        self, updates: dict[str, Any], updated_by: str
    ) -> dict[str, Any]:
        if updates:
            now = datetime.now(UTC)
            rows = [
                {
                    "key": key,
                    "value_json": value,
                    "updated_at": now,
                    "updated_by": updated_by,
                }
                for key, value in updates.items()
            ]
            insert_stmt = pg_insert(ServiceConfigModel).values(rows)
            stmt = insert_stmt.on_conflict_do_update(
                index_elements=["key"],
                set_={
                    "value_json": insert_stmt.excluded.value_json,
                    "updated_at": insert_stmt.excluded.updated_at,
                    "updated_by": insert_stmt.excluded.updated_by,
                },
            )
            await self._session.execute(stmt)
        return await self.get_all()


def _to_burst_buffer(model: BurstBufferModel) -> BurstBuffer:
    return BurstBuffer(
        burst_id=model.burst_id,
        turn_id=model.turn_id,
        channel=model.channel,
        channel_user_id=model.channel_user_id,
        status=model.status,
        item_count=model.item_count,
        voice_count=model.voice_count,
        first_item_at=model.first_item_at,
        last_item_at=model.last_item_at,
        run_at=model.run_at,
        trace_id=model.trace_id,
        stt_started_at=model.stt_started_at,
        locked_until=model.locked_until,
        failure_reason=model.failure_reason,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_burst_item(model: BurstItemModel) -> BurstItem:
    return BurstItem(
        id=model.id,
        burst_id=model.burst_id,
        item_index=model.item_index,
        provider_message_id=model.provider_message_id,
        original_modality=model.original_modality,
        arrived_at=model.arrived_at,
        text=model.text,
        audio_media_id=model.audio_media_id,
        provider_media_id=model.provider_media_id,
        media_fetch_status=model.media_fetch_status,
        fetch_locked_until=model.fetch_locked_until,
        audio_duration_sec=model.audio_duration_sec,
        detected_language=model.detected_language,
        interactive_reply_json=model.interactive_reply_json,
    )


def _to_outbound_message(model: OutboundMessageModel) -> OutboundMessage:
    return OutboundMessage(
        message_id=model.message_id,
        idempotency_key=model.idempotency_key,
        turn_id=model.turn_id,
        channel=model.channel,
        channel_user_id=model.channel_user_id,
        message_type=model.message_type,
        media_id=model.media_id,
        provider_message_id=model.provider_message_id,
        status=model.status,
        used_text_fallback=model.used_text_fallback,
        failure_reason=model.failure_reason,
        response_json=model.response_json,
        trace_id=model.trace_id,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _to_outbox_event(model: CallbackOutboxModel) -> OutboxEvent:
    return OutboxEvent(
        event_id=model.event_id,
        event_type=model.event_type,
        target_path=model.target_path,
        payload_json=model.payload_json,
        trace_id=model.trace_id,
        turn_id=model.turn_id,
        status=model.status,
        attempts=model.attempts,
        run_at=model.run_at,
        locked_until=model.locked_until,
        last_error=model.last_error,
        created_at=model.created_at,
    )


async def check_database_ready(session: AsyncSession) -> bool:
    """Execute lightweight SELECT 1 readiness check."""
    res = await session.execute(text("SELECT 1"))
    return res.scalar_one_or_none() == 1
