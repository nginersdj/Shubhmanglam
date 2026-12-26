"""DispatchOutboxBatchUseCase: durable callback delivery with exponential backoff."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.envelope import SignalEnvelope

from orders_payments.application._helpers import utc_now
from orders_payments.application.dto import DispatchOutboxBatchResult
from orders_payments.domain.entities import CallbackOutboxEntry, OutboxStatus
from orders_payments.domain.ledger_rules import compute_outbox_backoff_seconds
from orders_payments.ports.clients import (
    CallbackDeliveryError,
    ConversationBrainCallbackClient,
)
from orders_payments.ports.repositories import OrdersUnitOfWork

_CLAIM_LOCK_TTL = timedelta(seconds=60)
_TRANSIENT_ALERT_THRESHOLD = 3


class DispatchOutboxBatchUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        callback_client: ConversationBrainCallbackClient,
        *,
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._callback_client = callback_client
        self._alert_sink = alert_sink
        self._clock = clock

    async def execute(self, *, limit: int = 50) -> DispatchOutboxBatchResult:
        now = self._clock()
        async with self._uow_factory() as uow:
            claimed = await uow.outbox.claim_due_batch(
                now=now,
                lock_until=now + _CLAIM_LOCK_TTL,
                limit=limit,
            )
            await uow.commit()

        delivered_count = 0
        retried_count = 0
        failed_permanent_count = 0

        for entry in claimed:
            outcome = await self._deliver_one(entry)
            if outcome == OutboxStatus.DELIVERED:
                delivered_count += 1
            elif outcome == OutboxStatus.FAILED_RETRY:
                retried_count += 1
            else:
                failed_permanent_count += 1

        return DispatchOutboxBatchResult(
            claimed_count=len(claimed),
            delivered_count=delivered_count,
            retried_count=retried_count,
            failed_permanent_count=failed_permanent_count,
        )

    async def _deliver_one(self, entry: CallbackOutboxEntry) -> OutboxStatus:
        envelope = SignalEnvelope[dict[str, Any]](
            schema_version="1.0",
            event_id=entry.event_id,
            event_type=entry.event_type,
            occurred_at=entry.created_at,
            trace_id=entry.trace_id,
            turn_id=entry.turn_id,
            payload=dict(entry.payload_json),
        )
        alert_to_emit: AlertPayload | None = None
        now = self._clock()

        try:
            if entry.event_type == "credits.released":
                await self._callback_client.send_credits_released(envelope)
            elif entry.event_type == "payment.confirmed":
                await self._callback_client.send_payment_confirmed(envelope)
            else:
                raise CallbackDeliveryError(
                    f"Unsupported outbox event_type: {entry.event_type}",
                    status_code=None,
                    is_transient=False,
                )
        except CallbackDeliveryError as exc:
            entry.attempts += 1
            entry.locked_until = None
            entry.last_error = str(exc)
            entry.updated_at = now

            if exc.is_transient:
                backoff_sec = compute_outbox_backoff_seconds(entry.attempts)
                entry.status = OutboxStatus.FAILED_RETRY
                entry.run_at = now + timedelta(seconds=backoff_sec)
                if entry.attempts >= _TRANSIENT_ALERT_THRESHOLD:
                    alert_to_emit = AlertPayload(
                        service="orders-payments",
                        severity="warning",
                        category="outbox_callback_retry_failed",
                        message=(
                            f"Outbox callback {entry.event_id} failed transiently "
                            f"(attempt {entry.attempts})"
                        ),
                        context={
                            "outbox_id": entry.id,
                            "event_id": entry.event_id,
                            "event_type": entry.event_type,
                            "attempts": entry.attempts,
                            "status_code": exc.status_code,
                        },
                    )
            else:
                entry.status = OutboxStatus.FAILED_PERMANENT
                alert_to_emit = AlertPayload(
                    service="orders-payments",
                    severity="critical",
                    category="outbox_callback_retry_failed",
                    message=(
                        f"Outbox callback {entry.event_id} failed permanently "
                        f"(HTTP {exc.status_code})"
                    ),
                    context={
                        "outbox_id": entry.id,
                        "event_id": entry.event_id,
                        "event_type": entry.event_type,
                        "attempts": entry.attempts,
                        "status_code": exc.status_code,
                    },
                )
        else:
            entry.status = OutboxStatus.DELIVERED
            entry.locked_until = None
            entry.last_error = None
            entry.updated_at = now

        async with self._uow_factory() as uow:
            await uow.outbox.save(entry)
            await uow.commit()

        if alert_to_emit is not None and self._alert_sink is not None:
            await self._alert_sink.emit(alert_to_emit)

        return entry.status
