"""ReadingOrchestrator: probing, follow-ups, precautionary confirm, hold & delivery."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.alerts import AlertPayload, AlertSink
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from shared.logging import get_logger

from conversation_brain.application.birth_collection_service import TurnReply
from conversation_brain.application.compaction_service import CompactionService
from conversation_brain.domain.compaction_rules import estimate_message_tokens
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    HoldSettlementOutboxItem,
    TurnQueueItem,
    UserAccount,
)
from conversation_brain.domain.errors import (
    AstrologyError,
    LlmError,
    OrdersConflictError,
    OrdersPermanentError,
    OrdersTransientError,
)
from conversation_brain.domain.probing_rules import (
    detect_topic,
    evaluate_probing_turn,
    is_repeat_last_reading_request,
    parse_precautionary_choice,
    precautionary_buttons,
)
from conversation_brain.domain.reading_rules import (
    build_fetched_chart_context,
    build_followup_chat_prompt,
    build_followup_classifier_prompt,
    build_last_reading_cache,
    build_reading_prompt,
    build_saar_prompt,
    detect_reading_overrides,
    split_reading_parts,
)
from conversation_brain.domain.state_machine import (
    FlowStage,
    OutboxAction,
    OutboxStatus,
)
from conversation_brain.ports.clients import (
    AstrologyClient,
    KundliResult,
    LlmClient,
    MessagingGatewayClient,
    OrdersClient,
)
from conversation_brain.ports.providers import (
    ScriptureEnrichment,
    ScriptureKnowledgePort,
)
from conversation_brain.ports.repositories import BrainUnitOfWork

logger = get_logger("conversation_brain.application.reading_orchestrator")

_TURN_LEASE_SECONDS = 120
_IMMEDIATE_SETTLEMENT_ATTEMPTS = 3


@dataclass(frozen=True)
class ReadingExecutionRequest:
    """Descriptor passed outside the short UoW for long-running reading delivery."""

    user: UserAccount
    profile: BirthProfile
    item: TurnQueueItem
    action_type: str
    question: str
    topic: str


def _extract_llm_text(response: dict[str, Any]) -> str:
    val = response.get("result_text")
    if val is None:
        val = response.get("text")
    return str(val or "").strip()


def _extract_llm_json(response: dict[str, Any]) -> dict[str, Any] | None:
    val = response.get("result_json")
    if not isinstance(val, dict):
        val = response.get("structured_output")
    return val if isinstance(val, dict) else None


class ReadingOrchestrator:
    """Orchestrates probing, follow-ups, precautionary notices, holds & delivery."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], BrainUnitOfWork],
        gateway_client: MessagingGatewayClient,
        orders_client: OrdersClient | None,
        astrology_client: AstrologyClient | None,
        llm_client: LlmClient | None,
        scripture_port: ScriptureKnowledgePort | None,
        compaction_service: CompactionService,
        alert_sink: AlertSink,
        config_store: RuntimeConfigStore,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._gateway_client = gateway_client
        self._orders_client = orders_client
        self._astrology_client = astrology_client
        self._llm_client = llm_client
        self._scripture_port = scripture_port
        self._compaction_service = compaction_service
        self._alert_sink = alert_sink
        self._config_store = config_store
        self._clock = clock

    async def handle_probing_turn(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        text: str,
        max_free_probes: int,
    ) -> tuple[TurnReply | None, ReadingExecutionRequest | None]:
        """Advance durable probing state with 0 holds; start overview on stop."""
        decision = evaluate_probing_turn(
            state.probing_state_json,
            text=text,
            max_free_probes=max_free_probes,
        )
        state.probing_state_json = decision.updated_state

        if not decision.should_stop:
            state.stage = FlowStage.PROBING
            logger.info(
                "probing_question_sent",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                stage=FlowStage.PROBING.value,
                status="probing",
                probe_count=decision.updated_state.get("probe_count", 0),
            )
            return TurnReply(text=decision.question_to_ask), None

        state.stage = FlowStage.GENERATING_READING
        logger.info(
            "probing_completed",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            stage=FlowStage.GENERATING_READING.value,
            status="generating_reading",
        )
        return None, ReadingExecutionRequest(
            user=user,
            profile=profile,
            item=item,
            action_type="initial_overview",
            question=decision.worry or text,
            topic=decision.topic,
        )

    async def handle_post_overview_turn(
        self,
        *,
        user: UserAccount,
        state: ConversationState,
        profile: BirthProfile,
        item: TurnQueueItem,
        text: str,
        max_free_followups: int,
    ) -> tuple[TurnReply | None, ReadingExecutionRequest | None]:
        """Handle repeat cache, in-context follow-ups, or new paid topic entitlement."""
        if is_repeat_last_reading_request(text) and isinstance(
            state.last_reading_cache_json, dict
        ):
            cached = state.last_reading_cache_json
            parts_raw = cached.get("parts")
            parts = (
                [str(p) for p in parts_raw if p] if isinstance(parts_raw, list) else []
            )
            saar = cached.get("saar")
            blocks = list(parts)
            if isinstance(saar, str) and saar.strip():
                blocks.append(saar.strip())
            if blocks:
                logger.info(
                    "repeat_last_reading_served",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                    user_id=user.user_id,
                    stage=state.stage.value,
                    status="cached_repeat",
                )
                return TurnReply(text="\n\n".join(blocks)), None

        # Step 1: In-context follow-up classifier (0 credits when under cap / unlimited)
        ctx = state.fetched_chart_context_json
        if isinstance(ctx, dict) and self._llm_client is not None:
            used = int(ctx.get("free_followups_used") or 0)
            under_cap = max_free_followups == 0 or used < max_free_followups
            if under_cap:
                is_followup = await self._classify_followup(
                    question=text,
                    chart_context=ctx,
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                )
                if is_followup:
                    answer = await self._answer_followup(
                        question=text,
                        chart_context=ctx,
                        language=user.language,
                        trace_id=item.trace_id,
                        turn_id=item.turn_id,
                    )
                    updated_ctx = dict(ctx)
                    updated_ctx["free_followups_used"] = used + 1
                    state.fetched_chart_context_json = updated_ctx
                    logger.info(
                        "in_context_followup_answered",
                        trace_id=item.trace_id,
                        turn_id=item.turn_id,
                        user_id=user.user_id,
                        stage=state.stage.value,
                        status="free_followup",
                        free_followups_used=used + 1,
                    )
                    return TurnReply(text=answer), None

        # Step 2: Paid entitlement check & precautionary notice (0 hold)
        if self._orders_client is None:
            return TurnReply(text="Namaste! Aap apna sawaal pooch sakte hain."), None

        try:
            ent = await self._orders_client.check_entitlement(
                user_id=user.user_id,
                action_type="deep_question",
                profile_id=profile.profile_id,
                trace_id=item.trace_id,
                turn_id=item.turn_id,
            )
        except (OrdersConflictError, OrdersTransientError, OrdersPermanentError) as exc:
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="error",
                    category="orders_entitlement_failed",
                    message=f"Entitlement check failed: {exc.domain_status}",
                    context={
                        "trace_id": item.trace_id,
                        "turn_id": item.turn_id,
                        "user_id": user.user_id,
                    },
                )
            )
            return (
                TurnReply(
                    text=(
                        "Kshama karein, abhi credits check nahi ho pa rahe hain. "
                        "Kripya thodi der baad dobara koshish karein."
                    )
                ),
                None,
            )

        if not ent.eligible:
            logger.info(
                "paid_reading_insufficient_credits",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                stage=state.stage.value,
                status="insufficient_credits",
            )
            return (
                TurnReply(
                    text=(
                        "Is gehre prashna ki reading ke liye aapke wallet mein "
                        "paryapt credits nahi hain. Kripya credits recharge karein."
                    )
                ),
                None,
            )

        topic = detect_topic(text)
        action_type = ent.resolved_action_type or "deep_question"
        state.pending_precautionary_json = {
            "action_type": action_type,
            "credits_required": ent.credits_required,
            "profile_id": profile.profile_id,
            "question": text,
            "topic": topic,
        }
        state.stage = FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
        logger.info(
            "precautionary_notice_sent",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM.value,
            status="awaiting_confirm",
        )
        return (
            TurnReply(
                text=(
                    f"Is gehre prashna ki reading mein {ent.credits_required} credit "
                    "lagega. Kya aap aage badhna chahte hain?"
                ),
                interactive=precautionary_buttons(),
            ),
            None,
        )

    async def handle_precautionary_reply(
        self,
        uow: BrainUnitOfWork,
        *,
        user: UserAccount,
        state: ConversationState,
        item: TurnQueueItem,
        text: str,
        interactive_reply: dict[str, Any] | None,
    ) -> tuple[TurnReply | None, ReadingExecutionRequest | None]:
        """Handle Confirm / Cancel for a pending paid reading precautionary notice."""
        pending = state.pending_precautionary_json
        if not isinstance(pending, dict):
            state.stage = FlowStage.POST_OVERVIEW
            return TurnReply(text="Koi pending confirmation nahi hai."), None

        choice = parse_precautionary_choice(text, interactive_reply)
        if choice == "cancel":
            state.pending_precautionary_json = None
            state.stage = FlowStage.POST_OVERVIEW
            logger.info(
                "precautionary_cancelled",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                stage=FlowStage.POST_OVERVIEW.value,
                status="cancelled",
            )
            return (
                TurnReply(
                    text=(
                        "Theek hai, koi credit nahi kata gaya hai. "
                        "Aap jab chahein dobara pooch sakte hain."
                    )
                ),
                None,
            )

        if choice != "confirm":
            return (
                TurnReply(
                    text="Kripya Confirm ya Cancel par tap karein.",
                    interactive=precautionary_buttons(),
                ),
                None,
            )

        profile_id = str(pending.get("profile_id") or user.active_profile_id or "")
        profile = await uow.profiles.get_by_id(profile_id) if profile_id else None
        if profile is None and user.active_profile_id:
            profile = await uow.profiles.get_by_id(user.active_profile_id)
        if profile is None:
            state.pending_precautionary_json = None
            state.stage = FlowStage.POST_OVERVIEW
            return TurnReply(text="Kshama karein, aapki profile nahi mil saki."), None

        action_type = str(pending.get("action_type") or "deep_question")
        question = str(pending.get("question") or text)
        topic = str(pending.get("topic") or detect_topic(question))

        state.pending_precautionary_json = None
        state.stage = FlowStage.GENERATING_READING
        logger.info(
            "precautionary_confirmed",
            trace_id=item.trace_id,
            turn_id=item.turn_id,
            user_id=user.user_id,
            stage=FlowStage.GENERATING_READING.value,
            status="confirmed",
        )
        return None, ReadingExecutionRequest(
            user=user,
            profile=profile,
            item=item,
            action_type=action_type,
            question=question,
            topic=topic,
        )

    async def execute_reading(self, req: ReadingExecutionRequest) -> None:
        """Reserve hold, run heartbeat, generate reading + SAAR, deliver & settle."""
        if (
            self._orders_client is None
            or self._astrology_client is None
            or self._llm_client is None
        ):
            await self._reset_stage_after_abort(req.user.user_id)
            await self._send_text(
                req.item,
                idempotency_key=f"msg:{req.item.turn_id}:apology:a1",
                text=(
                    "Kshama karein, abhi reading seva uplabdh nahi hai. "
                    "Kripya thodi der baad dobara koshish karein."
                ),
            )
            return

        heartbeat_interval = float(
            await self._config_store.get("hold_heartbeat_interval_sec")
        )
        hold_ceiling = float(await self._config_store.get("hold_max_ceiling_sec"))
        max_part_chars = int(await self._config_store.get("voice_part_max_chars"))
        is_paid = req.action_type != "initial_overview"

        # Step 4: Reserve hold
        try:
            hold = await self._orders_client.reserve_hold(
                user_id=req.user.user_id,
                action_type=req.action_type,
                profile_id=req.profile.profile_id,
                idempotency_key=f"hold:{req.item.turn_id}",
                turn_id=req.item.turn_id,
                trace_id=req.item.trace_id,
            )
        except OrdersConflictError as exc:
            await self._reset_stage_after_abort(req.user.user_id)
            if "Hold Already Active" in exc.domain_status:
                await self._send_text(
                    req.item,
                    idempotency_key=f"msg:{req.item.turn_id}:wait:a1",
                    text=(
                        "Aapki pichli reading abhi taiyaar ho rahi hai, "
                        "kripya thoda intezaar karein."
                    ),
                )
            else:
                await self._send_text(
                    req.item,
                    idempotency_key=f"msg:{req.item.turn_id}:paywall:a1",
                    text=(
                        "Aapke wallet mein paryapt credits nahi hain. "
                        "Kripya credits recharge karein."
                    ),
                )
            return
        except (OrdersTransientError, OrdersPermanentError) as exc:
            await self._reset_stage_after_abort(req.user.user_id)
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="error",
                    category="orders_reserve_hold_failed",
                    message=f"reserve_hold failed: {exc.domain_status}",
                    context={
                        "trace_id": req.item.trace_id,
                        "turn_id": req.item.turn_id,
                        "user_id": req.user.user_id,
                    },
                )
            )
            await self._send_text(
                req.item,
                idempotency_key=f"msg:{req.item.turn_id}:apology:a1",
                text=(
                    "Kshama karein, abhi technical samasya ke kaaran reading "
                    "shuru nahi ho saki. Kripya thodi der baad koshish karein."
                ),
            )
            return

        hold_id = hold.hold_id
        async with self._uow_factory() as uow:
            st = await uow.states.get_for_update(req.user.user_id)
            if st is not None:
                st.active_hold_id = hold_id
                st.active_turn_is_paid = is_paid
                await uow.states.save(st)
            await uow.commit()

        started_mono = time.monotonic()
        abort_state: dict[str, str | None] = {"reason": None}
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(
                hold_id=hold_id,
                turn_id=req.item.turn_id,
                trace_id=req.item.trace_id,
                interval_sec=heartbeat_interval,
                ceiling_sec=hold_ceiling,
                started_mono=started_mono,
                abort_state=abort_state,
            )
        )

        try:
            # Step 5a: Fetch chart (silent re-create on 404)
            chart = await self._fetch_or_recreate_chart(req)
            if chart is None:
                await self._release_and_apologize(
                    req=req,
                    hold_id=hold_id,
                    apology=(
                        "Kshama karein, abhi aapki Kundli jaankari nahi mil pa "
                        "rahi hai. Aapke koi credits nahi kate hain."
                    ),
                    alert_category="astrology_chart_failed",
                    alert_message="Failed to fetch or re-create Kundli chart",
                )
                return

            overrides = detect_reading_overrides(
                is_under_12=req.profile.is_under_12,
                question=req.question,
                topic=req.topic,
            )

            # Step 5b: Fetch transits
            try:
                transits = await self._astrology_client.get_transits(
                    kundli_id=chart.kundli_id,
                    include_marriage_windows=overrides.include_marriage_windows,
                    trace_id=req.item.trace_id,
                    turn_id=req.item.turn_id,
                )
            except AstrologyError as exc:
                await self._release_and_apologize(
                    req=req,
                    hold_id=hold_id,
                    apology=(
                        "Kshama karein, abhi grah gochar (transits) seva mein "
                        "samasya hai. Aapke koi credits nahi kate hain."
                    ),
                    alert_category="astrology_transits_failed",
                    alert_message=f"get_transits failed: {exc.domain_status}",
                )
                return

            # Step 5c: Scripture enrichment (non-fatal)
            scripture: ScriptureEnrichment | None = None
            if self._scripture_port is not None:
                try:
                    scripture = await self._scripture_port.enrich_remedies(
                        topic=req.topic,
                        chart_summary=str(chart.raw_data or chart.kundli_id)[:400],
                        language=req.user.language,
                        constraints=list(overrides.instruction_clauses),
                        trace_id=req.item.trace_id,
                        turn_id=req.item.turn_id,
                    )
                except Exception as exc:
                    logger.warning(
                        "scripture_port_failed_non_fatal",
                        trace_id=req.item.trace_id,
                        turn_id=req.item.turn_id,
                        user_id=req.user.user_id,
                        error_type=type(exc).__name__,
                    )
                    scripture = None

            # Step 5d: Generate reading via LLM (with 1 force-compaction retry on 422)
            reading_text, refusal = await self._generate_reading_with_retry(
                req=req,
                chart=chart,
                transits_data=transits.raw_data,
                scripture=scripture,
                overrides=overrides,
            )
            if refusal:
                await self._settle_hold_with_outbox(
                    hold_id=hold_id,
                    action=OutboxAction.RELEASE,
                    idempotency_key=f"release:{req.item.turn_id}",
                    reason="caller_release",
                    trace_id=req.item.trace_id,
                    turn_id=req.item.turn_id,
                )
                await self._reset_stage_after_abort(req.user.user_id)
                await self._send_text(
                    req.item,
                    idempotency_key=f"msg:{req.item.turn_id}:refusal:a1",
                    text=(
                        "Kshama karein, main is prashna ka uttar is roop mein "
                        "nahi de sakta. Aapke koi credits nahi kate hain; kripya "
                        "apna prashna thoda alag tareeke se poochein."
                    ),
                )
                return

            if not reading_text:
                await self._release_and_apologize(
                    req=req,
                    hold_id=hold_id,
                    apology=(
                        "Kshama karein, abhi reading taiyaar karne mein technical "
                        "samasya aa gayi hai. Aapke koi credits nahi kate hain."
                    ),
                    alert_category="llm_reading_failed",
                    alert_message="LLM reading generation failed",
                )
                return

            # Step 5e: Generate SAAR for paid readings (non-fatal)
            saar_text: str | None = None
            if is_paid:
                saar_text = await self._generate_saar_non_fatal(
                    req=req,
                    reading_text=reading_text,
                )

            # Check heartbeat liveness & ceiling BEFORE delivery
            if time.monotonic() - started_mono >= hold_ceiling:
                abort_state["reason"] = abort_state["reason"] or "ceiling_exceeded"

            if abort_state["reason"] is not None:
                logger.warning(
                    "reading_aborted_hold_liveness",
                    trace_id=req.item.trace_id,
                    turn_id=req.item.turn_id,
                    user_id=req.user.user_id,
                    reason=abort_state["reason"],
                )
                if abort_state["reason"] != "hold_expired":
                    await self._settle_hold_with_outbox(
                        hold_id=hold_id,
                        action=OutboxAction.RELEASE,
                        idempotency_key=f"release:{req.item.turn_id}",
                        reason="caller_release",
                        trace_id=req.item.trace_id,
                        turn_id=req.item.turn_id,
                    )
                await self._reset_stage_after_abort(req.user.user_id)
                await self._send_text(
                    req.item,
                    idempotency_key=f"msg:{req.item.turn_id}:apology:a1",
                    text=(
                        "Kshama karein, reading taiyaar karne mein adhik samay "
                        "lag gaya. Aapke koi credits nahi kate hain; kripya dobara "
                        "koshish karein."
                    ),
                )
                return

            # Step 6: Re-read suppress_delivery from DB before sending (D-018)
            async with self._uow_factory() as uow:
                fresh_state = await uow.states.get(req.user.user_id)
                if fresh_state is not None and fresh_state.suppress_delivery:
                    logger.info(
                        "reading_delivery_suppressed",
                        trace_id=req.item.trace_id,
                        turn_id=req.item.turn_id,
                        user_id=req.user.user_id,
                        stage=fresh_state.stage.value,
                        status="suppressed",
                    )
                    return

            # Step 7: Delivery & commit/release gate
            await self._deliver_and_settle(
                req=req,
                hold_id=hold_id,
                chart=chart,
                reading_text=reading_text,
                saar_text=saar_text,
                max_part_chars=max_part_chars,
            )
        finally:
            heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat_task
            async with self._uow_factory() as uow:
                st = await uow.states.get_for_update(req.user.user_id)
                if st is not None and st.active_hold_id == hold_id:
                    st.active_hold_id = None
                    st.active_turn_is_paid = False
                    await uow.states.save(st)
                await uow.commit()

    async def _heartbeat_loop(
        self,
        *,
        hold_id: str,
        turn_id: str,
        trace_id: str,
        interval_sec: float,
        ceiling_sec: float,
        started_mono: float,
        abort_state: dict[str, str | None],
    ) -> None:
        assert self._orders_client is not None
        tick = max(0.01, interval_sec)
        while True:
            await asyncio.sleep(tick)
            if time.monotonic() - started_mono >= ceiling_sec:
                abort_state["reason"] = "ceiling_exceeded"
                return
            try:
                await self._orders_client.heartbeat_hold(
                    hold_id=hold_id,
                    trace_id=trace_id,
                    turn_id=turn_id,
                )
            except OrdersPermanentError:
                abort_state["reason"] = "hold_expired"
                return
            except OrdersTransientError:
                logger.warning(
                    "hold_heartbeat_transient_error",
                    trace_id=trace_id,
                    turn_id=turn_id,
                    hold_id=hold_id,
                )
                continue

            lease_until = self._clock() + timedelta(seconds=_TURN_LEASE_SECONDS)
            async with self._uow_factory() as uow:
                await uow.turn_queue.renew_lease(turn_id, locked_until=lease_until)
                await uow.commit()

    async def _fetch_or_recreate_chart(
        self,
        req: ReadingExecutionRequest,
    ) -> KundliResult | None:
        assert self._astrology_client is not None
        kundli_id = req.profile.kundli_id
        if kundli_id:
            try:
                return await self._astrology_client.get_chart(
                    kundli_id=kundli_id,
                    trace_id=req.item.trace_id,
                    turn_id=req.item.turn_id,
                )
            except AstrologyError as exc:
                if exc.http_status != 404:
                    return None

        # Silent re-create from saved profile birth details on 404 / missing kundli_id
        if (
            req.profile.birth_date is None
            or req.profile.birth_time is None
            or req.profile.latitude is None
            or req.profile.longitude is None
        ):
            return None
        try:
            recreated = await self._astrology_client.get_or_create_chart(
                birth_date=req.profile.birth_date.isoformat(),
                birth_time=req.profile.birth_time.strftime("%H:%M:%S"),
                time_accuracy=req.profile.time_accuracy,
                latitude=req.profile.latitude,
                longitude=req.profile.longitude,
                timezone=req.profile.timezone,
                trace_id=req.item.trace_id,
                turn_id=req.item.turn_id,
            )
        except AstrologyError:
            return None

        async with self._uow_factory() as uow:
            stored = await uow.profiles.get_by_id(req.profile.profile_id)
            if stored is not None:
                stored.kundli_id = recreated.kundli_id
                await uow.profiles.save(stored)
            await uow.commit()
        req.profile.kundli_id = recreated.kundli_id
        return recreated

    async def _generate_reading_with_retry(
        self,
        *,
        req: ReadingExecutionRequest,
        chart: KundliResult,
        transits_data: dict[str, Any] | None,
        scripture: ScriptureEnrichment | None,
        overrides: Any,
    ) -> tuple[str | None, bool]:
        assert self._llm_client is not None
        task_type = (
            "free_reading" if req.action_type == "initial_overview" else "paid_reading"
        )

        for attempt in range(2):
            history_msgs, summaries = await self._load_prompt_history(req.user.user_id)
            instructions, inputs = build_reading_prompt(
                action_type=req.action_type,
                question=req.question,
                topic=req.topic,
                language=req.user.language,
                chart_data=chart.raw_data,
                transits_data=transits_data,
                scripture=scripture,
                overrides=overrides,
                history_messages=history_msgs,
                summaries=summaries,
            )
            try:
                resp = await self._llm_client.generate(
                    task_type=task_type,
                    instructions=instructions,
                    inputs=inputs,
                    expected_output_format="plain_text",
                    trace_id=req.item.trace_id,
                    turn_id=req.item.turn_id,
                )
                return _extract_llm_text(resp), False
            except LlmError as exc:
                if exc.http_status == 422 and "Refused" in exc.domain_status:
                    return None, True
                if (
                    attempt == 0
                    and exc.http_status == 422
                    and "Limit Exceeded" in exc.domain_status
                ):
                    async with self._uow_factory() as uow:
                        await self._compaction_service.force_compact(
                            uow,
                            user_id=req.user.user_id,
                            trace_id=req.item.trace_id,
                            turn_id=req.item.turn_id,
                        )
                        await uow.commit()
                    continue
                return None, False
            except Exception:
                return None, False

        return None, False

    async def _generate_saar_non_fatal(
        self,
        *,
        req: ReadingExecutionRequest,
        reading_text: str,
    ) -> str | None:
        assert self._llm_client is not None
        instructions, inputs = build_saar_prompt(
            reading_text=reading_text,
            language=req.user.language,
        )
        try:
            resp = await self._llm_client.generate(
                task_type="paid_reading",
                instructions=instructions,
                inputs=inputs,
                expected_output_format="plain_text",
                trace_id=req.item.trace_id,
                turn_id=req.item.turn_id,
            )
            text = _extract_llm_text(resp)
            return text or None
        except Exception as exc:
            logger.warning(
                "saar_generation_failed_non_fatal",
                trace_id=req.item.trace_id,
                turn_id=req.item.turn_id,
                user_id=req.user.user_id,
                error_type=type(exc).__name__,
            )
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="warning",
                    category="saar_generation_failed",
                    message=f"SAAR generation failed (non-fatal): {type(exc).__name__}",
                    context={
                        "trace_id": req.item.trace_id,
                        "turn_id": req.item.turn_id,
                        "user_id": req.user.user_id,
                    },
                )
            )
            return None

    async def _deliver_and_settle(
        self,
        *,
        req: ReadingExecutionRequest,
        hold_id: str,
        chart: KundliResult,
        reading_text: str,
        saar_text: str | None,
        max_part_chars: int,
    ) -> None:
        turn_id = req.item.turn_id
        # Best-effort chart-first on initial_overview (D-023)
        if req.action_type == "initial_overview" and req.profile.chart_media_id:
            chart_res = await self._gateway_client.send_message(
                channel=req.item.channel,
                channel_user_id=req.item.channel_user_id,
                message_type="image",
                idempotency_key=f"msg:{turn_id}:chart:a1",
                media_id=req.profile.chart_media_id,
                caption="Yeh rahi aapki Janam Kundli.",
                turn_id=turn_id,
            )
            if chart_res.status != "Accepted":
                logger.warning(
                    "initial_overview_chart_send_failed",
                    trace_id=req.item.trace_id,
                    turn_id=turn_id,
                    user_id=req.user.user_id,
                    status=chart_res.status,
                )

        parts = split_reading_parts(reading_text, max_part_chars=max_part_chars)
        part1_res = await self._gateway_client.send_message(
            channel=req.item.channel,
            channel_user_id=req.item.channel_user_id,
            message_type="text",
            idempotency_key=f"msg:{turn_id}:p1:a1",
            text=parts[0],
            turn_id=turn_id,
        )

        if part1_res.status in ("Accepted", "Uncertain"):
            await self._settle_hold_with_outbox(
                hold_id=hold_id,
                action=OutboxAction.COMMIT,
                idempotency_key=f"commit:{turn_id}",
                reason=None,
                trace_id=req.item.trace_id,
                turn_id=turn_id,
            )
            if part1_res.status == "Uncertain":
                await self._alert_sink.emit(
                    AlertPayload(
                        service="conversation-brain",
                        severity="warning",
                        category="uncertain_delivery_committed",
                        message=(
                            "Part 1 delivery returned Uncertain; committed hold "
                            "optimistically without resending Part 1."
                        ),
                        context={
                            "trace_id": req.item.trace_id,
                            "turn_id": turn_id,
                            "user_id": req.user.user_id,
                            "hold_id": hold_id,
                        },
                    )
                )

            # Persist reading cache, chart context (resetting free_followups_used=0),
            # stage=POST_OVERVIEW, and outbound ChatMessage.
            now = self._clock()
            async with self._uow_factory() as uow:
                st = await uow.states.get_for_update(req.user.user_id)
                if st is not None:
                    if req.action_type == "initial_overview":
                        st.has_received_free_overview = True
                    st.stage = FlowStage.POST_OVERVIEW
                    st.probing_state_json = {}
                    st.last_reading_cache_json = build_last_reading_cache(
                        parts=parts,
                        saar=saar_text,
                    )
                    st.fetched_chart_context_json = build_fetched_chart_context(
                        kundli_id=chart.kundli_id,
                        topic=req.topic,
                        chart_data=chart.raw_data,
                        reading_summary=parts[0],
                    )
                    await uow.states.save(st)
                await uow.chat_messages.create(
                    ChatMessage(
                        id=generate_id("cmsg_"),
                        user_id=req.user.user_id,
                        turn_id=turn_id,
                        gateway_message_id=part1_res.message_id,
                        direction="outbound",
                        content_text=reading_text,
                        delivery_status=part1_res.status,
                        token_estimate=estimate_message_tokens(reading_text),
                        created_at=now,
                    )
                )
                await uow.commit()

            logger.info(
                "reading_delivered_and_committed",
                trace_id=req.item.trace_id,
                turn_id=turn_id,
                user_id=req.user.user_id,
                stage=FlowStage.POST_OVERVIEW.value,
                status=part1_res.status,
            )

            # Deliver Part 2..N with up to 2 retries then text fallback
            for idx, part_text in enumerate(parts[1:], start=2):
                await self._deliver_followup_part(
                    req=req,
                    part_label=f"p{idx}",
                    text=part_text,
                )
            if saar_text:
                await self._deliver_followup_part(
                    req=req,
                    part_label="saar",
                    text=saar_text,
                )
            return

        if part1_res.status == "Window Closed":
            # D-025: Do NOT insert into notified_released_holds; no apology.
            await self._settle_hold_with_outbox(
                hold_id=hold_id,
                action=OutboxAction.RELEASE,
                idempotency_key=f"release:{turn_id}",
                reason="caller_release",
                trace_id=req.item.trace_id,
                turn_id=turn_id,
            )
            await self._reset_stage_after_abort(req.user.user_id)
            return

        # Part 1 Failed: record notified_released_holds BEFORE release_hold (D-025)
        async with self._uow_factory() as uow:
            await uow.notified_released_holds.record(hold_id)
            await uow.commit()

        await self._settle_hold_with_outbox(
            hold_id=hold_id,
            action=OutboxAction.RELEASE,
            idempotency_key=f"release:{turn_id}",
            reason="caller_release",
            trace_id=req.item.trace_id,
            turn_id=turn_id,
        )
        await self._reset_stage_after_abort(req.user.user_id)
        await self._send_text(
            req.item,
            idempotency_key=f"msg:{turn_id}:apology:a1",
            text=(
                "Kshama karein, reading bhejne mein samasya aayi. "
                "Aapke koi credits nahi kate hain; kripya thodi der baad "
                "dobara koshish karein."
            ),
        )

    async def _deliver_followup_part(
        self,
        *,
        req: ReadingExecutionRequest,
        part_label: str,
        text: str,
    ) -> None:
        turn_id = req.item.turn_id
        preferred_type = "audio" if req.user.reply_mode == "voice" else "text"
        for attempt in (1, 2):
            res = await self._gateway_client.send_message(
                channel=req.item.channel,
                channel_user_id=req.item.channel_user_id,
                message_type=preferred_type,
                idempotency_key=f"msg:{turn_id}:{part_label}:a{attempt}",
                text=text,
                fallback_text=text,
                turn_id=turn_id,
            )
            if res.status in ("Accepted", "Uncertain"):
                return

        # Final text fallback after 2 failed attempts
        fallback_res = await self._gateway_client.send_message(
            channel=req.item.channel,
            channel_user_id=req.item.channel_user_id,
            message_type="text",
            idempotency_key=f"msg:{turn_id}:{part_label}:a3",
            text=text,
            turn_id=turn_id,
        )
        if fallback_res.status not in ("Accepted", "Uncertain"):
            await self._alert_sink.emit(
                AlertPayload(
                    service="conversation-brain",
                    severity="error",
                    category="reading_part_delivery_failed",
                    message=f"Reading {part_label} failed after retries and fallback",
                    context={
                        "trace_id": req.item.trace_id,
                        "turn_id": turn_id,
                        "user_id": req.user.user_id,
                        "part": part_label,
                    },
                )
            )

    async def _settle_hold_with_outbox(
        self,
        *,
        hold_id: str,
        action: OutboxAction,
        idempotency_key: str,
        reason: str | None,
        trace_id: str,
        turn_id: str,
    ) -> None:
        assert self._orders_client is not None
        last_err: str | None = None
        for _ in range(_IMMEDIATE_SETTLEMENT_ATTEMPTS):
            try:
                if action is OutboxAction.COMMIT:
                    await self._orders_client.commit_hold(
                        hold_id=hold_id,
                        idempotency_key=idempotency_key,
                        trace_id=trace_id,
                        turn_id=turn_id,
                    )
                else:
                    await self._orders_client.release_hold(
                        hold_id=hold_id,
                        idempotency_key=idempotency_key,
                        reason=reason,
                        trace_id=trace_id,
                        turn_id=turn_id,
                    )
                return
            except OrdersPermanentError as exc:
                logger.warning(
                    "hold_settlement_permanent_error",
                    trace_id=trace_id,
                    turn_id=turn_id,
                    hold_id=hold_id,
                    action=action.value,
                    http_status=exc.http_status,
                )
                await self._alert_sink.emit(
                    AlertPayload(
                        service="conversation-brain",
                        severity="critical",
                        category="hold_settlement_dead_letter",
                        message=(
                            f"Hold {action.value} permanently failed "
                            f"(HTTP {exc.http_status})"
                        ),
                        context={
                            "hold_id": hold_id,
                            "action": action.value,
                            "turn_id": turn_id,
                            "trace_id": trace_id,
                            "http_status": exc.http_status,
                        },
                    )
                )
                return
            except Exception as exc:
                last_err = str(exc)

        now = self._clock()
        async with self._uow_factory() as uow:
            await uow.hold_settlement_outbox.enqueue(
                HoldSettlementOutboxItem(
                    id=generate_id("obx_"),
                    hold_id=hold_id,
                    action=action,
                    idempotency_key=idempotency_key,
                    reason=reason,
                    status=OutboxStatus.PENDING,
                    attempts=0,
                    run_at=now,
                    last_error=last_err,
                    created_at=now,
                )
            )
            await uow.commit()

    async def _release_and_apologize(
        self,
        *,
        req: ReadingExecutionRequest,
        hold_id: str,
        apology: str,
        alert_category: str,
        alert_message: str,
    ) -> None:
        await self._settle_hold_with_outbox(
            hold_id=hold_id,
            action=OutboxAction.RELEASE,
            idempotency_key=f"release:{req.item.turn_id}",
            reason="caller_release",
            trace_id=req.item.trace_id,
            turn_id=req.item.turn_id,
        )
        await self._reset_stage_after_abort(req.user.user_id)
        await self._alert_sink.emit(
            AlertPayload(
                service="conversation-brain",
                severity="error",
                category=alert_category,
                message=alert_message,
                context={
                    "trace_id": req.item.trace_id,
                    "turn_id": req.item.turn_id,
                    "user_id": req.user.user_id,
                    "hold_id": hold_id,
                },
            )
        )
        await self._send_text(
            req.item,
            idempotency_key=f"msg:{req.item.turn_id}:apology:a1",
            text=apology,
        )

    async def _reset_stage_after_abort(self, user_id: str) -> None:
        async with self._uow_factory() as uow:
            st = await uow.states.get_for_update(user_id)
            if st is not None and st.stage == FlowStage.GENERATING_READING:
                st.stage = (
                    FlowStage.POST_OVERVIEW
                    if st.has_received_free_overview
                    else FlowStage.PROBING
                )
                await uow.states.save(st)
            await uow.commit()

    async def _send_text(
        self,
        item: TurnQueueItem,
        *,
        idempotency_key: str,
        text: str,
    ) -> None:
        await self._gateway_client.send_message(
            channel=item.channel,
            channel_user_id=item.channel_user_id,
            message_type="text",
            idempotency_key=idempotency_key,
            text=text,
            turn_id=item.turn_id,
        )

    async def _classify_followup(
        self,
        *,
        question: str,
        chart_context: dict[str, Any],
        trace_id: str,
        turn_id: str,
    ) -> bool:
        assert self._llm_client is not None
        instructions, inputs, schema = build_followup_classifier_prompt(
            question=question,
            chart_context=chart_context,
        )
        try:
            resp = await self._llm_client.generate(
                task_type="context_empathy",
                instructions=instructions,
                inputs=inputs,
                expected_output_format="structured_json",
                output_schema=schema,
                trace_id=trace_id,
                turn_id=turn_id,
            )
        except Exception:
            return False
        parsed = _extract_llm_json(resp)
        if not parsed:
            return False
        return bool(parsed.get("is_in_context_followup", False))

    async def _answer_followup(
        self,
        *,
        question: str,
        chart_context: dict[str, Any],
        language: str,
        trace_id: str,
        turn_id: str,
    ) -> str:
        assert self._llm_client is not None
        instructions, inputs = build_followup_chat_prompt(
            question=question,
            chart_context=chart_context,
            language=language,
        )
        try:
            resp = await self._llm_client.generate(
                task_type="chat",
                instructions=instructions,
                inputs=inputs,
                expected_output_format="plain_text",
                trace_id=trace_id,
                turn_id=turn_id,
            )
            return _extract_llm_text(resp) or "Ji, aapka prashna samajh aa gaya."
        except Exception:
            return (
                "Kshama karein, abhi uttar dene mein samasya aa rahi hai. "
                "Kripya thodi der baad dobara poochein."
            )

    async def _load_prompt_history(
        self,
        user_id: str,
    ) -> tuple[list[dict[str, str]], list[str]]:
        async with self._uow_factory() as uow:
            uncompacted = await uow.chat_messages.list_uncompacted_for_user(user_id)
            summaries = await uow.compacted_summaries.list_for_user(user_id)
        history = [
            {
                "role": "user" if m.direction == "inbound" else "assistant",
                "content": m.content_text,
            }
            for m in uncompacted[-10:]
        ]
        summary_texts = [s.summary_text for s in summaries[-3:]]
        return history, summary_texts
