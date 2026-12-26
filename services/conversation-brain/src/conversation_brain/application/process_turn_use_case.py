"""ProcessTurnUseCase: claims next due turn per user with stale lease recovery."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from conversation_brain.application.dto import ProcessTurnResult
from conversation_brain.domain.entities import TurnQueueItem
from conversation_brain.domain.state_machine import TurnStatus
from conversation_brain.ports.clients import (
    LlmClient,
    MessagingGatewayClient,
    VoiceSpeechClient,
)
from conversation_brain.ports.repositories import BrainUnitOfWork

TURN_LEASE_SECONDS = 120
MAX_TURN_ATTEMPTS = 3

logger = get_logger("conversation_brain.application.process_turn")


class ProcessTurnUseCase:
    """Claims next due turn per user and processes it with lease recovery."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore,
        llm_client: LlmClient | None = None,
        voice_client: VoiceSpeechClient | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._alert_sink = alert_sink
        self._config_store = config_store
        self._llm_client = llm_client
        self._voice_client = voice_client
        self._clock = clock

    async def claim_and_process_next(self) -> ProcessTurnResult | None:
        now = self._clock()

        async with self._uow_factory() as uow:
            item = await uow.turn_queue.claim_next_due(
                now=now,
                lease_seconds=TURN_LEASE_SECONDS,
            )
            if item is None:
                return None

            state = await uow.states.get_for_update(item.user_id)
            if item.attempts > MAX_TURN_ATTEMPTS:
                item.status = TurnStatus.FAILED
                item.locked_until = None
                item.processed_at = now
                await uow.turn_queue.save(item)
                if state is not None:
                    state.active_turn_id = None
                    state.active_turn_locked_until = None
                    state.active_turn_is_paid = False
                    await uow.states.save(state)
                await uow.commit()

                await self._alert_sink.emit(
                    AlertPayload(
                        service="conversation-brain",
                        severity="error",
                        category="turn_processing_failed",
                        message="Turn exceeded maximum processing attempts",
                        context={
                            "turn_id": item.turn_id,
                            "user_id": item.user_id,
                            "trace_id": item.trace_id,
                            "attempts": item.attempts,
                        },
                    )
                )
                logger.warning(
                    "turn_max_attempts_exceeded",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=item.user_id,
                    status="failed",
                )
                return ProcessTurnResult(
                    turn_id=item.turn_id,
                    user_id=item.user_id,
                    status=TurnStatus.FAILED.value,
                )

            if state is not None:
                state.active_turn_id = item.turn_id
                state.active_turn_locked_until = item.locked_until
                state.suppress_delivery = False
                await uow.states.save(state)
            await uow.commit()

        try:
            await self._handle_claimed_turn(item)
        except Exception as exc:
            failed_now = self._clock()
            terminal = item.attempts >= MAX_TURN_ATTEMPTS
            async with self._uow_factory() as uow:
                state = await uow.states.get_for_update(item.user_id)
                if terminal:
                    item.status = TurnStatus.FAILED
                    item.locked_until = None
                    item.processed_at = failed_now
                    if state is not None:
                        state.active_turn_id = None
                        state.active_turn_locked_until = None
                        state.active_turn_is_paid = False
                        await uow.states.save(state)
                else:
                    item.locked_until = failed_now
                await uow.turn_queue.save(item)
                await uow.commit()

            if terminal:
                await self._alert_sink.emit(
                    AlertPayload(
                        service="conversation-brain",
                        severity="error",
                        category="turn_processing_failed",
                        message=f"Turn processing failed: {type(exc).__name__}",
                        context={
                            "turn_id": item.turn_id,
                            "user_id": item.user_id,
                            "trace_id": item.trace_id,
                            "attempts": item.attempts,
                        },
                    )
                )
                return ProcessTurnResult(
                    turn_id=item.turn_id,
                    user_id=item.user_id,
                    status=TurnStatus.FAILED.value,
                )
            raise

        completed_now = self._clock()
        async with self._uow_factory() as uow:
            item.status = TurnStatus.COMPLETED
            item.locked_until = None
            item.processed_at = completed_now
            await uow.turn_queue.save(item)
            state = await uow.states.get_for_update(item.user_id)
            if state is not None and state.active_turn_id == item.turn_id:
                state.active_turn_id = None
                state.active_turn_locked_until = None
                state.active_turn_is_paid = False
                await uow.states.save(state)
            await uow.commit()

        logger.info(
            "turn_completed",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=item.user_id,
            status="completed",
        )
        return ProcessTurnResult(
            turn_id=item.turn_id,
            user_id=item.user_id,
            status=TurnStatus.COMPLETED.value,
        )

    async def _handle_claimed_turn(self, item: TurnQueueItem) -> None:
        """Channel-neutral turn handler hook (extended in Task 3.1b and P7/P8)."""
        _ = item
