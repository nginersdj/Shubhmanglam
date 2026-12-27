"""Async SQLAlchemy repository implementations for db_gateway."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from shared.ids import generate_id
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from messaging_gateway.adapters.db.models import (
    AllowlistEntryModel,
    BlocklistEntryModel,
    BurstBufferModel,
    BurstItemModel,
    ChannelSessionStateModel,
    InboundDedupRecordModel,
    NoticeCooldownModel,
    ServiceConfigModel,
)
from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    BurstBuffer,
    BurstItem,
    ChannelSessionState,
)
from messaging_gateway.domain.state_machine import BurstStatus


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


async def check_database_ready(session: AsyncSession) -> bool:
    """Execute lightweight SELECT 1 readiness check."""
    res = await session.execute(text("SELECT 1"))
    return res.scalar_one_or_none() == 1
