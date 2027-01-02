"""Async SQLAlchemy repository implementations for db_gateway."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from shared.ids import generate_id
from sqlalchemy import (
    CursorResult,
    delete,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from messaging_gateway.adapters.db.models import (
    AllowlistEntryModel,
    BlocklistEntryModel,
    ChannelSessionStateModel,
    InboundDedupRecordModel,
    NoticeCooldownModel,
    ServiceConfigModel,
)
from messaging_gateway.domain.entities import (
    AllowlistEntry,
    BlocklistEntry,
    ChannelSessionState,
)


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


async def check_database_ready(session: AsyncSession) -> bool:
    """Execute lightweight SELECT 1 readiness check."""
    res = await session.execute(text("SELECT 1"))
    return res.scalar_one_or_none() == 1
