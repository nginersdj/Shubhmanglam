"""ProcessTurnUseCase: claims next due turn per user with stale lease recovery."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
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
from conversation_brain.application.reading_orchestrator import (
    ReadingExecutionRequest,
    ReadingOrchestrator,
)
from conversation_brain.application.shadow_trial_runner import ShadowTrialRunner
from conversation_brain.domain.birth_rules import (
    BirthUncertaintyDefaults,
    detect_family_relationship,
    extract_birth_details,
    is_chart_request,
    is_post_confirm_edit_request,
)
from conversation_brain.domain.compaction_rules import estimate_message_tokens
from conversation_brain.domain.entities import (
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
    is_conv_v2_eligible,
    verify_extracted_fields,
)
from conversation_brain.domain.flows.legacy_flow import (
    apply_mind_pass_to_reply,
    evaluate_mind_pass,
    evaluate_side_talk,
)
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
from conversation_brain.domain.probing_rules import build_interactive_buttons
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
        astrology_client: AstrologyClient | None = None,
        orders_client: OrdersClient | None = None,
        media_client: MediaClient | None = None,
        scripture_port: ScriptureKnowledgePort | None = None,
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
        self._shadow_trial_runner = ShadowTrialRunner(llm_client=llm_client)
        self._clock = clock
        self._birth_service = BirthCollectionService(
            astrology_client=astrology_client,
            orders_client=orders_client,
            alert_sink=alert_sink,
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
            clock=clock,
        )

    @property
    def reading_orchestrator(self) -> ReadingOrchestrator:
        return self._reading_orchestrator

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

        downstream_reply: TurnReply | None = None
        reading_request: ReadingExecutionRequest | None = None
        pending_alerts: list[AlertPayload] = []
        stage_after: str = FlowStage.ONBOARDING.value
        flow_after: str = default_flow

        async with self._uow_factory() as uow:
            user = await uow.users.get_by_id(item.user_id)
            state = await uow.states.get_for_update(item.user_id)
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
                effective_text = decision.replay_text or text
                downstream_reply, reading_request = await self._continue_after_gates(
                    uow=uow,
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
                )

            stage_after = state.stage.value
            flow_after = state.active_flow
            await uow.users.save(user)
            await uow.states.save(state)
            await uow.commit()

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
            await self._gateway_client.send_message(
                channel=item.channel,
                channel_user_id=item.channel_user_id,
                message_type="text",
                idempotency_key=f"msg:{item.turn_id}:gate:a1",
                text=decision.reply_text,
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
        uow: BrainUnitOfWork,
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
    ) -> tuple[TurnReply | None, ReadingExecutionRequest | None]:
        """Downstream orchestration after priority gates and consent pass."""
        if (
            user.consent_status == ConsentStatus.ACCEPTED
            and state.stage == FlowStage.ONBOARDING
        ):
            state.stage = FlowStage.BIRTH_COLLECTION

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
        if state.pending_utr_claim and state.pending_payment_order_id:
            reply = await self._handle_utr_side_flow(
                user=user,
                state=state,
                text=text,
                item=item,
            )
        elif is_lang_switch_turn:
            reply = TurnReply(
                text=f"Got it! I will continue in {user.language.title()}."
            )
        else:
            reply, reading_req = await self._route_domain_turn(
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
            )

        if (
            reply is not None
            and reply.text
            and reading_req is None
            and agent_trial_mode in {"shadow", "live", "lead"}
        ):
            trial_res = await self._shadow_trial_runner.run(
                trial_mode=agent_trial_mode,
                user_id=user.user_id,
                turn_id=item.turn_id,
                user_text=text,
                live_reply_text=reply.text,
                trace_id=item.trace_id,
            )
            if trial_res.log_record is not None:
                await uow.shadow_trial_logs.create(
                    trial_res.log_record.to_entity(
                        log_id=generate_id("shd_"),
                        created_at=now,
                    )
                )
            if trial_res.final_reply_text != reply.text:
                reply = TurnReply(
                    text=trial_res.final_reply_text,
                    media_id=reply.media_id,
                    message_type=reply.message_type,
                    caption=reply.caption,
                    interactive=reply.interactive,
                )

        if (
            reply is not None
            and lang_decision.interactive_buttons
            and reply.interactive is None
        ):
            body_text = reply.text or "Please choose an option:"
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
            await uow.chat_messages.create(
                ChatMessage(
                    id=generate_id("cmsg_"),
                    user_id=user.user_id,
                    turn_id=item.turn_id,
                    direction="outbound",
                    content_text=content_text,
                    chart_media_id=reply.media_id,
                    token_estimate=estimate_message_tokens(content_text),
                    created_at=now,
                )
            )

        return reply, reading_req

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
            return TurnReply(
                text=(
                    "Theek hai, payment verification cancel kar diya gaya hai. "
                    "Aap jab chahein dobara pooch sakte hain."
                )
            )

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
                text=(
                    "Kripya apna sahi 12-22 character ka UTR / reference number "
                    "bhejein, ya baahar nikalne ke liye 'cancel' likhein."
                )
            )

        if self._orders_client is None or state.pending_payment_order_id is None:
            return TurnReply(
                text=(
                    "Kshama karein, abhi payment verification uplabdh nahi hai. "
                    "Kripya thodi der baad koshish karein."
                )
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
                    text=(
                        "Yeh UTR pehle se submit ho chuka hai. Kripya sahi UTR "
                        "dobara bhejein ya 'cancel' likhein."
                    )
                )
            return TurnReply(
                text=(
                    "Yeh UTR valid nahi lag raha hai. Kripya sahi 12-22 character "
                    "ka UTR dobara bhejein ya 'cancel' likhein."
                )
            )
        except OrdersConflictError as exc:
            logger.info(
                "utr_side_flow_duplicate_conflict",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status=exc.domain_status,
            )
            return TurnReply(
                text=(
                    "Yeh UTR pehle se submit ho chuka hai. Kripya sahi UTR "
                    "dobara bhejein ya 'cancel' likhein."
                )
            )
        except OrdersTransientError:
            logger.warning(
                "utr_side_flow_transient_error",
                trace_id=item.trace_id,
                turn_id=item.turn_id,
                user_id=user.user_id,
                status="transient_error",
            )
            return TurnReply(
                text=(
                    "Kshama karein, abhi UTR check karne mein samasya aa rahi "
                    "hai. Kripya thodi der baad dobara bhejein."
                )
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
        return TurnReply(
            text=(
                "Dhanyawad! Aapka payment reference (UTR) mil gaya hai. Hamari "
                "team jaldi verify karke aapke wallet mein credits jod degi."
            )
        )

    async def _route_domain_turn(
        self,
        *,
        uow: BrainUnitOfWork,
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
    ) -> tuple[TurnReply | None, ReadingExecutionRequest | None]:
        # Conversational v2 path (strictly post-consent, pre-overview)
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
            )
            if conv_reply is not None:
                return conv_reply, None
            # Automatic fallback to Legacy for this turn, preserving profile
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

        # Legacy side-talk & Mind Pass when user is on legacy flow
        legacy_side_reply = await self._maybe_handle_legacy_side_talk_and_mind_pass(
            uow=uow,
            user=user,
            state=state,
            text=text,
            item=item,
            now=now,
            profile_is_confirmed=profile_is_confirmed,
            pending_alerts=pending_alerts,
        )
        if legacy_side_reply is not None:
            return legacy_side_reply, None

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
                return (
                    TurnReply(
                        message_type="image",
                        media_id=outcome.media_id,
                        caption="Yeh rahi aapki Janam Kundli.",
                    ),
                    None,
                )
            return TurnReply(text=outcome.apology_text), None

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
                return (
                    await self._birth_service.handle_precautionary_reply(
                        uow,
                        user=user,
                        state=state,
                        item=item,
                        text=text,
                        interactive_reply=interactive_reply,
                    ),
                    None,
                )
            return await self._reading_orchestrator.handle_precautionary_reply(
                uow,
                user=user,
                state=state,
                item=item,
                text=text,
                interactive_reply=interactive_reply,
            )

        if state.stage == FlowStage.CITY_DISAMBIGUATION:
            return (
                await self._birth_service.handle_city_disambiguation(
                    uow,
                    user=user,
                    state=state,
                    item=item,
                    text=text,
                    interactive_reply=interactive_reply,
                    max_attempts=max_city_attempts,
                ),
                None,
            )

        if state.stage == FlowStage.BIRTH_COLLECTION and not profile_is_confirmed:
            if (
                self._astrology_client is None
                and self._orders_client is None
                and self._media_client is None
            ):
                return None, None
            return (
                await self._birth_service.handle_birth_collection(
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
                ),
                None,
            )

        if (
            active_profile is not None
            and profile_is_confirmed
            and is_post_confirm_edit_request(text)
        ):
            return (
                await self._birth_service.handle_post_confirm_edit(
                    uow,
                    user=user,
                    state=state,
                    profile=active_profile,
                    item=item,
                    text=text,
                    interactive_reply=interactive_reply,
                    reference_date=reference_date,
                    defaults=uncertainty_defaults,
                ),
                None,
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
                return (
                    await self._birth_service.handle_new_family_profile(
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
                    ),
                    None,
                )

        if active_profile is not None and profile_is_confirmed:
            if state.stage == FlowStage.PROBING:
                return await self._reading_orchestrator.handle_probing_turn(
                    user=user,
                    state=state,
                    profile=active_profile,
                    item=item,
                    text=text,
                    max_free_probes=max_free_probes,
                )
            if state.stage == FlowStage.POST_OVERVIEW:
                return await self._reading_orchestrator.handle_post_overview_turn(
                    user=user,
                    state=state,
                    profile=active_profile,
                    item=item,
                    text=text,
                    max_free_followups=max_free_followups,
                )

        return TurnReply(text="Namaste! Aap apna sawaal pooch sakte hain."), None

    async def _try_conv_v2_turn(
        self,
        *,
        uow: BrainUnitOfWork,
        user: UserAccount,
        state: ConversationState,
        text: str,
        item: TurnQueueItem,
    ) -> TurnReply | None:
        """Attempt one Conversational v2 turn; return None to fall back to Legacy."""
        if self._llm_client is None:
            return None
        try:
            resp = await self._llm_client.generate(
                task_type="live_agent",
                instructions=(
                    "Conversational v2 Pandit ji flow. Return structured JSON with "
                    "reply_text, extracted, and live_sheet."
                ),
                inputs=[{"role": "user", "content": text}],
                expected_output_format="structured_json",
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

            extracted = result_json.get("extracted")
            if isinstance(extracted, dict):
                verified = verify_extracted_fields(
                    user_text=text,
                    extracted=extracted,
                )
                profile = (
                    await uow.profiles.get_by_id(user.active_profile_id)
                    if user.active_profile_id
                    else None
                )
                if profile is not None and verified.verified_fields:
                    name_val = verified.verified_fields.get("display_name")
                    if isinstance(name_val, str) and name_val.strip():
                        profile.display_name = name_val.strip()
                    await uow.profiles.save(profile)

            live_sheet = result_json.get("live_sheet")
            if isinstance(live_sheet, dict):
                merged_sheet = dict(state.live_sheet_json or {})
                merged_sheet.update(live_sheet)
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
            return None

    async def _maybe_handle_legacy_side_talk_and_mind_pass(
        self,
        *,
        uow: BrainUnitOfWork,
        user: UserAccount,
        state: ConversationState,
        text: str,
        item: TurnQueueItem,
        now: datetime,
        profile_is_confirmed: bool,
        pending_alerts: list[AlertPayload] | None,
    ) -> TurnReply | None:
        """Handle Legacy static side-talk, small-talk LLM chat, and Mind Pass."""
        if not text.strip() or state.active_flow != "legacy":
            return None

        memory = await uow.memories.get(user.user_id)
        existing_facts = tuple(memory.facts_json) if memory is not None else ()
        mind_decision = evaluate_mind_pass(
            text=text,
            turn_kind="normal",
            now=now,
            last_angry_alert_at=state.last_angry_alert_at,
            existing_facts=existing_facts,
        )

        # Persist anger alert cooldown & queue ops alert when triggered
        if mind_decision.emit_angry_alert:
            state.last_angry_alert_at = mind_decision.new_last_angry_alert_at
            if pending_alerts is not None:
                pending_alerts.append(
                    AlertPayload(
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
                )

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
            return TurnReply(text=final_text)

        # If user is angry and needs human help during birth collection,
        # acknowledge warmly
        if mind_decision.emit_angry_alert and not profile_is_confirmed:
            base = (
                "Maine aapka sandesh hamari team ko bhej diya hai ji, "
                "hum jald hi aapki madad karenge."
            )
            return TurnReply(text=apply_mind_pass_to_reply(base, mind_decision))

        # Unmatched small talk in probing stage without a confirmed profile -> LLM chat
        if (
            not profile_is_confirmed
            and state.stage == FlowStage.PROBING
            and side.needs_llm_companion
            and self._llm_client is not None
        ):
            try:
                resp = await self._llm_client.generate(
                    task_type="chat",
                    instructions=(
                        "Reply warmly as Pandit ji to brief small talk while keeping "
                        "the conversation gentle and respectful."
                    ),
                    inputs=[{"role": "user", "content": text}],
                    expected_output_format="plain_text",
                    trace_id=item.trace_id,
                    turn_id=item.turn_id,
                )
                chat_text = resp.get("text") if isinstance(resp, dict) else None
                if isinstance(chat_text, str) and chat_text.strip():
                    return TurnReply(
                        text=apply_mind_pass_to_reply(chat_text.strip(), mind_decision)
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

        return None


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
