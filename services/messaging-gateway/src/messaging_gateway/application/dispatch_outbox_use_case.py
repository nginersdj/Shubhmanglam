"""DispatchOutboxUseCase — delivers callback_outbox SignalEnvelopes to Brain."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from shared.alerts import AlertPayload, AlertSink
from shared.logging import bind_log_context, get_logger

from messaging_gateway.domain.rules import compute_outbox_backoff_sec
from messaging_gateway.ports.clients import ConversationBrainClient
from messaging_gateway.ports.repositories import WorkerGatewayUnitOfWork

logger = get_logger("messaging_gateway.dispatch_outbox")

_OUTBOX_LEASE_SEC = 30


class DispatchOutboxUseCase:
    """Dispatches pending callback_outbox SignalEnvelopes to conversation-brain."""

    def __init__(
        self,
        uow_factory: Callable[[], WorkerGatewayUnitOfWork],
        brain_client: ConversationBrainClient,
        alert_sink: AlertSink | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        max_attempts: int = 10,
    ) -> None:
        self._uow_factory = uow_factory
        self._brain_client = brain_client
        self._alert_sink = alert_sink
        self._clock = clock or (lambda: datetime.now(UTC))
        self._max_attempts = max_attempts

    async def execute(self, *, batch_size: int = 10) -> int:
        """Alias for execute_once()."""
        return await self.execute_once(batch_size=batch_size)

    async def execute_once(self, *, batch_size: int = 10) -> int:
        """Claim due outbox events and deliver them to conversation-brain."""
        now = self._clock()
        lease_until = now + timedelta(seconds=_OUTBOX_LEASE_SEC)

        async with self._uow_factory() as uow:
            claimed = await uow.outbox.claim_due(
                now=now, lease_until=lease_until, limit=batch_size
            )
            await uow.commit()

        for event in claimed:
            bind_log_context(trace_id=event.trace_id, turn_id=event.turn_id)
            result = await self._brain_client.deliver_signal(
                target_path=event.target_path,
                payload_json=event.payload_json,
                event_id=event.event_id,
                trace_id=event.trace_id,
                turn_id=event.turn_id,
            )

            dead_lettered = False
            error_msg = result.error_message or f"http_{result.status_code}"
            next_attempts = event.attempts + 1
            after_now = self._clock()

            async with self._uow_factory() as uow:
                if result.ok:
                    await uow.outbox.mark_delivered(event.event_id)
                elif result.permanent_error or next_attempts >= self._max_attempts:
                    await uow.outbox.mark_dead_letter(
                        event.event_id,
                        attempts=next_attempts,
                        last_error=error_msg,
                    )
                    dead_lettered = True
                else:
                    backoff = compute_outbox_backoff_sec(next_attempts)
                    await uow.outbox.mark_retry(
                        event.event_id,
                        attempts=next_attempts,
                        run_at=after_now + timedelta(seconds=backoff),
                        last_error=error_msg,
                    )
                await uow.commit()

            if result.ok:
                logger.info(
                    "outbox_delivered",
                    trace_id=event.trace_id,
                    turn_id=event.turn_id,
                    event_id=event.event_id,
                    event_type=event.event_type,
                    status="delivered",
                )
            elif dead_lettered:
                logger.error(
                    "outbox_dead_letter",
                    trace_id=event.trace_id,
                    turn_id=event.turn_id,
                    event_id=event.event_id,
                    event_type=event.event_type,
                    attempts=next_attempts,
                    error=error_msg,
                    status="dead_letter",
                )
                if self._alert_sink is not None:
                    await self._alert_sink.emit(
                        AlertPayload(
                            service="messaging-gateway",
                            severity="critical",
                            category="brain_callback_dead_letter",
                            message=(
                                f"Callback outbox dead-lettered for "
                                f"{event.event_type}: {error_msg}"
                            ),
                            context={
                                "event_id": event.event_id,
                                "event_type": event.event_type,
                                "trace_id": event.trace_id,
                                "turn_id": event.turn_id,
                                "attempts": next_attempts,
                            },
                        )
                    )
            else:
                logger.warning(
                    "outbox_retry_scheduled",
                    trace_id=event.trace_id,
                    turn_id=event.turn_id,
                    event_id=event.event_id,
                    event_type=event.event_type,
                    attempts=next_attempts,
                    error=error_msg,
                    status="pending",
                )

        return len(claimed)
