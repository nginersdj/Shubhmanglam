"""Async SQLAlchemy outbound message and outbox repository implementations."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import (
    CursorResult,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from messaging_gateway.adapters.db.models import (
    CallbackOutboxModel,
    OutboundMessageModel,
)
from messaging_gateway.domain.entities import (
    OutboundMessage,
    OutboxEvent,
)
from messaging_gateway.domain.state_machine import OutboxStatus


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
