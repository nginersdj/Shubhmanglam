"""Async SQLAlchemy burst repository implementation for db_gateway."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import (
    CursorResult,
    Select,
    and_,
    delete,
    exists,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from messaging_gateway.adapters.db.models import (
    BurstBufferModel,
    BurstItemModel,
)
from messaging_gateway.domain.entities import (
    BurstBuffer,
    BurstItem,
)
from messaging_gateway.domain.state_machine import BurstStatus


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

    async def claim_due_bursts(
        self,
        *,
        now: datetime,
        stt_lease_until: datetime,
        stuck_timeout_sec: int,
        limit: int,
    ) -> list[tuple[BurstBuffer, list[BurstItem]]]:
        stmt = _build_due_bursts_stmt(
            now=now,
            stuck_timeout_sec=stuck_timeout_sec,
            limit=limit,
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        items_by_burst = await _load_items_by_burst(
            self._session, [row.burst_id for row in rows]
        )

        results: list[tuple[BurstBuffer, list[BurstItem]]] = []
        for row in rows:
            items = items_by_burst.get(row.burst_id, [])
            _apply_burst_claim(row, items, now=now, stt_lease_until=stt_lease_until)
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


def _build_due_bursts_stmt(
    *,
    now: datetime,
    stuck_timeout_sec: int,
    limit: int,
) -> Select[BurstBufferModel]:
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
    return (
        select(BurstBufferModel)
        .where(or_(collecting_due, stale_transcribing))
        .order_by(BurstBufferModel.run_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )


async def _load_items_by_burst(
    session: AsyncSession, burst_ids: list[str]
) -> dict[str, list[BurstItem]]:
    if not burst_ids:
        return {}
    items_stmt = (
        select(BurstItemModel)
        .where(BurstItemModel.burst_id.in_(burst_ids))
        .order_by(BurstItemModel.burst_id.asc(), BurstItemModel.item_index.asc())
    )
    items_by_burst: dict[str, list[BurstItem]] = {}
    for item_row in (await session.execute(items_stmt)).scalars().all():
        items_by_burst.setdefault(item_row.burst_id, []).append(
            _to_burst_item(item_row)
        )
    return items_by_burst


def _apply_burst_claim(
    row: BurstBufferModel,
    items: list[BurstItem],
    *,
    now: datetime,
    stt_lease_until: datetime,
) -> None:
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
