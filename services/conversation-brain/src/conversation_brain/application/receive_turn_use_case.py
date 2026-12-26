"""ReceiveTurnUseCase: dedup, pre-queue Crisis Gate, delayed job cancel & enqueue."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.application.dto import ReceiveTurnCommand, ReceiveTurnResult
from conversation_brain.domain.crisis_gate import (
    CrisisResult,
    build_crisis_helpline_message,
    classify_crisis,
)
from conversation_brain.domain.entities import (
    ChatMessage,
    ConversationState,
    CrisisCheckInJob,
    HoldSettlementOutboxItem,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    CrisisCategory,
    CrisisJobStatus,
    OutboxAction,
    OutboxStatus,
    TurnDisposition,
    TurnStatus,
)
from conversation_brain.ports.clients import MessagingGatewayClient
from conversation_brain.ports.repositories import BrainUnitOfWork

_WAIT_NOTICE_COOLDOWN = timedelta(minutes=5)
_CRISIS_CHECKIN_DELAY = timedelta(minutes=30)
_WAIT_NOTICE_TEXT = (
    "Pandit ji aapke uttar ki taiyari kar rahe hain, kripya thoda intezaar karein."
)

logger = get_logger("conversation_brain.application.receive_turn")


def _serialize_command_payload(command: ReceiveTurnCommand) -> dict[str, Any]:
    return {
        "turn_id": command.turn_id,
        "channel": command.channel,
        "channel_user_id": command.channel_user_id,
        "is_burst_combined": command.is_burst_combined,
        "received_at": command.received_at.isoformat(),
        "items": [
            {
                "item_index": item.item_index,
                "original_modality": item.original_modality,
                "text": item.text,
                "detected_language": item.detected_language,
                "audio_media_id": item.audio_media_id,
                "audio_duration_sec": item.audio_duration_sec,
                "interactive_reply": item.interactive_reply,
                "arrived_at": item.arrived_at.isoformat(),
            }
            for item in command.items
        ],
    }


class ReceiveTurnUseCase:
    """Dedup -> Pre-queue Crisis Gate -> Cancel delayed jobs -> Enqueue."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._alert_sink = alert_sink
        self._config_store = config_store
        self._clock = clock

    async def execute(self, command: ReceiveTurnCommand) -> ReceiveTurnResult:
        now = self._clock()
        combined_text = "\n".join(item.text for item in command.items)
        crisis = classify_crisis(combined_text)
        payload_json = _serialize_command_payload(command)

        helpline_text: str | None = None
        if crisis.is_crisis:
            raw_helplines = await self._config_store.get("crisis_helplines")
            helplines = raw_helplines if isinstance(raw_helplines, dict) else None
            helpline_text = build_crisis_helpline_message(crisis.category, helplines)

        should_send_wait_notice = False
        user_id: str

        async with self._uow_factory() as uow:
            existing = await uow.turn_queue.get(command.turn_id)
            if existing is not None:
                return self._deduplicated_result(command, existing.user_id)

            user_id, state = await self._ensure_user_context(uow, command, now)

            status = (
                TurnStatus.CRISIS_BYPASSED if crisis.is_crisis else TurnStatus.QUEUED
            )
            inserted = await uow.turn_queue.insert_if_absent(
                TurnQueueItem(
                    turn_id=command.turn_id,
                    user_id=user_id,
                    channel=command.channel,
                    channel_user_id=command.channel_user_id,
                    payload_json=payload_json,
                    trace_id=command.trace_id,
                    status=status,
                    created_at=now,
                    processed_at=now if crisis.is_crisis else None,
                )
            )
            if not inserted:
                return self._deduplicated_result(command, user_id)

            if crisis.is_crisis:
                await self._persist_crisis_side_effects(
                    uow=uow,
                    command=command,
                    user_id=user_id,
                    state=state,
                    crisis=crisis,
                    combined_text=combined_text,
                    helpline_text=helpline_text,
                    now=now,
                )
            else:
                should_send_wait_notice = await self._persist_normal_side_effects(
                    uow=uow,
                    user_id=user_id,
                    state=state,
                    now=now,
                )

            await uow.commit()

        if crisis.is_crisis:
            return await self._dispatch_crisis_response(
                command=command,
                user_id=user_id,
                crisis=crisis,
                helpline_text=helpline_text or "",
            )

        if should_send_wait_notice:
            await self._gateway_client.send_message(
                channel=command.channel,
                channel_user_id=command.channel_user_id,
                message_type="text",
                idempotency_key=f"msg:{command.turn_id}:wait:a1",
                text=_WAIT_NOTICE_TEXT,
                turn_id=command.turn_id,
            )

        logger.info(
            "turn_queued",
            trace_id=command.trace_id,
            turn_id=command.turn_id,
            user_id=user_id,
            status="queued",
        )
        return ReceiveTurnResult(
            turn_id=command.turn_id,
            user_id=user_id,
            status="Success",
            disposition=TurnDisposition.QUEUED,
        )

    def _deduplicated_result(
        self,
        command: ReceiveTurnCommand,
        user_id: str,
    ) -> ReceiveTurnResult:
        logger.info(
            "turn_deduplicated",
            trace_id=command.trace_id,
            turn_id=command.turn_id,
            user_id=user_id,
            status="Duplicate Turn",
        )
        return ReceiveTurnResult(
            turn_id=command.turn_id,
            user_id=user_id,
            status="Duplicate Turn",
            disposition=TurnDisposition.DEDUPLICATED,
        )

    async def _ensure_user_context(
        self,
        uow: BrainUnitOfWork,
        command: ReceiveTurnCommand,
        now: datetime,
    ) -> tuple[str, ConversationState]:
        user = await uow.users.get_by_channel_user(
            command.channel,
            command.channel_user_id,
        )
        if user is None:
            user = await uow.users.create(
                UserAccount(
                    user_id=generate_id("usr_"),
                    channel=command.channel,
                    channel_user_id=command.channel_user_id,
                    created_at=now,
                    updated_at=now,
                )
            )
        user_id = user.user_id

        state = await uow.states.get_for_update(user_id)
        if state is None:
            state = await uow.states.create(
                ConversationState(user_id=user_id, updated_at=now)
            )

        if await uow.memories.get(user_id) is None:
            await uow.memories.create(
                UserLongTermMemory(user_id=user_id, updated_at=now)
            )

        return user_id, state

    async def _persist_crisis_side_effects(
        self,
        *,
        uow: BrainUnitOfWork,
        command: ReceiveTurnCommand,
        user_id: str,
        state: ConversationState,
        crisis: CrisisResult,
        combined_text: str,
        helpline_text: str | None,
        now: datetime,
    ) -> None:
        if state.active_hold_id is not None:
            await uow.hold_settlement_outbox.enqueue(
                HoldSettlementOutboxItem(
                    id=generate_id("obx_"),
                    hold_id=state.active_hold_id,
                    action=OutboxAction.RELEASE,
                    idempotency_key=f"release:crisis:{command.turn_id}",
                    reason="safety_turn",
                    status=OutboxStatus.PENDING,
                    run_at=now,
                    created_at=now,
                )
            )
            state.active_hold_id = None
            state.suppress_delivery = True
            await uow.states.save(state)

        if crisis.category is CrisisCategory.SELF_HARM:
            await uow.crisis_jobs.create(
                CrisisCheckInJob(
                    job_id=generate_id("job_"),
                    user_id=user_id,
                    turn_id=command.turn_id,
                    channel=command.channel,
                    channel_user_id=command.channel_user_id,
                    run_at=now + _CRISIS_CHECKIN_DELAY,
                    status=CrisisJobStatus.PENDING,
                    created_at=now,
                )
            )

        await uow.chat_messages.create(
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=user_id,
                turn_id=command.turn_id,
                direction="inbound",
                original_modality=(
                    command.items[0].original_modality if command.items else "text"
                ),
                content_text=combined_text,
                created_at=now,
            )
        )
        if helpline_text:
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("cmsg_"),
                    user_id=user_id,
                    turn_id=command.turn_id,
                    direction="outbound",
                    original_modality="text",
                    content_text=helpline_text,
                    created_at=now,
                )
            )

    async def _persist_normal_side_effects(
        self,
        *,
        uow: BrainUnitOfWork,
        user_id: str,
        state: ConversationState,
        now: datetime,
    ) -> bool:
        await uow.delayed_jobs.cancel_pending_for_user(user_id)

        has_active_paid = state.active_turn_id is not None and state.active_turn_is_paid
        cooldown_elapsed = (
            state.last_wait_notice_at is None
            or (now - state.last_wait_notice_at) >= _WAIT_NOTICE_COOLDOWN
        )
        if has_active_paid and cooldown_elapsed:
            state.last_wait_notice_at = now
            await uow.states.save(state)
            return True
        return False

    async def _dispatch_crisis_response(
        self,
        *,
        command: ReceiveTurnCommand,
        user_id: str,
        crisis: CrisisResult,
        helpline_text: str,
    ) -> ReceiveTurnResult:
        await self._gateway_client.send_message(
            channel=command.channel,
            channel_user_id=command.channel_user_id,
            message_type="text",
            idempotency_key=f"msg:{command.turn_id}:crisis:a1",
            text=helpline_text,
            turn_id=command.turn_id,
        )
        await self._alert_sink.emit(
            AlertPayload(
                service="conversation-brain",
                severity="critical",
                category=f"crisis_{crisis.category.value}",
                message=(f"Pre-queue crisis gate triggered ({crisis.category.value})"),
                context={
                    "user_id": user_id,
                    "turn_id": command.turn_id,
                    "trace_id": command.trace_id,
                    "matched_rule": crisis.matched_rule,
                },
            )
        )
        logger.info(
            "turn_crisis_bypassed",
            trace_id=command.trace_id,
            turn_id=command.turn_id,
            user_id=user_id,
            status="crisis_bypassed",
            category=crisis.category.value,
        )
        return ReceiveTurnResult(
            turn_id=command.turn_id,
            user_id=user_id,
            status="Success",
            disposition=TurnDisposition.CRISIS_BYPASSED,
        )
