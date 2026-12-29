"""EntitlementService: entitlement check, paywall pitch & precautionary staging."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.logging import get_logger

from conversation_brain.application.birth_collection_service import TurnReply
from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
)
from conversation_brain.domain.errors import (
    OrdersConflictError,
    OrdersPermanentError,
    OrdersTransientError,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.paywall_rules import evaluate_paywall_pitch
from conversation_brain.domain.probing_rules import precautionary_buttons
from conversation_brain.domain.state_machine import FlowStage
from conversation_brain.ports.clients import EntitlementCheckResult, OrdersClient

logger = get_logger("conversation_brain.application.entitlement_service")


def resolve_requested_action(profile: BirthProfile) -> str:
    return (
        "profile_unlock_and_reading"
        if profile.relationship != "self"
        else "deep_question"
    )


def resolve_entitled_action(
    ent: EntitlementCheckResult,
    requested_action: str,
) -> str:
    return (
        "deep_question"
        if ent.profile_already_unlocked
        else str(ent.resolved_action_type or requested_action)
    )


def build_precautionary_prompt(credits_required: int) -> str:
    return render_reply(
        MessageKey.PAYMENTS_PRECAUTIONARY_READING_PROMPT,
        credits_required=credits_required,
    ).text


class EntitlementService:
    """Handles orders-payments entitlement checks, paywall anti-spam & staging."""

    def __init__(
        self,
        *,
        orders_client: OrdersClient | None,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore,
        stage_guard: StageTransitionGuard | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._orders_client = orders_client
        self._alert_sink = alert_sink
        self._config_store = config_store
        self._stage_guard = stage_guard or StageTransitionGuard(
            strict=False, alert_sink=alert_sink
        )
        self._clock = clock

    async def check_entitlement(
        self,
        *,
        user_id: str,
        action_type: str,
        profile_id: str,
        trace_id: str,
        turn_id: str | None = None,
        extra_context: dict[str, Any] | None = None,
    ) -> EntitlementCheckResult | None:
        """Check paid entitlement with orders-payments (outside DB FOR UPDATE)."""
        if self._orders_client is None:
            return None
        try:
            return await self._orders_client.check_entitlement(
                user_id=user_id,
                action_type=action_type,
                profile_id=profile_id,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        except (OrdersConflictError, OrdersTransientError, OrdersPermanentError) as exc:
            context: dict[str, Any] = {
                "trace_id": trace_id,
                "user_id": user_id,
            }
            if turn_id is not None:
                context["turn_id"] = turn_id
            if extra_context:
                context.update(extra_context)
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="error",
                    category="orders_entitlement_failed",
                    message=f"Entitlement check failed: {exc.domain_status}",
                    context=context,
                )
            )
            raise

    async def handle_insufficient_credits(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        item: TurnQueueItem,
        text: str,
    ) -> TurnReply:
        """Apply paywall anti-spam cadence and optionally start a payment link."""
        assert self._orders_client is not None
        now = self._clock()
        daily_cap = int(await self._config_store.get("paywall_daily_cap"))
        min_gap_hours = int(await self._config_store.get("paywall_min_gap_hours"))
        decision = evaluate_paywall_pitch(
            text=text,
            now=now,
            paywall_pitches_today=state.paywall_pitches_today,
            paywall_pitch_date_ist=state.paywall_pitch_date_ist,
            last_paywall_pitch_at=state.last_paywall_pitch_at,
            non_ack_turns_since_pitch=state.non_ack_turns_since_pitch,
            paywall_daily_cap=daily_cap,
            paywall_min_gap_hours=min_gap_hours,
        )
        state.paywall_pitches_today = decision.updated_pitches_today
        state.paywall_pitch_date_ist = decision.updated_pitch_date_ist
        state.non_ack_turns_since_pitch = decision.updated_non_ack_turns
        state.pending_payment_question = text

        if not decision.allow_pitch:
            logger.info(
                "paid_reading_paywall_suppressed",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                stage=state.stage.value,
                status=decision.reason,
            )
            return TurnReply(
                text=render_reply(MessageKey.PAYMENTS_PAYWALL_SUPPRESSED).text
            )

        state.last_paywall_pitch_at = now
        offers: list[dict[str, Any]] = []
        try:
            offers = await self._orders_client.get_catalog_offers(
                user_id=user.user_id,
                trace_id=item.trace_id,
            )
        except (OrdersConflictError, OrdersTransientError, OrdersPermanentError):
            offers = []

        payment_url: str | None = None
        if offers:
            first_offer = offers[0]
            pack_id = str(first_offer.get("pack_id") or first_offer.get("id") or "")
            if pack_id:
                try:
                    started = await self._orders_client.start_payment(
                        user_id=user.user_id,
                        pack_id=pack_id,
                        idempotency_key=f"pay:{item.turn_id}",
                        trace_id=item.trace_id,
                    )
                    raw_url = started.get("payment_url")
                    if isinstance(raw_url, str) and raw_url.strip():
                        payment_url = raw_url.strip()
                    payment_mode = started.get("payment_mode") or started.get("mode")
                    if payment_mode == "manual_upi":
                        oid = started.get("order_id")
                        if isinstance(oid, str) and oid.strip():
                            state.pending_payment_order_id = oid.strip()
                            state.pending_utr_claim = True
                            merged_sheet = dict(state.live_sheet_json or {})
                            merged_sheet["pending_payment_pack_id"] = pack_id
                            state.live_sheet_json = merged_sheet
                except (
                    OrdersConflictError,
                    OrdersTransientError,
                    OrdersPermanentError,
                ):
                    payment_url = None

        logger.info(
            "paid_reading_paywall_pitched",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            stage=state.stage.value,
            status="insufficient_credits",
        )
        if payment_url:
            return TurnReply(
                text=render_reply(
                    MessageKey.PAYMENTS_PAYWALL_WITH_LINK,
                    payment_url=payment_url,
                ).text
            )
        return TurnReply(
            text=render_reply(MessageKey.PAYMENTS_PAYWALL_INSUFFICIENT_CREDITS).text
        )

    def stage_precautionary_prompt(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        text: str,
        topic: str,
        action_type: str,
        credits_required: int,
    ) -> TurnReply:
        """Persist pending precautionary confirmation and return interactive reply."""
        state.pending_precautionary_json = {
            "action_type": action_type,
            "credits_required": credits_required,
            "profile_id": profile.profile_id,
            "question": text,
            "topic": topic,
        }
        self._stage_guard.transition(
            state,
            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            reason="precautionary_notice_staged",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
        )
        logger.info(
            "precautionary_notice_sent",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value,
            status="awaiting_confirm",
        )
        prompt = build_precautionary_prompt(credits_required)
        return TurnReply(
            text=prompt,
            message_type="interactive",
            interactive=precautionary_buttons(prompt),
        )
