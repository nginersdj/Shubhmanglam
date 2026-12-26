"""ProcessTurnUseCase: claims next due turn per user with stale lease recovery."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from conversation_brain.application.dto import ProcessTurnResult
from conversation_brain.domain.entities import (
    ConversationState,
    TurnQueueItem,
    UserAccount,
)
from conversation_brain.domain.priority_gates import (
    GateDecision,
    evaluate_priority_gates,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    TurnStatus,
)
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
        """Evaluate priority gates, persist state, send gate reply, and continue."""
        now = self._clock()
        text, interactive_reply = _extract_turn_input(item.payload_json)
        abuse_handover_strikes = int(
            await self._config_store.get("abuse_handover_strikes")
        )
        abuse_window_hours = int(await self._config_store.get("abuse_window_hours"))

        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(item.user_id)
            state = await uow.states.get_for_update(item.user_id)
            if user is None or state is None:
                return

            decision = evaluate_priority_gates(
                user=user,
                state=state,
                text=text,
                now=now,
                interactive_reply=interactive_reply,
                abuse_handover_strikes=abuse_handover_strikes,
                abuse_window_hours=abuse_window_hours,
            )
            _apply_gate_mutations(user=user, state=state, decision=decision)

            if decision.should_continue:
                self._continue_after_gates(
                    user=user,
                    state=state,
                    text=decision.replay_text or text,
                    item=item,
                )

            await uow.users.save(user)
            await uow.states.save(state)
            await uow.commit()

        logger.info(
            "turn_gate_evaluated",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=item.user_id,
            status=decision.action,
        )

        if decision.emit_alert and decision.alert_category:
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="warning",
                    category=decision.alert_category,
                    message=decision.alert_message or decision.action,
                    context={
                        "turn_id": item.turn_id,
                        "user_id": item.user_id,
                        "trace_id": item.trace_id,
                        "action": decision.action,
                    },
                )
            )

        if decision.reply_text is not None:
            await self._gateway_client.send_message(
                channel=item.channel,
                channel_user_id=item.channel_user_id,
                message_type="text",
                idempotency_key=f"msg:{item.turn_id}:gate:a1",
                text=decision.reply_text,
                turn_id=item.turn_id,
            )

    def _continue_after_gates(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        text: str,
        item: TurnQueueItem,
    ) -> None:
        """Downstream handoff hook (extended in P7/P8)."""
        _ = (text, item)
        if (
            user.consent_status == ConsentStatus.ACCEPTED
            and state.stage == FlowStage.ONBOARDING
        ):
            state.stage = FlowStage.BIRTH_COLLECTION


def _extract_turn_input(
    payload_json: dict[str, Any],
) -> tuple[str, dict[str, Any] | None]:
    items = payload_json.get("items")
    if not isinstance(items, list):
        return "", None
    texts: list[str] = []
    interactive_reply: dict[str, Any] | None = None
    for entry in items:
        if not isinstance(entry, dict):
            continue
        raw_text = entry.get("text")
        if isinstance(raw_text, str) and raw_text.strip():
            texts.append(raw_text.strip())
        ir = entry.get("interactive_reply")
        if isinstance(ir, dict):
            interactive_reply = ir
    return "\n".join(texts), interactive_reply


def _apply_gate_mutations(
    *,
    user: UserAccount,
    state: ConversationState,
    decision: GateDecision,
) -> None:
    if decision.new_is_opted_out is not None:
        user.is_opted_out = decision.new_is_opted_out
    if decision.new_opted_out_at is not None:
        user.opted_out_at = decision.new_opted_out_at
    if decision.new_reply_mode is not None:
        user.reply_mode = decision.new_reply_mode
    if decision.new_abuse_strike_count is not None:
        user.abuse_strike_count = decision.new_abuse_strike_count
    if decision.new_abuse_last_strike_at is not None:
        user.abuse_last_strike_at = decision.new_abuse_last_strike_at
    if decision.new_abuse_paused is not None:
        user.abuse_paused = decision.new_abuse_paused
    if decision.new_consent_status is not None:
        user.consent_status = decision.new_consent_status
    if decision.new_consent_accepted_at is not None:
        user.consent_accepted_at = decision.new_consent_accepted_at
    if decision.new_consent_declined_at is not None:
        user.consent_declined_at = decision.new_consent_declined_at
    if decision.set_held_first_message is not None:
        user.held_first_message = decision.set_held_first_message
    if decision.clear_held_first_message:
        user.held_first_message = None
    if decision.new_last_angry_alert_at is not None:
        state.last_angry_alert_at = decision.new_last_angry_alert_at
