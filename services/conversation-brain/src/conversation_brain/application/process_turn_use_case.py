"""ProcessTurnUseCase: claims next due turn per user with stale lease recovery."""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.application.birth_collection_service import (
    BirthCollectionService,
    TurnReply,
)
from conversation_brain.application.chart_reuse_service import ChartReuseService
from conversation_brain.application.compaction_service import CompactionService
from conversation_brain.application.dto import ProcessTurnResult
from conversation_brain.application.entitlement_service import EntitlementService
from conversation_brain.application.followup_service import FollowUpService
from conversation_brain.application.goal_guided_responder import (
    GoalGuidedResponder,
)
from conversation_brain.application.reading_orchestrator import (
    ReadingExecutionRequest,
    ReadingOrchestrator,
)
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner
from conversation_brain.application.short_uow_buffer import ShortUoWBuffer
from conversation_brain.domain.birth_rules import (
    BirthUncertaintyDefaults,
    detect_family_relationship,
    evaluate_age_guard,
    extract_birth_details,
    format_guided_readback_summary,
    has_child_context,
    is_birth_confirm_intent,
    is_birth_fix_intent,
    is_chart_request,
    is_post_confirm_edit_request,
    worry_text_from_confirmation,
)
from conversation_brain.domain.compaction_rules import estimate_message_tokens
from conversation_brain.domain.copy import MessageKey, render_reply
from conversation_brain.domain.copy.buttons import (
    birth_readback_buttons,
    wrap_interactive_buttons,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import (
    OrdersConflictError,
    OrdersPermanentError,
    OrdersTransientError,
)
from conversation_brain.domain.flows.conv_v2_flow import (
    evaluate_conv_v2_stop_condition,
    is_conv_v2_eligible,
    should_skip_readback_on_estimate,
    verify_extracted_fields,
)
from conversation_brain.domain.flows.engine import (
    FlowRunner,
    NodeOutcome,
    NodeResult,
    TurnContext,
)
from conversation_brain.domain.flows.goal_guided_flow import (
    has_complete_guided_birth_slots,
    is_goal_guided_eligible,
    is_substantive_worry_text,
)
from conversation_brain.domain.flows.graph_default import build_default_flow
from conversation_brain.domain.flows.legacy_flow import (
    MindPassDecision,
    apply_mind_pass_to_reply,
    evaluate_legacy_prechecks,
    evaluate_mind_pass,
    evaluate_side_talk,
    merge_memory_facts,
)
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.domain.language_rules import (
    detect_explicit_language_request,
    evaluate_language_turn,
)
from conversation_brain.domain.paywall_rules import extract_utr, is_cancel_utr
from conversation_brain.domain.priority_gates import (
    GateDecision,
    evaluate_priority_gates,
    resolve_effective_flow,
)
from conversation_brain.domain.probing_rules import (
    build_interactive_buttons,
    evaluate_goal_guided_probing_turn,
)
from conversation_brain.domain.prompts import PromptKey, render_prompt
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    AstrologyClient,
    LlmClient,
    MediaClient,
    MessagingGatewayClient,
    OrdersClient,
    VoiceSpeechClient,
)
from conversation_brain.ports.providers import ScriptureKnowledgePort
from conversation_brain.ports.repositories import BrainUnitOfWork, TurnWorkRepos

TURN_LEASE_SECONDS = 120
MAX_TURN_ATTEMPTS = 3

logger = get_logger("conversation_brain.application.process_turn")

_NAME_FACT_RE = re.compile(
    r"(?:mera\s+naam|my\s+name\s+is)\s+([a-zA-Z\u0900-\u097F]+)",
    re.IGNORECASE,
)
_ROLE_FACT_RE = re.compile(
    r"\b(?:main|i\s+am\s+(?:a|an)?)\s+([a-zA-Z]+)\s+(?:hoon|hun|hu)\b",
    re.IGNORECASE,
)
_TIME_HM_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
_STOP_IGNORE_ROLES = frozenset(
    {
        "bahut",
        "thoda",
        "theek",
        "thik",
        "abhi",
        "pareshaan",
        "pareshan",
        "worried",
        "sad",
        "dukhi",
        "confused",
        "ready",
        "yahan",
    }
)


@dataclass(frozen=True)
class _PendingResendPaymentLink:
    user_id: str
    preferred_pack_id: str | None
    mind_decision: MindPassDecision | None = None
    apply_mind_pass: bool = False
    interactive_buttons: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class _PendingShadowTrial:
    trial_mode: str
    user_id: str
    turn_id: str
    user_text: str
    live_reply_text: str
    trace_id: str | None
    recent_bot_replies: tuple[str, ...] = ()
    known_chart_facts: tuple[str, ...] = ()
    allowed_numbers: tuple[str, ...] = ()
    mind_pass_fallback_text: str | None = None
    outbound_message: ChatMessage | None = None


_TIME_ACCURACY_CANONICAL: dict[str, str] = {
    "exact": "Exact",
    "approximate": "Approximate",
    "approx": "Approximate",
}

_NUMBER_TOKEN_RE = re.compile(r"\b\d{2,}\b")


def _extract_offer_pack_id(offer: dict[str, Any]) -> str | None:
    raw = offer.get("pack_id") or offer.get("id")
    return str(raw) if raw else None


def _extract_offer_price_inr(offer: dict[str, Any]) -> str | None:
    price_val = offer.get("price_inr")
    if price_val is not None:
        return str(price_val)
    final_amount = offer.get("final_amount")
    if isinstance(final_amount, dict):
        amount_minor = final_amount.get("amount_minor")
        currency = str(final_amount.get("currency") or "INR").upper()
        if isinstance(amount_minor, int) and currency == "INR":
            return str(amount_minor // 100)
    return None


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _extract_inline_memory_facts(text: str) -> tuple[str, ...]:
    facts: list[str] = []
    name_match = _NAME_FACT_RE.search(text or "")
    if name_match:
        facts.append(f"name: {name_match.group(1).strip()}")
    for role_match in _ROLE_FACT_RE.finditer(text or ""):
        token = role_match.group(1).strip().lower()
        if token and token not in _STOP_IGNORE_ROLES:
            facts.append(f"self_role: {token}")
    return tuple(facts)


def _apply_verified_conv_v2_fields(
    profile: BirthProfile,
    verified_fields: dict[str, Any],
) -> None:
    name_val = verified_fields.get("display_name")
    if isinstance(name_val, str) and name_val.strip():
        profile.display_name = name_val.strip()

    rel_val = verified_fields.get("relationship")
    if isinstance(rel_val, str) and rel_val.strip():
        profile.relationship = rel_val.strip().lower()

    dob_val = verified_fields.get("birth_date")
    if isinstance(dob_val, date):
        profile.birth_date = dob_val
    elif isinstance(dob_val, str) and dob_val.strip():
        with contextlib.suppress(ValueError):
            profile.birth_date = date.fromisoformat(dob_val.strip())

    time_val = verified_fields.get("birth_time")
    if isinstance(time_val, time):
        profile.birth_time = time_val
    elif isinstance(time_val, str) and time_val.strip():
        hm = _TIME_HM_RE.search(time_val.strip())
        if hm:
            hour, minute = int(hm.group(1)), int(hm.group(2))
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                profile.birth_time = time(hour, minute)

    place_val = verified_fields.get("raw_birthplace")
    if isinstance(place_val, str) and place_val.strip():
        new_place = place_val.strip()
        old_norm = (profile.raw_birthplace or "").strip().lower()
        if old_norm != new_place.lower():
            profile.resolved_city = None
            profile.resolved_state = None
            profile.latitude = None
            profile.longitude = None
            profile.timezone = "Asia/Kolkata"
        profile.raw_birthplace = new_place

    acc_val = verified_fields.get("time_accuracy")
    if isinstance(acc_val, str) and acc_val.strip():
        canonical_acc = _TIME_ACCURACY_CANONICAL.get(acc_val.strip().lower())
        if canonical_acc is not None:
            profile.time_accuracy = canonical_acc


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
        astrology_client: AstrologyClient | None = None,
        orders_client: OrdersClient | None = None,
        media_client: MediaClient | None = None,
        scripture_port: ScriptureKnowledgePort | None = None,
        stage_guard: StageTransitionGuard | None = None,
        followup_service: FollowUpService | None = None,
        entitlement_service: EntitlementService | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._alert_sink = alert_sink
        self._config_store = config_store
        self._voice_client = voice_client
        self._astrology_client = astrology_client
        self._orders_client = orders_client
        self._media_client = media_client
        self._scripture_port = scripture_port
        self._llm_client = llm_client
        self._stage_guard = stage_guard or StageTransitionGuard(
            strict=False, alert_sink=alert_sink
        )
        resolved_followup = followup_service or FollowUpService(
            llm_client=llm_client,
            alert_sink=alert_sink,
            config_store=config_store,
        )
        resolved_entitlement = entitlement_service or EntitlementService(
            orders_client=orders_client,
            alert_sink=alert_sink,
            config_store=config_store,
            stage_guard=self._stage_guard,
            clock=clock,
        )
        self._flow_runner = FlowRunner(build_default_flow())
        self._goal_guided_responder = GoalGuidedResponder(
            llm_client=llm_client,
            astrology_client=astrology_client,
        )
        self._shadow_trial_runner = ShadowTrialRunner(
            llm_client=llm_client,
            alert_sink=alert_sink,
        )
        self._clock = clock
        self._birth_service = BirthCollectionService(
            astrology_client=astrology_client,
            orders_client=orders_client,
            alert_sink=alert_sink,
            stage_guard=self._stage_guard,
        )
        self._chart_reuse_service = ChartReuseService(
            media_client=media_client,
            astrology_client=astrology_client,
            alert_sink=alert_sink,
        )
        self._compaction_service = CompactionService(
            llm_client=llm_client,
            alert_sink=alert_sink,
        )
        self._reading_orchestrator = ReadingOrchestrator(
            uow_factory=uow_factory,
            gateway_client=gateway_client,
            orders_client=orders_client,
            astrology_client=astrology_client,
            llm_client=llm_client,
            scripture_port=scripture_port,
            compaction_service=self._compaction_service,
            alert_sink=alert_sink,
            config_store=config_store,
            voice_client=voice_client,
            stage_guard=self._stage_guard,
            followup_service=resolved_followup,
            entitlement_service=resolved_entitlement,
            clock=clock,
        )

    @property
    def reading_orchestrator(self) -> ReadingOrchestrator:
        return self._reading_orchestrator

    async def claim_next_due(self) -> TurnQueueItem | None:
        """Claim the next due turn item without running it inline."""
        now = self._clock()
        async with self._uow_factory() as uow:
            item = await uow.turn_queue.claim_next_due(
                now=now,
                lease_seconds=TURN_LEASE_SECONDS,
            )
            if item is None:
                return None

            state = await uow.states.get_for_update(item.user_id)
            if item.attempts <= MAX_TURN_ATTEMPTS and state is not None:
                state.active_turn_id = item.turn_id
                state.active_turn_locked_until = item.locked_until
                state.suppress_delivery = False
                await uow.states.save(state)
            await uow.commit()
        return item

    async def release_lease(self, turn_id: str) -> None:
        """Release a turn processing lease safely on shutdown timeout."""
        async with self._uow_factory() as uow:
            await uow.turn_queue.release_lease(turn_id)
            await uow.commit()

    async def process_claimed(self, item: TurnQueueItem) -> ProcessTurnResult:
        """Execute a previously claimed turn item and finalize its status."""
        if item.attempts > MAX_TURN_ATTEMPTS:
            now = self._clock()
            async with self._uow_factory() as uow:
                state = await uow.states.get_for_update(item.user_id)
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

        try:
            await self._handle_claimed_turn(item)
        except Exception as exc:
            failed_now = self._clock()
            terminal = item.attempts >= MAX_TURN_ATTEMPTS
            logger.warning(
                "turn_processing_error",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=item.user_id,
                error_type=type(exc).__name__,
                attempts=item.attempts,
            )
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

    async def claim_and_process_next(self) -> ProcessTurnResult | None:
        item = await self.claim_next_due()
        if item is None:
            return None
        return await self.process_claimed(item)

    async def _handle_claimed_turn(self, item: TurnQueueItem) -> None:
        """Evaluate priority gates, persist state, send gate reply, and continue."""
        now = self._clock()
        text, interactive_reply = _extract_turn_input(item.payload_json)
        abuse_handover_strikes = int(
            await self._config_store.get("abuse_handover_strikes")
        )
        abuse_window_hours = int(await self._config_store.get("abuse_window_hours"))
        auto_switch_streak = int(
            await self._config_store.get("language_auto_switch_streak")
        )
        auto_confirm_readback_count = int(
            await self._config_store.get("auto_confirm_readback_count")
        )
        max_city_attempts = int(
            await self._config_store.get("max_city_disambiguation_attempts")
        )
        compaction_threshold_pct = int(
            await self._config_store.get("context_compaction_threshold_pct")
        )
        underage_cutoff_years = int(
            await self._config_store.get("underage_cutoff_years")
        )
        child_safe_cutoff_years = int(
            await self._config_store.get("child_safe_cutoff_years")
        )
        max_free_probes = int(await self._config_store.get("max_free_probes"))
        max_free_followups = int(
            await self._config_store.get("max_free_followups_per_reading")
        )
        raw_uncertainty = await self._config_store.get("birth_uncertainty_defaults")
        uncertainty_defaults = BirthUncertaintyDefaults.from_config(
            raw_uncertainty if isinstance(raw_uncertainty, dict) else None
        )
        default_flow = str(await self._config_store.get("default_flow") or "legacy")
        raw_tester_overrides = await self._config_store.get("tester_flow_overrides")
        tester_flow_overrides: dict[str, str] = (
            {str(k): str(v) for k, v in raw_tester_overrides.items()}
            if isinstance(raw_tester_overrides, dict)
            else {}
        )
        agent_trial_mode = str(
            await self._config_store.get("agent_trial_mode") or "off"
        )

        prefetched_has_paid_credits = False
        if self._orders_client is not None:
            should_prefetch_balance = False
            async with self._uow_factory() as peek_uow:
                peek_user = await peek_uow.users.get_by_id(item.user_id)
                peek_state = await peek_uow.states.get(item.user_id)
                if peek_user is not None and peek_state is not None:
                    peek_flow = resolve_effective_flow(
                        user_flow_override=peek_user.flow_override,
                        tester_group=peek_user.tester_group,
                        tester_flow_overrides=tester_flow_overrides,
                        default_flow=default_flow,
                    )
                    should_prefetch_balance = (
                        peek_flow == "legacy"
                        and peek_user.consent_status == ConsentStatus.ACCEPTED
                        and not peek_user.is_opted_out
                        and not peek_user.abuse_paused
                        and peek_state.stage
                        not in {
                            FlowStage.POST_OVERVIEW,
                            FlowStage.PROBING,
                            FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
                        }
                    )
            if should_prefetch_balance:
                try:
                    balance = await self._orders_client.get_balance_history(
                        user_id=item.user_id,
                        limit=1,
                        trace_id=item.trace_id,
                    )
                    prefetched_has_paid_credits = balance.available_credits > 0
                except Exception as exc:
                    logger.warning(
                        "legacy_precheck_balance_failed",
                        trace_id=item.trace_id,
                        turn_id=item.turn_id,
                        user_id=item.user_id,
                        error_type=type(exc).__name__,
                    )

        downstream_reply: TurnReply | None = None
        reading_request: ReadingExecutionRequest | None = None
        pending_shadow: _PendingShadowTrial | None = None
        pending_resend: _PendingResendPaymentLink | None = None
        pending_alerts: list[AlertPayload] = []
        stage_after: str = FlowStage.ONBOARDING.value
        flow_after: str = default_flow

        # Phase A1: short read & gate UoW; closed before any slow LLM/HTTP call.
        user: UserAccount | None = None
        state: ConversationState | None = None
        decision: GateDecision | None = None
        active_profile_snap: BirthProfile | None = None
        memory_snap: UserLongTermMemory | None = None
        uncompacted_snap: list[ChatMessage] = []

        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(item.user_id)
            state = await uow.states.get(item.user_id)
            if user is None or state is None:
                return

            effective_flow = resolve_effective_flow(
                user_flow_override=user.flow_override,
                tester_group=user.tester_group,
                tester_flow_overrides=tester_flow_overrides,
                default_flow=default_flow,
            )
            state.active_flow = effective_flow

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
                if user.active_profile_id:
                    active_profile_snap = await uow.profiles.get_by_id(
                        user.active_profile_id
                    )
                memory_snap = await uow.memories.get(user.user_id)
                uncompacted_snap = list(
                    await uow.chat_messages.list_uncompacted_for_user(user.user_id)
                )
            else:
                stage_after = state.stage.value
                flow_after = state.active_flow
                await _merge_and_commit_user_state(
                    uow,
                    user=user,
                    state=state,
                    user_id=item.user_id,
                )

        if user is None or state is None or decision is None:
            return
        if decision.should_continue:
            # Orchestration phase runs with zero open DB sessions / FOR UPDATE locks.
            short_uow_buffer = ShortUoWBuffer(
                uow_factory=self._uow_factory,
                user_id=user.user_id,
                active_profile=active_profile_snap,
                memory=memory_snap,
                uncompacted=uncompacted_snap,
            )
            effective_text = decision.replay_text or text
            (
                downstream_reply,
                reading_request,
                pending_shadow,
                pending_resend,
            ) = await self._continue_after_gates(
                uow=short_uow_buffer,
                user=user,
                state=state,
                text=effective_text,
                interactive_reply=interactive_reply,
                item=item,
                now=now,
                auto_switch_streak=auto_switch_streak,
                auto_confirm_readback_count=auto_confirm_readback_count,
                max_city_attempts=max_city_attempts,
                compaction_threshold_pct=compaction_threshold_pct,
                underage_cutoff_years=underage_cutoff_years,
                child_safe_cutoff_years=child_safe_cutoff_years,
                max_free_probes=max_free_probes,
                max_free_followups=max_free_followups,
                uncertainty_defaults=uncertainty_defaults,
                agent_trial_mode=agent_trial_mode,
                pending_alerts=pending_alerts,
                prefetched_has_paid_credits=prefetched_has_paid_credits,
            )

            stage_after = state.stage.value
            flow_after = state.active_flow
            # Short Phase A2 lock: lock state first (matching claim_next_due order),
            # flush buffered child writes, merge control fields, and commit.
            async with self._uow_factory() as write_uow:
                await _merge_and_commit_user_state(
                    write_uow,
                    user=user,
                    state=state,
                    user_id=item.user_id,
                    flush_buffer=short_uow_buffer,
                )

        cached_catalog_offers: list[dict[str, Any]] | None = None
        if pending_resend is not None:
            payment_url: str | None = None
            new_order_id: str | None = None
            chosen_pack_id: str | None = pending_resend.preferred_pack_id
            if self._orders_client is not None:
                try:
                    if not chosen_pack_id:
                        cached_catalog_offers = (
                            await self._orders_client.get_catalog_offers(
                                user_id=pending_resend.user_id,
                                trace_id=item.trace_id,
                            )
                        )
                        chosen_pack_id = next(
                            (
                                pid
                                for o in (cached_catalog_offers or ())
                                if isinstance(o, dict)
                                and (pid := _extract_offer_pack_id(o)) is not None
                            ),
                            None,
                        )
                    if chosen_pack_id:
                        pay_res = await self._orders_client.start_payment(
                            user_id=pending_resend.user_id,
                            pack_id=chosen_pack_id,
                            idempotency_key=f"resend:{item.turn_id}",
                            trace_id=item.trace_id,
                        )
                        if isinstance(pay_res, dict):
                            raw_url = pay_res.get("payment_url")
                            if isinstance(raw_url, str) and raw_url.strip():
                                payment_url = raw_url.strip()
                                if pay_res.get("order_id"):
                                    new_order_id = str(pay_res["order_id"])
                except Exception as exc:
                    logger.warning(
                        "resend_payment_link_failed",
                        trace_id=item.trace_id,
                        turn_id=item.turn_id,
                        user_id=pending_resend.user_id,
                        error_type=type(exc).__name__,
                    )
            resend_text = (
                render_reply(
                    MessageKey.PAYMENTS_RESEND_LINK_SUCCESS,
                    payment_url=payment_url,
                ).text
                if payment_url
                else render_reply(MessageKey.PAYMENTS_RESEND_LINK_FAILED).text
            )
            if (
                pending_resend.apply_mind_pass
                and pending_resend.mind_decision is not None
            ):
                resend_text = apply_mind_pass_to_reply(
                    resend_text, pending_resend.mind_decision
                )
            if pending_resend.interactive_buttons:
                downstream_reply = TurnReply(
                    text=resend_text,
                    message_type="interactive",
                    interactive=build_interactive_buttons(
                        resend_text,
                        list(pending_resend.interactive_buttons),
                    ),
                )
            else:
                downstream_reply = TurnReply(text=resend_text)
            resend_cmsg = ChatMessage(
                id=generate_id("cmsg_"),
                user_id=pending_resend.user_id,
                turn_id=item.turn_id,
                direction="outbound",
                content_text=resend_text,
                token_estimate=estimate_message_tokens(resend_text),
                created_at=now,
            )
            async with self._uow_factory() as resend_uow:
                if new_order_id is not None or (
                    payment_url is not None and chosen_pack_id is not None
                ):
                    resend_state = await resend_uow.states.get_for_update(
                        pending_resend.user_id
                    )
                    if resend_state is not None:
                        if new_order_id is not None:
                            resend_state.pending_payment_order_id = new_order_id
                        if chosen_pack_id is not None:
                            merged_sheet = dict(resend_state.live_sheet_json or {})
                            merged_sheet["pending_payment_pack_id"] = chosen_pack_id
                            resend_state.live_sheet_json = merged_sheet
                        await resend_uow.states.save(resend_state)
                await resend_uow.chat_messages.create(resend_cmsg)
                await resend_uow.commit()
            if pending_shadow is not None:
                pending_shadow = replace(
                    pending_shadow,
                    live_reply_text=resend_text,
                    mind_pass_fallback_text=resend_text,
                    outbound_message=resend_cmsg,
                )

        if pending_shadow is not None:
            listed_prices_list: list[str] = []
            if self._orders_client is not None:
                try:
                    offers = (
                        cached_catalog_offers
                        if cached_catalog_offers is not None
                        else await self._orders_client.get_catalog_offers(
                            user_id=pending_shadow.user_id,
                            trace_id=pending_shadow.trace_id,
                        )
                    )
                    for offer in offers or ():
                        if isinstance(offer, dict):
                            price_str = _extract_offer_price_inr(offer)
                            if price_str is not None:
                                listed_prices_list.append(price_str)
                except Exception as exc:
                    logger.warning(
                        "shadow_context_catalog_fetch_failed",
                        trace_id=pending_shadow.trace_id,
                        turn_id=pending_shadow.turn_id,
                        user_id=pending_shadow.user_id,
                        error_type=type(exc).__name__,
                    )
            allowed_num_set = set(pending_shadow.allowed_numbers)
            for price_str in listed_prices_list:
                allowed_num_set.update(_NUMBER_TOKEN_RE.findall(price_str))

            trial_res = await self._shadow_trial_runner.run(
                trial_mode=pending_shadow.trial_mode,
                user_id=pending_shadow.user_id,
                turn_id=pending_shadow.turn_id,
                user_text=pending_shadow.user_text,
                live_reply_text=pending_shadow.live_reply_text,
                recent_bot_replies=pending_shadow.recent_bot_replies,
                known_chart_facts=pending_shadow.known_chart_facts,
                listed_prices=tuple(listed_prices_list),
                allowed_numbers=tuple(sorted(allowed_num_set)),
                mind_pass_fallback_text=pending_shadow.mind_pass_fallback_text,
                trace_id=pending_shadow.trace_id,
                pending_alerts=pending_alerts,
            )
            needs_outbound_update = (
                downstream_reply is not None
                and trial_res.final_reply_text != downstream_reply.text
            )
            if (
                trial_res.log_record is not None
                or trial_res.actions
                or (
                    needs_outbound_update
                    and pending_shadow.outbound_message is not None
                )
            ):
                async with self._uow_factory() as shadow_uow:
                    if trial_res.log_record is not None:
                        await shadow_uow.shadow_trial_logs.create(
                            trial_res.log_record.to_entity(
                                log_id=generate_id("shd_"),
                                created_at=now,
                            )
                        )
                    for action in trial_res.actions:
                        if action.get("type") == "save_memory_fact":
                            fact = str(action.get("fact") or "").strip()
                            if fact:
                                mem = await shadow_uow.memories.get(
                                    pending_shadow.user_id
                                )
                                existing = tuple(mem.facts_json) if mem else ()
                                merged = list(merge_memory_facts(existing, (fact,)))
                                if mem is None:
                                    await shadow_uow.memories.create(
                                        UserLongTermMemory(
                                            user_id=pending_shadow.user_id,
                                            facts_json=merged,
                                        )
                                    )
                                elif merged != list(existing):
                                    mem.facts_json = merged
                                    await shadow_uow.memories.save(mem)
                        else:
                            logger.warning(
                                "shadow_trial_action_not_applied",
                                trace_id=pending_shadow.trace_id,
                                turn_id=pending_shadow.turn_id,
                                user_id=pending_shadow.user_id,
                                action_type=str(action.get("type") or "missing"),
                                status="ignored",
                            )
                    if (
                        needs_outbound_update
                        and pending_shadow.outbound_message is not None
                    ):
                        updated_msg = replace(
                            pending_shadow.outbound_message,
                            content_text=trial_res.final_reply_text,
                            token_estimate=estimate_message_tokens(
                                trial_res.final_reply_text
                            ),
                        )
                        await shadow_uow.chat_messages.save(updated_msg)
                    await shadow_uow.commit()
            if needs_outbound_update and downstream_reply is not None:
                updated_interactive = downstream_reply.interactive
                if (
                    isinstance(updated_interactive, dict)
                    and "body_text" in updated_interactive
                ):
                    updated_interactive = {
                        **updated_interactive,
                        "body_text": trial_res.final_reply_text,
                    }
                downstream_reply = TurnReply(
                    text=trial_res.final_reply_text,
                    media_id=downstream_reply.media_id,
                    message_type=downstream_reply.message_type,
                    caption=downstream_reply.caption,
                    interactive=updated_interactive,
                )

        logger.info(
            "turn_gate_evaluated",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=item.user_id,
            flow=flow_after,
            stage=stage_after,
            status=decision.action,
        )

        for alert in pending_alerts:
            await self._alert_sink.emit(alert)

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
            gate_msg_type = (
                "interactive" if decision.interactive is not None else "text"
            )
            await self._gateway_client.send_message(
                channel=item.channel,
                channel_user_id=item.channel_user_id,
                message_type=gate_msg_type,
                idempotency_key=f"msg:{item.turn_id}:gate:a1",
                text=decision.reply_text,
                interactive=decision.interactive,
                turn_id=item.turn_id,
            )

        if downstream_reply is not None and (
            downstream_reply.text is not None or downstream_reply.media_id is not None
        ):
            msg_type = (
                "interactive"
                if downstream_reply.interactive is not None
                else downstream_reply.message_type
            )
            await self._gateway_client.send_message(
                channel=item.channel,
                channel_user_id=item.channel_user_id,
                message_type=msg_type,
                idempotency_key=f"msg:{item.turn_id}:reply:a1",
                text=downstream_reply.text,
                media_id=downstream_reply.media_id,
                caption=downstream_reply.caption,
                interactive=downstream_reply.interactive,
                turn_id=item.turn_id,
            )

        if reading_request is not None:
            await self._reading_orchestrator.execute_reading(reading_request)

    async def _continue_after_gates(
        self,
        *,
        uow: TurnWorkRepos,
        user: UserAccount,
        state: ConversationState,
        text: str,
        interactive_reply: dict[str, Any] | None,
        item: TurnQueueItem,
        now: datetime,
        auto_switch_streak: int,
        auto_confirm_readback_count: int,
        max_city_attempts: int,
        compaction_threshold_pct: int,
        underage_cutoff_years: int,
        child_safe_cutoff_years: int,
        max_free_probes: int,
        max_free_followups: int,
        uncertainty_defaults: BirthUncertaintyDefaults,
        agent_trial_mode: str = "off",
        pending_alerts: list[AlertPayload] | None = None,
        prefetched_has_paid_credits: bool = False,
    ) -> tuple[
        TurnReply | None,
        ReadingExecutionRequest | None,
        _PendingShadowTrial | None,
        _PendingResendPaymentLink | None,
    ]:
        """Downstream orchestration after priority gates and consent pass."""
        if (
            user.consent_status == ConsentStatus.ACCEPTED
            and state.stage == FlowStage.ONBOARDING
        ):
            self._stage_guard.transition(
                state,
                FlowStage.BIRTH_COLLECTION,
                reason="consent_accepted_onboarding",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )

        interactive_reply_id = (
            str(interactive_reply.get("id"))
            if isinstance(interactive_reply, dict) and interactive_reply.get("id")
            else None
        )
        lang_decision = evaluate_language_turn(
            text=text,
            current_language=user.language,
            language_locked=user.language_locked,
            non_hinglish_streak=user.non_hinglish_streak,
            last_detected_non_hinglish=user.last_detected_non_hinglish,
            interactive_reply_id=interactive_reply_id,
            auto_switch_streak=auto_switch_streak,
        )
        user.language = lang_decision.language
        user.language_locked = lang_decision.language_locked
        user.non_hinglish_streak = lang_decision.non_hinglish_streak
        user.last_detected_non_hinglish = lang_decision.last_detected_non_hinglish

        if text.strip():
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("cmsg_"),
                    user_id=user.user_id,
                    turn_id=item.turn_id,
                    direction="inbound",
                    content_text=text,
                    token_estimate=estimate_message_tokens(text),
                    created_at=now,
                )
            )

        await self._compaction_service.maybe_compact(
            uow,
            user_id=user.user_id,
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            threshold_pct=compaction_threshold_pct,
        )

        is_lang_switch_turn = (
            interactive_reply_id is not None
            and interactive_reply_id.strip().lower().startswith("lang_switch_")
        ) or detect_explicit_language_request(text) is not None

        reply: TurnReply | None
        reading_req: ReadingExecutionRequest | None = None
        handled_by_conv_v2 = False
        pending_resend: _PendingResendPaymentLink | None = None
        if state.pending_utr_claim and state.pending_payment_order_id:
            reply = await self._handle_utr_side_flow(
                user=user,
                state=state,
                text=text,
                item=item,
            )
        elif is_lang_switch_turn:
            reply = TurnReply(
                text=render_reply(
                    MessageKey.GATES_LANGUAGE_SWITCHED,
                    language_title=user.language.title(),
                ).text
            )
        else:
            (
                reply,
                reading_req,
                handled_by_conv_v2,
                pending_resend,
            ) = await self._run_flow_graph(
                uow=uow,
                user=user,
                state=state,
                text=text,
                interactive_reply=interactive_reply,
                item=item,
                now=now,
                reference_date=now.date(),
                auto_confirm_readback_count=auto_confirm_readback_count,
                max_city_attempts=max_city_attempts,
                underage_cutoff_years=underage_cutoff_years,
                child_safe_cutoff_years=child_safe_cutoff_years,
                max_free_probes=max_free_probes,
                max_free_followups=max_free_followups,
                uncertainty_defaults=uncertainty_defaults,
                pending_alerts=pending_alerts,
                prefetched_has_paid_credits=prefetched_has_paid_credits,
            )

        pending_shadow: _PendingShadowTrial | None = None
        if (
            ((reply is not None and reply.text) or pending_resend is not None)
            and reading_req is None
            and not handled_by_conv_v2
            and state.active_flow != "goal_guided"
            and state.stage != FlowStage.PROBING
            and agent_trial_mode in {"shadow", "live", "lead"}
        ):
            recent_bot_replies: tuple[str, ...] = ()
            try:
                history = await uow.chat_messages.list_for_user(user.user_id)
                recent_bot_replies = tuple(
                    m.content_text
                    for m in history
                    if m.direction == "outbound" and (m.content_text or "").strip()
                )[-5:]
            except Exception as exc:
                logger.warning(
                    "shadow_context_history_load_failed",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    error_type=type(exc).__name__,
                )

            chart_facts: list[str] = []
            if user.active_profile_id:
                active_prof = await uow.profiles.get_by_id(user.active_profile_id)
                if active_prof is not None:
                    if active_prof.kundli_id:
                        chart_facts.append(f"kundli_id:{active_prof.kundli_id}")
                    if active_prof.resolved_city:
                        chart_facts.append(f"city:{active_prof.resolved_city}")
                    if active_prof.birth_date is not None:
                        chart_facts.append(
                            f"birth_date:{active_prof.birth_date.isoformat()}"
                        )
                    if active_prof.birth_time is not None:
                        chart_facts.append(
                            f"birth_time:{active_prof.birth_time.strftime('%H:%M')}"
                        )
            if isinstance(state.fetched_chart_context_json, dict):
                for key, val in state.fetched_chart_context_json.items():
                    if val is not None and str(val).strip():
                        chart_facts.append(f"{key}:{val}")

            allowed_num_set: set[str] = set()
            for source_str in [text, *chart_facts]:
                allowed_num_set.update(_NUMBER_TOKEN_RE.findall(source_str))

            shadow_reply_text = reply.text if reply is not None and reply.text else ""
            pending_shadow = _PendingShadowTrial(
                trial_mode=agent_trial_mode,
                user_id=user.user_id,
                turn_id=item.turn_id,
                user_text=text,
                live_reply_text=shadow_reply_text,
                trace_id=item.trace_id,
                recent_bot_replies=recent_bot_replies,
                known_chart_facts=tuple(chart_facts),
                allowed_numbers=tuple(sorted(allowed_num_set)),
                mind_pass_fallback_text=shadow_reply_text,
            )

        if pending_resend is not None and lang_decision.interactive_buttons:
            pending_resend = replace(
                pending_resend,
                interactive_buttons=lang_decision.interactive_buttons,
            )

        if (
            reply is not None
            and lang_decision.interactive_buttons
            and reply.interactive is None
        ):
            body_text = (
                reply.text or render_reply(MessageKey.GATES_LANGUAGE_SWITCH_PROMPT).text
            )
            reply = TurnReply(
                text=reply.text,
                media_id=reply.media_id,
                message_type="interactive",
                caption=reply.caption,
                interactive=build_interactive_buttons(
                    body_text,
                    list(lang_decision.interactive_buttons),
                ),
            )

        if reply is not None and (reply.text or reply.media_id):
            content_text = reply.text or reply.caption or ""
            outbound_cmsg = ChatMessage(
                id=generate_id("cmsg_"),
                user_id=user.user_id,
                turn_id=item.turn_id,
                direction="outbound",
                content_text=content_text,
                chart_media_id=reply.media_id,
                token_estimate=estimate_message_tokens(content_text),
                created_at=now,
            )
            await uow.chat_messages.create(outbound_cmsg)
            if pending_shadow is not None:
                pending_shadow = replace(pending_shadow, outbound_message=outbound_cmsg)

        return reply, reading_req, pending_shadow, pending_resend

    async def _handle_utr_side_flow(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        text: str,
        item: TurnQueueItem,
    ) -> TurnReply:
        """Handle Manual UPI UTR submission or cancellation without logging raw UTR."""
        if is_cancel_utr(text):
            state.pending_utr_claim = False
            state.pending_payment_order_id = None
            logger.info(
                "utr_side_flow_cancelled",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status="cancelled",
            )
            return TurnReply(text=render_reply(MessageKey.PAYMENTS_UTR_CANCELLED).text)

        utr = extract_utr(text)
        if utr is None:
            logger.info(
                "utr_side_flow_invalid_format",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status="invalid_format",
            )
            return TurnReply(
                text=render_reply(MessageKey.PAYMENTS_UTR_INVALID_FORMAT).text
            )

        if self._orders_client is None or state.pending_payment_order_id is None:
            return TurnReply(
                text=render_reply(MessageKey.PAYMENTS_UTR_UNAVAILABLE).text
            )

        order_id = state.pending_payment_order_id
        try:
            await self._orders_client.submit_manual_claim(
                order_id=order_id,
                user_id=user.user_id,
                utr=utr,
                trace_id=item.trace_id,
            )
        except OrdersPermanentError as exc:
            logger.info(
                "utr_side_flow_rejected",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status=exc.domain_status,
            )
            if "duplicate" in exc.message.lower() or exc.http_status == 409:
                return TurnReply(
                    text=render_reply(MessageKey.PAYMENTS_UTR_DUPLICATE).text
                )
            return TurnReply(text=render_reply(MessageKey.PAYMENTS_UTR_REJECTED).text)
        except OrdersConflictError as exc:
            logger.info(
                "utr_side_flow_duplicate_conflict",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status=exc.domain_status,
            )
            return TurnReply(text=render_reply(MessageKey.PAYMENTS_UTR_DUPLICATE).text)
        except OrdersTransientError:
            logger.warning(
                "utr_side_flow_transient_error",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status="transient_error",
            )
            return TurnReply(
                text=render_reply(MessageKey.PAYMENTS_UTR_TRANSIENT_ERROR).text
            )

        state.pending_utr_claim = False
        state.pending_payment_order_id = None
        logger.info(
            "utr_side_flow_submitted",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            order_id=order_id,
            status="submitted",
        )
        return TurnReply(text=render_reply(MessageKey.PAYMENTS_UTR_SUBMITTED).text)

    async def _run_flow_graph(
        self,
        *,
        uow: TurnWorkRepos,
        user: UserAccount,
        state: ConversationState,
        text: str,
        interactive_reply: dict[str, Any] | None,
        item: TurnQueueItem,
        now: datetime,
        reference_date: Any,
        auto_confirm_readback_count: int,
        max_city_attempts: int,
        underage_cutoff_years: int,
        child_safe_cutoff_years: int,
        max_free_probes: int,
        max_free_followups: int,
        uncertainty_defaults: BirthUncertaintyDefaults,
        pending_alerts: list[AlertPayload] | None = None,
        prefetched_has_paid_credits: bool = False,
    ) -> tuple[
        TurnReply | None,
        ReadingExecutionRequest | None,
        bool,
        _PendingResendPaymentLink | None,
    ]:
        active_profile = (
            await uow.profiles.get_by_id(user.active_profile_id)
            if user.active_profile_id
            else None
        )
        profile_is_confirmed = (
            active_profile is not None
            and active_profile.confirmation_status
            == ProfileConfirmStatus.CONFIRMED.value
        )

        outcome_box: dict[str, Any] = {
            "reply": None,
            "reading_req": None,
            "handled_by_conv_v2": False,
            "handled_by_goal_guided": False,
            "pending_resend": None,
            "mind_decision": None,
        }

        def _with_mind_pass(reply: TurnReply | None) -> TurnReply | None:
            mind_decision = outcome_box["mind_decision"]
            if (
                reply is not None
                and reply.text
                and mind_decision is not None
                and state.stage == FlowStage.BIRTH_COLLECTION
            ):
                return TurnReply(
                    text=apply_mind_pass_to_reply(reply.text, mind_decision),
                    media_id=reply.media_id,
                    message_type=reply.message_type,
                    caption=reply.caption,
                    interactive=reply.interactive,
                )
            return reply

        async def _node_conv_v2(ctx: TurnContext) -> NodeResult:
            if state.active_flow == "conv_v2" and is_conv_v2_eligible(
                consent_accepted=(user.consent_status == ConsentStatus.ACCEPTED),
                has_received_free_overview=state.has_received_free_overview,
            ):
                conv_reply = await self._try_conv_v2_turn(
                    uow=uow,
                    user=user,
                    state=state,
                    text=text,
                    item=item,
                    pending_alerts=pending_alerts,
                )
                if conv_reply is not None:
                    outcome_box["reply"] = conv_reply
                    outcome_box["handled_by_conv_v2"] = True
                    return NodeResult(outcome=NodeOutcome.HANDLED, detail="conv_v2")
                state.active_flow = "legacy"
                logger.warning(
                    "conv_v2_fallback_to_legacy",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    flow="legacy",
                    stage=state.stage.value,
                    status="fallback",
                )
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        async def _load_goal_guided_context() -> tuple[Any, Any, Any]:
            mem = await uow.memories.get(user.user_id)
            summaries = await uow.compacted_summaries.list_for_user(user.user_id)
            comp = summaries[-1] if summaries else None
            hist = await uow.chat_messages.list_for_user(user.user_id)
            return mem, comp, hist

        async def _handle_goal_guided_pending_confirm(
            profile: BirthProfile,
        ) -> NodeResult:
            nonlocal profile_is_confirmed
            # Bare confirm text is never the user's worry (D-089, D-092).
            worry_text = worry_text_from_confirmation(text, interactive_reply)
            if is_birth_fix_intent(text, interactive_reply):
                profile.confirmation_status = ProfileConfirmStatus.COLLECTING.value
                profile.readback_count = 0
                await uow.profiles.save(profile)
                outcome_box["reply"] = TurnReply(
                    text=render_reply(
                        MessageKey.BIRTH_COLLECT_FIX_PROMPT, user.language
                    ).text
                )
                outcome_box["handled_by_goal_guided"] = True
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="goal_guided_pending_confirm_fix",
                )

            if is_birth_confirm_intent(text, interactive_reply):
                if profile.birth_date is not None:
                    age_result = evaluate_age_guard(
                        birth_date=profile.birth_date,
                        reference_date=reference_date,
                        relationship=profile.relationship or "self",
                        child_context_mentioned=has_child_context(text),
                        underage_cutoff_years=underage_cutoff_years,
                        child_safe_cutoff_years=child_safe_cutoff_years,
                    )
                    if age_result.needs_clarification:
                        outcome_box["reply"] = TurnReply(
                            text=age_result.reply_text
                            or render_reply(
                                MessageKey.BIRTH_AGE_CLARIFY_CHILD, user.language
                            ).text
                        )
                        outcome_box["handled_by_goal_guided"] = True
                        return NodeResult(
                            outcome=NodeOutcome.HANDLED,
                            detail="goal_guided_confirm_age_clarify",
                        )
                    if age_result.is_underage_blocked:
                        user.is_underage_blocked = True
                        profile.confirmation_status = (
                            ProfileConfirmStatus.COLLECTING.value
                        )
                        profile.readback_count = 0
                        await uow.profiles.save(profile)
                        outcome_box["reply"] = TurnReply(
                            text=age_result.reply_text
                            or render_reply(
                                MessageKey.GATES_UNDERAGE_BLOCKED, user.language
                            ).text
                        )
                        outcome_box["handled_by_goal_guided"] = True
                        return NodeResult(
                            outcome=NodeOutcome.HANDLED,
                            detail="goal_guided_confirm_underage_blocked",
                        )
                    if age_result.is_under_12:
                        profile.is_under_12 = True

                probing = state.probing_state_json or {}
                topic = str(probing.get("topic") or "").strip()
                existing_worry = str(
                    probing.get("worry") or probing.get("user_worry") or ""
                ).strip()
                # A worry stated while confirming counts as known (D-092).
                has_worry = bool(
                    str(probing.get("worry") or "").strip() or topic or worry_text
                )
                if not has_worry:
                    reply_key = MessageKey.BIRTH_COLLECT_CONFIRMED_ASK_TOPIC
                elif not existing_worry and not worry_text:
                    reply_key = MessageKey.BIRTH_GUIDED_CONFIRM_CONFIRMED_ASK_WORRY
                else:
                    reply_key = MessageKey.BIRTH_GUIDED_CONFIRM_CONFIRMED_WITH_WORRY
                confirmed, confirm_reply = await self._birth_service.confirm_profile(
                    uow,
                    user=user,
                    state=state,
                    profile=profile,
                    item=item,
                    language=user.language,
                    success_key=reply_key,
                    transition_reason="goal_guided_birth_confirmed",
                    incomplete_reply_text=render_reply(
                        MessageKey.BIRTH_COLLECT_FIX_PROMPT, user.language
                    ).text,
                )
                if confirmed:
                    profile_is_confirmed = True
                    if has_worry:
                        (
                            triggered,
                            updated_probe_state,
                        ) = await _maybe_trigger_goal_guided_reading(
                            profile,
                            text_override=existing_worry or worry_text,
                        )
                        if triggered is not None:
                            return triggered
                        state.probing_state_json = updated_probe_state
                outcome_box["reply"] = confirm_reply
                outcome_box["handled_by_goal_guided"] = True
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="goal_guided_pending_confirm_confirmed"
                    if confirmed
                    else "goal_guided_confirm_failed",
                )

            # Non-confirm / non-fix message while PENDING_CONFIRM: persist
            # substantive worry, get warm 1-line ack, append exact summary.
            if worry_text and is_substantive_worry_text(text):
                probing = dict(state.probing_state_json or {})
                if not str(probing.get("worry") or "").strip():
                    probing["worry"] = text.strip()
                    state.probing_state_json = probing

            memory, compacted, history = await _load_goal_guided_context()
            gg_ack = await self._goal_guided_responder.respond(
                user=user,
                state=state,
                profile=profile,
                memory=memory,
                text=text,
                item=item,
                compacted_summary=compacted,
                history=history,
                reference_date=reference_date,
                underage_cutoff_years=underage_cutoff_years,
                child_safe_cutoff_years=child_safe_cutoff_years,
                require_cta=True,
            )
            ack_line = ""
            if gg_ack.status == "handled":
                worry_slot = gg_ack.verified_slots.get("worry")
                if worry_text and isinstance(worry_slot, str) and worry_slot.strip():
                    probing = dict(state.probing_state_json or {})
                    probing["worry"] = worry_slot.strip()
                    state.probing_state_json = probing
                ack_line = (gg_ack.reply_text or "").strip()
            if not ack_line:
                ack_line = render_reply(
                    MessageKey.BIRTH_GUIDED_CONFIRM_WORRY_ACK_FALLBACK,
                    user.language,
                ).text

            summary = format_guided_readback_summary(profile, user.language)
            body = f"{ack_line}\n\n{summary}"
            interactive_payload = wrap_interactive_buttons(
                body, birth_readback_buttons(user.language)
            )
            outcome_box["reply"] = TurnReply(
                text=body,
                message_type="interactive",
                interactive=interactive_payload,
            )
            outcome_box["handled_by_goal_guided"] = True
            return NodeResult(
                outcome=NodeOutcome.HANDLED,
                detail="goal_guided_pending_confirm_worry_ack",
            )

        async def _maybe_trigger_goal_guided_reading(
            profile: BirthProfile,
            *,
            text_override: str | None = None,
        ) -> tuple[NodeResult | None, dict[str, Any]]:
            """Apply C3.3 deterministic probing cap and overview trigger."""
            eval_text = text if text_override is None else text_override
            gg_probe = evaluate_goal_guided_probing_turn(
                state.probing_state_json,
                text=eval_text,
                max_free_probes=max_free_probes,
            )
            if not gg_probe.should_trigger_reading:
                return None, gg_probe.updated_state
            state.probing_state_json = gg_probe.updated_state
            (
                probe_reply,
                probe_req,
            ) = await self._reading_orchestrator.handle_probing_turn(
                user=user,
                state=state,
                profile=profile,
                item=item,
                text=eval_text,
                max_free_probes=max_free_probes,
                force_reading=True,
                topic_override=gg_probe.topic,
                worry_override=gg_probe.worry,
                trigger_reason=gg_probe.reason,
            )
            if probe_reply is not None:
                outcome_box["reply"] = probe_reply
            if probe_req is not None:
                outcome_box["reading_req"] = probe_req
            outcome_box["handled_by_goal_guided"] = True
            return (
                NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail=f"goal_guided_reading_trigger:{gg_probe.reason}",
                ),
                gg_probe.updated_state,
            )

        async def _node_goal_guided(ctx: TurnContext) -> NodeResult:
            nonlocal active_profile, profile_is_confirmed
            if state.active_flow != "goal_guided" or not is_goal_guided_eligible(
                consent_status=user.consent_status,
                state=state,
            ):
                return NodeResult(outcome=NodeOutcome.CONTINUE)

            # C3.2: Deterministic PENDING_CONFIRM interception before GoalGuidedNode.
            if (
                state.stage == FlowStage.BIRTH_COLLECTION
                and active_profile is not None
                and active_profile.confirmation_status
                == ProfileConfirmStatus.PENDING_CONFIRM.value
            ):
                return await _handle_goal_guided_pending_confirm(active_profile)

            # C3.3: Deterministic PROBING cap & free-reading trigger for goal_guided.
            pending_probing_state: dict[str, Any] | None = None
            is_goal_guided_probing = (
                state.stage == FlowStage.PROBING
                and active_profile is not None
                and profile_is_confirmed
            )
            if is_goal_guided_probing and active_profile is not None:
                (
                    triggered,
                    pending_probing_state,
                ) = await _maybe_trigger_goal_guided_reading(active_profile)
                if triggered is not None:
                    return triggered

            memory, compacted, history = await _load_goal_guided_context()

            gg_outcome = await self._goal_guided_responder.respond(
                user=user,
                state=state,
                profile=active_profile,
                memory=memory,
                text=text,
                item=item,
                compacted_summary=compacted,
                history=history,
                reference_date=reference_date,
                underage_cutoff_years=underage_cutoff_years,
                child_safe_cutoff_years=child_safe_cutoff_years,
            )

            if gg_outcome.status == "fallback":
                logger.warning(
                    "goal_guided_fallback_to_deterministic",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    flow="goal_guided",
                    stage=state.stage.value,
                    reason=gg_outcome.fallback_reason,
                )
                if (
                    gg_outcome.fallback_reason == "guardrail_rejected"
                    and state.stage == FlowStage.BIRTH_COLLECTION
                    and gg_outcome.turn_brief is not None
                    and gg_outcome.turn_brief.missing_slots == ("display_name",)
                ):
                    outcome_box["reply"] = TurnReply(
                        text=render_reply(
                            MessageKey.BIRTH_GUIDED_COLLECT_ASK_NAME,
                            user.language,
                        ).text
                    )
                    outcome_box["handled_by_goal_guided"] = True
                    return NodeResult(
                        outcome=NodeOutcome.HANDLED,
                        detail="goal_guided_guardrail_ask_name_fallback",
                    )
                return NodeResult(outcome=NodeOutcome.CONTINUE)

            if pending_probing_state is not None:
                state.probing_state_json = pending_probing_state

            if gg_outcome.status == "age_clarification":
                outcome_box["reply"] = TurnReply(text=gg_outcome.reply_text or "")
                outcome_box["handled_by_goal_guided"] = True
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="goal_guided_age_clarification",
                )

            if gg_outcome.status == "underage_blocked":
                user.is_underage_blocked = True
                outcome_box["reply"] = TurnReply(text=gg_outcome.reply_text or "")
                outcome_box["handled_by_goal_guided"] = True
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="goal_guided_underage_blocked",
                )

            slot_fields = dict(gg_outcome.verified_slots)
            worry_val = slot_fields.pop("worry", None)
            if isinstance(worry_val, str) and worry_val.strip():
                probing = dict(state.probing_state_json or {})
                probing["worry"] = worry_val.strip()
                state.probing_state_json = probing

            if "birthplace" in slot_fields and "raw_birthplace" not in slot_fields:
                slot_fields["raw_birthplace"] = slot_fields.pop("birthplace")

            _birth_mutation_keys = (
                "birth_date",
                "birth_time",
                "raw_birthplace",
                "display_name",
            )
            if (
                active_profile is not None
                and active_profile.confirmation_status
                == ProfileConfirmStatus.CONFIRMED.value
                and any(k in slot_fields for k in _birth_mutation_keys)
            ):
                logger.info(
                    "goal_guided_confirmed_profile_edit_handoff",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    stage=state.stage.value,
                )
                return NodeResult(outcome=NodeOutcome.CONTINUE)

            prof_created = False
            if slot_fields or gg_outcome.is_under_12 or gg_outcome.location_result:
                if active_profile is None:
                    rel_val = slot_fields.get("relationship")
                    relationship = (
                        rel_val.strip().lower()
                        if isinstance(rel_val, str) and rel_val.strip()
                        else "self"
                    )
                    active_profile = BirthProfile(
                        profile_id=generate_id("prf_"),
                        user_id=user.user_id,
                        relationship=relationship,
                    )
                    prof_created = True
                _apply_verified_conv_v2_fields(active_profile, slot_fields)
                if gg_outcome.is_under_12:
                    active_profile.is_under_12 = True

            loc = gg_outcome.location_result
            if loc is not None and active_profile is not None:
                if loc.match_type == "exact" and loc.resolved is not None:
                    active_profile.resolved_city = loc.resolved.city
                    active_profile.resolved_state = loc.resolved.state
                    active_profile.latitude = loc.resolved.latitude
                    active_profile.longitude = loc.resolved.longitude
                    active_profile.timezone = loc.resolved.timezone
                elif loc.match_type == "ambiguous" and loc.candidates:
                    cand_dicts = [
                        {
                            "city": c.city,
                            "district": c.district,
                            "state": c.state,
                            "latitude": c.latitude,
                            "longitude": c.longitude,
                            "timezone": c.timezone,
                        }
                        for c in loc.candidates
                    ]
                    state.pending_city_candidates_json = {
                        "profile_id": active_profile.profile_id,
                        "attempts": 0,
                        "candidates": cand_dicts,
                    }
                    self._stage_guard.transition(
                        state,
                        FlowStage.CITY_DISAMBIGUATION,
                        reason="goal_guided_ambiguous_city",
                        turn_id=item.turn_id,
                        trace_id=item.trace_id,
                    )

            ready_for_guided_readback = (
                state.stage == FlowStage.BIRTH_COLLECTION
                and active_profile is not None
                and active_profile.confirmation_status
                != ProfileConfirmStatus.CONFIRMED.value
                and has_complete_guided_birth_slots(active_profile)
            )
            if ready_for_guided_readback and active_profile is not None:
                active_profile.confirmation_status = (
                    ProfileConfirmStatus.PENDING_CONFIRM.value
                )
                active_profile.readback_count = 1

            if active_profile is not None and (
                slot_fields
                or gg_outcome.is_under_12
                or loc is not None
                or ready_for_guided_readback
                or gg_outcome.goal_signal == "ready_for_confirm"
            ):
                if prof_created:
                    await uow.profiles.create(active_profile)
                    user.active_profile_id = active_profile.profile_id
                else:
                    await uow.profiles.save(active_profile)
                profile_is_confirmed = (
                    active_profile.confirmation_status
                    == ProfileConfirmStatus.CONFIRMED.value
                )

            if ready_for_guided_readback and active_profile is not None:
                summary = format_guided_readback_summary(active_profile, user.language)
                interactive_payload = wrap_interactive_buttons(
                    summary, birth_readback_buttons(user.language)
                )
                outcome_box["reply"] = TurnReply(
                    text=summary,
                    message_type="interactive",
                    interactive=interactive_payload,
                )
                outcome_box["handled_by_goal_guided"] = True
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="goal_guided_readback",
                )

            btn_interactive: dict[str, Any] | None = None
            if gg_outcome.selected_buttons:
                catalog_buttons = birth_readback_buttons(user.language)
                selected_set = set(gg_outcome.selected_buttons)
                matched_buttons = [
                    btn for btn in catalog_buttons if btn["id"] in selected_set
                ]
                if matched_buttons:
                    btn_interactive = wrap_interactive_buttons(
                        gg_outcome.reply_text or "",
                        matched_buttons,
                    )
            if is_goal_guided_probing:
                probing = dict(state.probing_state_json or {})
                probing["probe_count"] = int(probing.get("probe_count") or 0) + 1
                state.probing_state_json = probing
            outcome_box["reply"] = TurnReply(
                text=gg_outcome.reply_text or "",
                message_type="interactive" if btn_interactive is not None else "text",
                interactive=btn_interactive,
            )
            outcome_box["handled_by_goal_guided"] = True
            return NodeResult(outcome=NodeOutcome.HANDLED, detail="goal_guided")

        async def _node_side_talk(ctx: TurnContext) -> NodeResult:
            (
                legacy_side_reply,
                mind_decision,
            ) = await self._maybe_handle_legacy_side_talk_and_mind_pass(
                uow=uow,
                user=user,
                state=state,
                text=text,
                item=item,
                now=now,
                profile_is_confirmed=profile_is_confirmed,
                pending_alerts=pending_alerts,
            )
            outcome_box["mind_decision"] = mind_decision
            if legacy_side_reply is not None:
                outcome_box["reply"] = legacy_side_reply
                return NodeResult(outcome=NodeOutcome.HANDLED, detail="side_talk")

            if state.active_flow == "legacy":
                has_paid_credits = (
                    prefetched_has_paid_credits
                    if state.stage
                    not in {
                        FlowStage.POST_OVERVIEW,
                        FlowStage.PROBING,
                        FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
                    }
                    else False
                )
                precheck = evaluate_legacy_prechecks(
                    text,
                    has_confirmed_profile=profile_is_confirmed,
                    has_received_free_overview=state.has_received_free_overview,
                    has_paid_credits=has_paid_credits,
                    has_pending_payment_link=bool(state.pending_payment_order_id),
                )
                if precheck.kind == "resend_payment_link":
                    raw_preferred = (
                        state.live_sheet_json.get("pending_payment_pack_id")
                        if isinstance(state.live_sheet_json, dict)
                        else None
                    )
                    preferred_pack_id = (
                        raw_preferred.strip()
                        if isinstance(raw_preferred, str) and raw_preferred.strip()
                        else None
                    )
                    outcome_box["pending_resend"] = _PendingResendPaymentLink(
                        user_id=user.user_id,
                        preferred_pack_id=preferred_pack_id,
                        mind_decision=mind_decision,
                        apply_mind_pass=(state.stage == FlowStage.BIRTH_COLLECTION),
                    )
                    return NodeResult(
                        outcome=NodeOutcome.HANDLED,
                        detail="resend_payment_link",
                    )
                if (
                    precheck.kind not in {"none", "paid_question_ack"}
                    and precheck.reply_text
                ):
                    outcome_box["reply"] = _with_mind_pass(
                        TurnReply(text=precheck.reply_text)
                    )
                    return NodeResult(
                        outcome=NodeOutcome.HANDLED,
                        detail=f"precheck:{precheck.kind}",
                    )
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        async def _node_chart_request(ctx: TurnContext) -> NodeResult:
            if (
                active_profile is not None
                and profile_is_confirmed
                and is_chart_request(text)
            ):
                outcome = await self._chart_reuse_service.resolve_chart_image(
                    uow,
                    profile=active_profile,
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                )
                if outcome.media_id is not None:
                    outcome_box["reply"] = TurnReply(
                        message_type="image",
                        media_id=outcome.media_id,
                        caption=render_reply(MessageKey.BIRTH_CHART_CAPTION).text,
                    )
                else:
                    outcome_box["reply"] = TurnReply(text=outcome.apology_text)
                return NodeResult(outcome=NodeOutcome.HANDLED, detail="chart_request")
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        async def _node_precautionary(ctx: TurnContext) -> NodeResult:
            if (
                state.pending_precautionary_json is not None
                or state.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
            ):
                pending_action = (
                    str(state.pending_precautionary_json.get("action_type") or "")
                    if isinstance(state.pending_precautionary_json, dict)
                    else ""
                )
                if pending_action == "post_confirm_edit":
                    outcome_box[
                        "reply"
                    ] = await self._birth_service.handle_precautionary_reply(
                        uow,
                        user=user,
                        state=state,
                        item=item,
                        text=text,
                        interactive_reply=interactive_reply,
                    )
                else:
                    (
                        prec_reply,
                        prec_req,
                    ) = await self._reading_orchestrator.handle_precautionary_reply(
                        uow,
                        user=user,
                        state=state,
                        item=item,
                        text=text,
                        interactive_reply=interactive_reply,
                    )
                    outcome_box["reply"] = prec_reply
                    outcome_box["reading_req"] = prec_req
                return NodeResult(outcome=NodeOutcome.HANDLED, detail="precautionary")
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        async def _node_birth_and_city(ctx: TurnContext) -> NodeResult:
            if state.stage == FlowStage.CITY_DISAMBIGUATION:
                outcome_box[
                    "reply"
                ] = await self._birth_service.handle_city_disambiguation(
                    uow,
                    user=user,
                    state=state,
                    item=item,
                    text=text,
                    interactive_reply=interactive_reply,
                    max_attempts=max_city_attempts,
                )
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="city_disambiguation",
                )

            if state.stage == FlowStage.BIRTH_COLLECTION and not profile_is_confirmed:
                if (
                    self._astrology_client is None
                    and self._orders_client is None
                    and self._media_client is None
                ):
                    return NodeResult(
                        outcome=NodeOutcome.HANDLED,
                        detail="birth_clients_unavailable",
                    )
                birth_reply = await self._birth_service.handle_birth_collection(
                    uow,
                    user=user,
                    state=state,
                    item=item,
                    text=text,
                    interactive_reply=interactive_reply,
                    reference_date=reference_date,
                    defaults=uncertainty_defaults,
                    auto_confirm_readback_count=auto_confirm_readback_count,
                    underage_cutoff_years=underage_cutoff_years,
                    child_safe_cutoff_years=child_safe_cutoff_years,
                )
                outcome_box["reply"] = _with_mind_pass(birth_reply)
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="birth_collection",
                )

            if (
                active_profile is not None
                and profile_is_confirmed
                and is_post_confirm_edit_request(text)
            ):
                outcome_box[
                    "reply"
                ] = await self._birth_service.handle_post_confirm_edit(
                    uow,
                    user=user,
                    state=state,
                    profile=active_profile,
                    item=item,
                    text=text,
                    interactive_reply=interactive_reply,
                    reference_date=reference_date,
                    defaults=uncertainty_defaults,
                )
                return NodeResult(
                    outcome=NodeOutcome.HANDLED,
                    detail="post_confirm_edit",
                )

            family_rel = detect_family_relationship(text)
            if family_rel is not None:
                probe = extract_birth_details(
                    text=text,
                    interactive_reply=interactive_reply,
                    reference_date=reference_date,
                    defaults=uncertainty_defaults,
                )
                if (
                    probe.birth_date is not None
                    or probe.partial_dob is not None
                    or probe.birth_time is not None
                    or probe.raw_birthplace is not None
                ):
                    outcome_box[
                        "reply"
                    ] = await self._birth_service.handle_new_family_profile(
                        uow,
                        user=user,
                        state=state,
                        item=item,
                        relationship=family_rel,
                        text=text,
                        interactive_reply=interactive_reply,
                        reference_date=reference_date,
                        defaults=uncertainty_defaults,
                        underage_cutoff_years=underage_cutoff_years,
                        child_safe_cutoff_years=child_safe_cutoff_years,
                    )
                    return NodeResult(
                        outcome=NodeOutcome.HANDLED,
                        detail="family_profile",
                    )
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        async def _node_probing(ctx: TurnContext) -> NodeResult:
            if (
                active_profile is not None
                and profile_is_confirmed
                and state.stage == FlowStage.PROBING
            ):
                (
                    probe_reply,
                    probe_req,
                ) = await self._reading_orchestrator.handle_probing_turn(
                    user=user,
                    state=state,
                    profile=active_profile,
                    item=item,
                    text=text,
                    max_free_probes=max_free_probes,
                )
                outcome_box["reply"] = probe_reply
                outcome_box["reading_req"] = probe_req
                return NodeResult(outcome=NodeOutcome.HANDLED, detail="probing")
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        async def _node_reading(ctx: TurnContext) -> NodeResult:
            if (
                active_profile is not None
                and profile_is_confirmed
                and state.stage in {FlowStage.POST_OVERVIEW, FlowStage.PAID_PROBING}
            ):
                (
                    post_reply,
                    post_req,
                ) = await self._reading_orchestrator.handle_post_overview_turn(
                    user=user,
                    state=state,
                    profile=active_profile,
                    item=item,
                    text=text,
                    max_free_followups=max_free_followups,
                )
                outcome_box["reply"] = post_reply
                outcome_box["reading_req"] = post_req
                return NodeResult(outcome=NodeOutcome.HANDLED, detail="post_overview")

            outcome_box["reply"] = _with_mind_pass(
                TurnReply(
                    text=render_reply(MessageKey.PROBING_WELCOME_ASK_QUESTION).text
                )
            )
            return NodeResult(outcome=NodeOutcome.HANDLED, detail="welcome_fallback")

        async def _noop_continue(ctx: TurnContext) -> NodeResult:
            return NodeResult(outcome=NodeOutcome.CONTINUE)

        flow_ctx = TurnContext(
            turn_id=item.turn_id,
            user_id=user.user_id,
            trace_id=item.trace_id,
            handlers={
                "priority_gates": _noop_continue,
                "language": _noop_continue,
                "compaction": _noop_continue,
                "utr_side_flow": _noop_continue,
                "balance_check": _noop_continue,
                "conv_v2": _node_conv_v2,
                "goal_guided": _node_goal_guided,
                "side_talk": _node_side_talk,
                "chart_request": _node_chart_request,
                "precautionary": _node_precautionary,
                "birth_and_city": _node_birth_and_city,
                "repeat_reading": _noop_continue,
                "probing": _node_probing,
                "reading": _node_reading,
            },
        )
        await self._flow_runner.run(flow_ctx)
        return (
            outcome_box["reply"],
            outcome_box["reading_req"],
            outcome_box["handled_by_conv_v2"] or outcome_box["handled_by_goal_guided"],
            outcome_box["pending_resend"],
        )

    async def _try_conv_v2_turn(
        self,
        *,
        uow: TurnWorkRepos,
        user: UserAccount,
        state: ConversationState,
        text: str,
        item: TurnQueueItem,
        pending_alerts: list[AlertPayload] | None = None,
    ) -> TurnReply | None:
        """Attempt one Conversational v2 turn; return None to fall back to Legacy."""
        if self._llm_client is None:
            return None
        try:
            prompt = render_prompt(PromptKey.CONV_V2_AGENT)
            logger.info(
                "llm_prompt_invoked",
                **prompt.log_fields(),
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
            resp = await self._llm_client.generate(
                task_type=prompt.task_type,
                instructions=prompt.instructions,
                inputs=[{"role": "user", "content": text}],
                expected_output_format=prompt.expected_output_format,
                output_schema=prompt.output_schema,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
            result_json = (
                resp.get("result_json")
                if isinstance(resp, dict) and isinstance(resp.get("result_json"), dict)
                else None
            )
            if result_json is None:
                return None
            raw_reply = result_json.get("reply_text")
            if not isinstance(raw_reply, str) or not raw_reply.strip():
                return None

            active_prof: BirthProfile | None = None
            extracted = result_json.get("extracted")
            if isinstance(extracted, dict):
                verified = verify_extracted_fields(
                    user_text=text,
                    extracted=extracted,
                )
                if verified.verified_fields:
                    active_prof = (
                        await uow.profiles.get_by_id(user.active_profile_id)
                        if user.active_profile_id
                        else None
                    )
                    if active_prof is None:
                        rel_val = verified.verified_fields.get("relationship")
                        relationship = (
                            rel_val.strip().lower()
                            if isinstance(rel_val, str) and rel_val.strip()
                            else "self"
                        )
                        active_prof = BirthProfile(
                            profile_id=generate_id("prf_"),
                            user_id=user.user_id,
                            relationship=relationship,
                        )
                        _apply_verified_conv_v2_fields(
                            active_prof, verified.verified_fields
                        )
                        await uow.profiles.create(active_prof)
                        user.active_profile_id = active_prof.profile_id
                    else:
                        _apply_verified_conv_v2_fields(
                            active_prof, verified.verified_fields
                        )
                        await uow.profiles.save(active_prof)

            merged_sheet = dict(state.live_sheet_json or {})
            live_sheet = result_json.get("live_sheet")
            if isinstance(live_sheet, dict):
                merged_sheet.update(live_sheet)

            if should_skip_readback_on_estimate(
                estimate_applied=bool(merged_sheet.get("estimate_applied"))
            ):
                merged_sheet["skip_readback"] = True
                if active_prof is None and user.active_profile_id:
                    active_prof = await uow.profiles.get_by_id(user.active_profile_id)
                if (
                    active_prof is not None
                    and active_prof.birth_date is not None
                    and active_prof.birth_time is not None
                    and bool(active_prof.raw_birthplace)
                    and active_prof.confirmation_status
                    != ProfileConfirmStatus.CONFIRMED.value
                ):
                    profile_dirty = False
                    if (
                        (active_prof.latitude is None or active_prof.longitude is None)
                        and active_prof.raw_birthplace
                        and self._astrology_client is not None
                    ):
                        try:
                            loc = await self._astrology_client.resolve_location(
                                query=active_prof.raw_birthplace,
                                trace_id=item.trace_id,
                                turn_id=item.turn_id,
                            )
                            if loc.match_type == "exact" and loc.resolved is not None:
                                active_prof.resolved_city = loc.resolved.city
                                active_prof.latitude = loc.resolved.latitude
                                active_prof.longitude = loc.resolved.longitude
                                active_prof.timezone = loc.resolved.timezone
                                profile_dirty = True
                        except Exception as loc_exc:
                            logger.warning(
                                "conv_v2_location_resolve_failed",
                                trace_id=item.trace_id,
                                turn_id=item.turn_id,
                                user_id=user.user_id,
                                error_type=type(loc_exc).__name__,
                            )
                    if (
                        active_prof.latitude is not None
                        and active_prof.longitude is not None
                    ):
                        active_prof.confirmation_status = (
                            ProfileConfirmStatus.CONFIRMED.value
                        )
                        profile_dirty = True
                    if profile_dirty:
                        await uow.profiles.save(active_prof)

            stop_decision = evaluate_conv_v2_stop_condition(
                probe_count=_safe_int(merged_sheet.get("probe_count"), 0),
                latest_answer_word_count=_safe_int(
                    merged_sheet.get("latest_answer_word_count"),
                    len((text or "").split()),
                ),
                is_hurried_or_irritated=bool(
                    merged_sheet.get("is_hurried_or_irritated")
                ),
                exchange_count=_safe_int(merged_sheet.get("exchange_count"), 0),
            )
            should_stop = False
            if stop_decision.should_stop:
                merged_sheet["stop_reason"] = stop_decision.reason
                should_stop = True
            elif merged_sheet.get("should_stop"):
                merged_sheet["stop_reason"] = (
                    merged_sheet.get("stop_reason") or "model_stop"
                )
                should_stop = True

            if should_stop and state.stage == FlowStage.BIRTH_COLLECTION:
                if active_prof is None and user.active_profile_id:
                    active_prof = await uow.profiles.get_by_id(user.active_profile_id)
                if (
                    active_prof is not None
                    and active_prof.confirmation_status
                    == ProfileConfirmStatus.CONFIRMED.value
                    and active_prof.latitude is not None
                    and active_prof.longitude is not None
                ):
                    self._stage_guard.transition(
                        state,
                        FlowStage.PROBING,
                        reason="conv_v2_stop_condition",
                        trace_id=item.trace_id,
                        turn_id=item.turn_id,
                    )

            if merged_sheet:
                state.live_sheet_json = merged_sheet

            logger.info(
                "conv_v2_turn_handled",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                flow="conv_v2",
                stage=state.stage.value,
                status="ok",
            )
            return TurnReply(text=raw_reply.strip())
        except Exception as exc:
            logger.warning(
                "conv_v2_turn_error",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                flow="conv_v2",
                stage=state.stage.value,
                error_type=type(exc).__name__,
                status="error",
            )
            alert = AlertPayload(
                service="conversation-brain",
                severity="warning",
                category="conv_v2_llm_error",
                message=f"Conversational v2 LLM error: {type(exc).__name__}",
                context={
                    "turn_id": item.turn_id,
                    "user_id": user.user_id,
                    "trace_id": item.trace_id,
                    "stage": state.stage.value,
                },
            )
            if pending_alerts is not None:
                pending_alerts.append(alert)
            else:
                await self._alert_sink.emit(alert)
            return None

    async def _maybe_handle_legacy_side_talk_and_mind_pass(
        self,
        *,
        uow: TurnWorkRepos,
        user: UserAccount,
        state: ConversationState,
        text: str,
        item: TurnQueueItem,
        now: datetime,
        profile_is_confirmed: bool,
        pending_alerts: list[AlertPayload] | None,
    ) -> tuple[TurnReply | None, MindPassDecision | None]:
        """Handle Legacy static side-talk, small-talk LLM chat, and Mind Pass."""
        if not text.strip() or state.active_flow != "legacy":
            return None, None

        memory = await uow.memories.get(user.user_id)
        existing_facts = tuple(memory.facts_json) if memory is not None else ()
        extracted_inline = _extract_inline_memory_facts(text)
        mind_decision = evaluate_mind_pass(
            text=text,
            turn_kind="normal",
            now=now,
            last_angry_alert_at=state.last_angry_alert_at,
            existing_facts=existing_facts,
            extracted_facts=extracted_inline,
        )

        # Persist anger alert cooldown & queue ops alert when triggered
        if mind_decision.emit_angry_alert:
            state.last_angry_alert_at = mind_decision.new_last_angry_alert_at
            alert = AlertPayload(
                service="conversation-brain",
                severity="warning",
                category="angry_human_request",
                message="User expressed anger or requested human support",
                context={
                    "turn_id": item.turn_id,
                    "user_id": user.user_id,
                    "trace_id": item.trace_id,
                    "stage": state.stage.value,
                },
            )
            if pending_alerts is not None:
                pending_alerts.append(alert)
            else:
                await self._alert_sink.emit(alert)

        if memory is not None and mind_decision.extracted_facts != existing_facts:
            memory.facts_json = list(mind_decision.extracted_facts)
            await uow.memories.save(memory)
        elif memory is None and mind_decision.extracted_facts:
            await uow.memories.create(
                UserLongTermMemory(
                    user_id=user.user_id,
                    facts_json=list(mind_decision.extracted_facts),
                )
            )

        # Static rule-matched side-talk (preserves stage)
        side = evaluate_side_talk(
            text,
            stage=state.stage.value,
            language=user.language,
        )
        if side.matched and side.reply_text:
            final_text = apply_mind_pass_to_reply(side.reply_text, mind_decision)
            return TurnReply(text=final_text), mind_decision

        # If user is angry and needs human help, acknowledge warmly regardless of
        # profile confirmation status
        if mind_decision.emit_angry_alert:
            base = render_reply(MessageKey.PROBING_MIND_PASS_ANGRY_TEAM_ACK).text
            return (
                TurnReply(text=apply_mind_pass_to_reply(base, mind_decision)),
                mind_decision,
            )

        # Unmatched small talk in probing stage without a confirmed profile -> LLM chat
        if (
            not profile_is_confirmed
            and state.stage == FlowStage.PROBING
            and side.needs_llm_companion
            and self._llm_client is not None
        ):
            try:
                prompt = render_prompt(PromptKey.PROBING_COMPANION)
                logger.info(
                    "llm_prompt_invoked",
                    **prompt.log_fields(),
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                )
                resp = await self._llm_client.generate(
                    task_type=prompt.task_type,
                    instructions=prompt.instructions,
                    inputs=[{"role": "user", "content": text}],
                    expected_output_format=prompt.expected_output_format,
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                )
                chat_text = resp.get("text") if isinstance(resp, dict) else None
                if isinstance(chat_text, str) and chat_text.strip():
                    return (
                        TurnReply(
                            text=apply_mind_pass_to_reply(
                                chat_text.strip(), mind_decision
                            )
                        ),
                        mind_decision,
                    )
            except Exception as exc:
                logger.warning(
                    "legacy_side_talk_chat_failed",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    error_type=type(exc).__name__,
                    status="chat_error",
                )

        return None, mind_decision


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


async def _merge_and_commit_user_state(
    uow: BrainUnitOfWork,
    *,
    user: UserAccount,
    state: ConversationState,
    user_id: str,
    flush_buffer: ShortUoWBuffer | None = None,
) -> None:
    """Lock conversation_states first, flush buffered writes, merge controls, commit."""
    locked_state = await uow.states.get_for_update(user_id)
    if flush_buffer is not None:
        await flush_buffer.flush(uow)
    if locked_state is not None:
        state.suppress_delivery = locked_state.suppress_delivery
        state.active_turn_id = locked_state.active_turn_id
        state.active_turn_locked_until = locked_state.active_turn_locked_until
        state.active_hold_id = locked_state.active_hold_id
        state.active_turn_is_paid = locked_state.active_turn_is_paid
    await uow.users.save(user)
    await uow.states.save(state)
    await uow.commit()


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
