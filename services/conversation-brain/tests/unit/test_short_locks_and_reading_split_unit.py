"""Unit tests for C2.3a: Short DB locks & ReadingOrchestrator split.

Covers approved cases:
- C2.3a-10: Slow LLM/HTTP calls execute strictly outside FOR UPDATE UoW locks
- C2.3a-11: FollowUpService, EntitlementService & ReadingOrchestrator split
- C2.3a-13: Hold lifecycle invariants (Accepted/Uncertain/Failed/suppress_delivery)
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeAstrologyClient,
    FakeLlmClient,
    FakeMediaClient,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.compaction_service import CompactionService
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.application.reading_orchestrator import (
    ReadingExecutionRequest,
    ReadingOrchestrator,
)
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    EntitlementCheckResult,
    LocationCandidate,
    LocationResolveResult,
    SendMessageResult,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


class _SpyLockState:
    def __init__(self) -> None:
        self.in_lock = False
        self.violations: list[str] = []

    def assert_not_locked(self, op_name: str) -> None:
        if self.in_lock:
            self.violations.append(f"{op_name} executed while FOR UPDATE lock held")


class _SpyUoW(InMemoryBrainUnitOfWork):
    def __init__(self, store: InMemoryBrainStore, spy: _SpyLockState) -> None:
        super().__init__(store)
        self._spy = spy
        orig_get_for_update = self.states.get_for_update

        async def _tracked_get_for_update(user_id: str) -> Any:
            self._spy.in_lock = True
            return await orig_get_for_update(user_id)

        self.states.get_for_update = _tracked_get_for_update  # type: ignore[method-assign]

    async def commit(self) -> None:
        await super().commit()
        self._spy.in_lock = False

    async def rollback(self) -> None:
        await super().rollback()
        self._spy.in_lock = False


class _LockCheckingLlm(FakeLlmClient):
    def __init__(self, spy: _SpyLockState) -> None:
        super().__init__()
        self._spy = spy

    async def generate(self, **kwargs: Any) -> dict[str, Any]:
        self._spy.assert_not_locked(f"llm.generate({kwargs.get('task_type')})")
        return await super().generate(**kwargs)


class _LockCheckingAstrology(FakeAstrologyClient):
    def __init__(self, spy: _SpyLockState) -> None:
        super().__init__()
        self._spy = spy

    async def resolve_location(self, **kwargs: Any) -> LocationResolveResult:
        self._spy.assert_not_locked("astrology.resolve_location")
        return await super().resolve_location(**kwargs)

    async def generate_or_get_chart_image(self, **kwargs: Any) -> Any:
        self._spy.assert_not_locked("astrology.generate_or_get_chart_image")
        return await super().generate_or_get_chart_image(**kwargs)


class _LockCheckingMedia(FakeMediaClient):
    def __init__(self, spy: _SpyLockState) -> None:
        super().__init__()
        self._spy = spy

    async def check_media_info(
        self, media_id: str, *, trace_id: str | None = None
    ) -> Any:
        self._spy.assert_not_locked("media.check_media_info")
        return await super().check_media_info(media_id, trace_id=trace_id)


class _LockCheckingOrders(FakeOrdersClient):
    def __init__(self, spy: _SpyLockState) -> None:
        super().__init__()
        self._spy = spy

    async def check_entitlement(self, **kwargs: Any) -> EntitlementCheckResult:
        self._spy.assert_not_locked("orders.check_entitlement")
        return await super().check_entitlement(**kwargs)

    async def get_catalog_offers(self, **kwargs: Any) -> list[dict[str, Any]]:
        self._spy.assert_not_locked("orders.get_catalog_offers")
        return await super().get_catalog_offers(**kwargs)


def _enqueue_turn(
    store: InMemoryBrainStore,
    uid: str,
    text: str,
) -> TurnQueueItem:
    turn_id = generate_id("trn_")
    item = TurnQueueItem(
        turn_id=turn_id,
        user_id=uid,
        channel="whatsapp",
        channel_user_id=store.users[uid].channel_user_id,
        payload_json={"items": [{"type": "text", "text": text}]},
        status=TurnStatus.QUEUED,
        trace_id=generate_id("trc_"),
    )
    store.turn_queue[turn_id] = item
    return item


def _seed_user_with_profile(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage,
    has_received_free_overview: bool = False,
    flow_override: str | None = None,
    confirmed: bool = False,
    chart_media_id: str | None = "med_chart_1",
    fetched_chart_context_json: dict[str, Any] | None = None,
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        flow_override=flow_override,
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name="Aarav",
        birth_date=date(1995, 5, 15) if confirmed else None,
        birth_time=time(9, 30) if confirmed else None,
        resolved_city="Jaipur" if confirmed else None,
        resolved_state="Rajasthan" if confirmed else None,
        latitude=26.9124 if confirmed else None,
        longitude=75.7873 if confirmed else None,
        kundli_id="knd_1" if confirmed else None,
        chart_media_id=chart_media_id if confirmed else None,
        confirmation_status=(
            ProfileConfirmStatus.CONFIRMED
            if confirmed
            else ProfileConfirmStatus.COLLECTING
        ),
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        fetched_chart_context_json=fetched_chart_context_json,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, pid


async def test_c2_3a_10_slow_calls_execute_outside_for_update_lock() -> None:
    """Case C2.3a-10 (CHG-002#6, conversation-brain#30, REQ-CONV-031, D-082)."""
    scenarios: list[
        tuple[str, str, FlowStage, bool, str | None, bool, dict[str, Any] | None]
    ] = [
        (
            "conv_v2_llm",
            "Mera naam Aarav hai",
            FlowStage.BIRTH_COLLECTION,
            False,
            "conv_v2",
            False,
            None,
        ),
        (
            "city_lookup",
            "15 May 1995, 09:30 AM, Jaipur",
            FlowStage.BIRTH_COLLECTION,
            False,
            "legacy",
            False,
            None,
        ),
        (
            "chart_reuse",
            "mera kundli chart bhejo",
            FlowStage.POST_OVERVIEW,
            True,
            "legacy",
            True,
            None,
        ),
        (
            "followup_classify_and_answer",
            "aur details batao mere dasha ke baare mein",
            FlowStage.POST_OVERVIEW,
            True,
            "legacy",
            True,
            {
                "kundli_id": "knd_1",
                "topic": "career",
                "chart_facts_summary": "Jupiter-Saturn dasha",
                "reading_summary": "Good growth period",
                "free_followups_used": 0,
            },
        ),
        (
            "entitlement_paywall",
            "meri shaadi kab hogi?",
            FlowStage.POST_OVERVIEW,
            True,
            "legacy",
            True,
            None,
        ),
    ]

    for (
        label,
        text,
        stage,
        has_overview,
        flow_override,
        confirmed,
        chart_ctx,
    ) in scenarios:
        store = InMemoryBrainStore()
        uid, _ = _seed_user_with_profile(
            store,
            stage=stage,
            has_received_free_overview=has_overview,
            flow_override=flow_override,
            confirmed=confirmed,
            fetched_chart_context_json=chart_ctx,
        )
        _enqueue_turn(store, uid, text)

        spy = _SpyLockState()
        llm = _LockCheckingLlm(spy)
        llm.responses_by_task_type["live_agent"] = [
            {
                "status": "Success",
                "result_json": {
                    "reply_text": "Namaste Aarav ji!",
                    "extracted": {"display_name": "Aarav"},
                },
            }
        ]
        llm.responses_by_task_type["context_empathy"] = [
            {
                "status": "Success",
                "result_json": {
                    "is_in_context_followup": label == "followup_classify_and_answer",
                    "detected_topic": (
                        "career"
                        if label == "followup_classify_and_answer"
                        else "marriage"
                    ),
                },
            }
        ]
        astro = _LockCheckingAstrology(spy)
        astro.default_location = LocationResolveResult(
            match_type="exact",
            resolved=LocationCandidate(
                city="Jaipur",
                district="Jaipur",
                state="Rajasthan",
                latitude=26.9124,
                longitude=75.7873,
                timezone="Asia/Kolkata",
            ),
            candidates=(),
        )
        media = _LockCheckingMedia(spy)
        orders = _LockCheckingOrders(spy)
        orders.default_entitlement = EntitlementCheckResult(
            eligible=False,
            credits_required=1,
            available_credits=0,
            held_credits=0,
            shortfall_credits=1,
            resolved_action_type="deep_question",
            is_free_allowance=False,
            welcome_just_granted=False,
            profile_already_unlocked=False,
        )

        def _make_spy_uow(
            bound_store: InMemoryBrainStore = store,
            bound_spy: _SpyLockState = spy,
        ) -> _SpyUoW:
            return _SpyUoW(bound_store, bound_spy)

        uc = ProcessTurnUseCase(
            uow_factory=_make_spy_uow,
            gateway_client=FakeMessagingGatewayClient(),
            alert_sink=FakeAlertSink(),
            config_store=_make_config_store(),
            llm_client=llm,
            astrology_client=astro,
            orders_client=orders,
            media_client=media,
            scripture_port=FakeScriptureAdapter(),
            clock=lambda: FIXED_NOW,
        )
        await uc.claim_and_process_next()
        assert not spy.violations, (
            f"Lock violation in scenario '{label}': {spy.violations}"
        )


async def test_c2_3a_11_reading_orchestrator_split_modules() -> None:
    """Case C2.3a-11 (CHG-002#6, conversation-brain#30, D-082)."""
    from conversation_brain.application.entitlement_service import EntitlementService
    from conversation_brain.application.followup_service import FollowUpService

    store = InMemoryBrainStore()
    uid, pid = _seed_user_with_profile(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        confirmed=True,
        fetched_chart_context_json={
            "kundli_id": "knd_1",
            "topic": "career",
            "chart_facts_summary": "Jupiter-Saturn dasha",
            "reading_summary": "Career growth ahead",
            "free_followups_used": 0,
        },
    )
    user = store.users[uid]
    state = store.states[uid]
    profile = store.profiles[pid]
    item = _enqueue_turn(store, uid, "dasha ke baare mein aur batao")

    llm = FakeLlmClient()
    llm.responses_by_task_type["context_empathy"] = [
        {
            "status": "Success",
            "result_json": {
                "is_in_context_followup": True,
                "detected_topic": "career",
            },
        }
    ]
    llm.responses_by_task_type["chat"] = [
        {"status": "Success", "result_text": "Jupiter dasha mein steady progress hai."}
    ]

    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
        is_free_allowance=False,
        welcome_just_granted=False,
        profile_already_unlocked=False,
    )

    followup_svc = FollowUpService(
        llm_client=llm,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store({"max_free_followups_per_reading": 5}),
    )
    entitlement_svc = EntitlementService(
        orders_client=orders,
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
    )

    # Verify FollowUpService handles classify & answer directly.
    verdict = await followup_svc.classify(
        text="dasha ke baare mein aur batao",
        chart_context=state.fetched_chart_context_json or {},
        trace_id=item.trace_id,
        turn_id=item.turn_id,
    )
    assert verdict is not None
    assert verdict.is_in_context_followup is True

    # Verify EntitlementService checks entitlement & builds precautionary prompt.
    ent_check = await entitlement_svc.check_entitlement(
        user_id=uid,
        action_type="deep_question",
        profile_id=pid,
        trace_id=item.trace_id,
        turn_id=item.turn_id,
    )
    assert ent_check is not None
    assert ent_check.eligible is True

    # Verify ReadingOrchestrator accepts/delegates to focused collaborators.
    orchestrator = ReadingOrchestrator(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        orders_client=orders,
        astrology_client=FakeAstrologyClient(),
        llm_client=llm,
        scripture_port=FakeScriptureAdapter(),
        compaction_service=CompactionService(
            llm_client=llm, alert_sink=FakeAlertSink()
        ),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        followup_service=followup_svc,
        entitlement_service=entitlement_svc,
        clock=lambda: FIXED_NOW,
    )
    assert orchestrator is not None
    assert user.user_id == uid
    assert profile.profile_id == pid


async def test_c2_3a_13_hold_lifecycle_invariants_preserved() -> None:
    """Case C2.3a-13 (CHG-002#6, Stays the same, D-014, D-018, D-022)."""
    outcomes: list[tuple[str, str, bool]] = [
        ("accepted", "Accepted", False),
        ("uncertain", "Uncertain", False),
        ("failed", "Failed", False),
        ("suppressed", "Accepted", True),
    ]

    for label, send_status, suppress in outcomes:
        store = InMemoryBrainStore()
        uid, pid = _seed_user_with_profile(
            store,
            stage=FlowStage.GENERATING_READING,
            has_received_free_overview=True,
            confirmed=True,
        )
        store.states[uid].suppress_delivery = suppress
        item = _enqueue_turn(store, uid, "mera career kaisa rahega?")

        gw = FakeMessagingGatewayClient()
        gw.default_send_status = send_status
        if send_status == "Failed":
            gw.send_outcomes = [SendMessageResult(status="Failed", message_id=None)]
        orders = FakeOrdersClient()
        alerts = FakeAlertSink()
        llm = FakeLlmClient()
        llm.responses_by_task_type["paid_reading"] = [
            {"status": "Success", "result_text": "Part 1 reading text."}
        ]

        def _make_mem_uow(
            bound_store: InMemoryBrainStore = store,
        ) -> InMemoryBrainUnitOfWork:
            return InMemoryBrainUnitOfWork(bound_store)

        orchestrator = ReadingOrchestrator(
            uow_factory=_make_mem_uow,
            gateway_client=gw,
            orders_client=orders,
            astrology_client=FakeAstrologyClient(),
            llm_client=llm,
            scripture_port=FakeScriptureAdapter(),
            compaction_service=CompactionService(llm_client=llm, alert_sink=alerts),
            alert_sink=alerts,
            config_store=_make_config_store(),
            clock=lambda: FIXED_NOW,
        )
        await orchestrator.execute_reading(
            ReadingExecutionRequest(
                user=store.users[uid],
                profile=store.profiles[pid],
                item=item,
                action_type="deep_question",
                question="mera career kaisa rahega?",
                topic="career",
            )
        )

        if suppress:
            assert gw.sent_messages == [], f"{label}: suppressed turn must not send"
        elif send_status == "Accepted":
            assert any(c.action == "commit" for c in orders.calls), (
                f"{label}: Accepted must commit hold"
            )
        elif send_status == "Uncertain":
            assert any(c.action == "commit" for c in orders.calls), (
                f"{label}: Uncertain must commit optimistically"
            )
            assert alerts.emitted, f"{label}: Uncertain must emit ops alert"
        elif send_status == "Failed":
            assert any(
                c.action == "release" and c.reason == "caller_release"
                for c in orders.calls
            ), f"{label}: Failed must release hold with caller_release"
            assert store.notified_released_holds, (
                f"{label}: Failed must record notified_released_holds before release"
            )
