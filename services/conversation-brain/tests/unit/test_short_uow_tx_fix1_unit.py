"""Unit tests for C2.3a-fix1: Close read UoW before slow LLM/HTTP calls.

Covers approved cases from docs/build/phases/C2/C2.3a-fix1/cases.md:
- C2.3a-fix1-01: conv_v2 live_agent llm.generate runs outside active UoW & lock
- C2.3a-fix1-02: goal_guided live_agent llm.generate runs outside active UoW & lock
- C2.3a-fix1-03: legacy astrology.resolve_location runs outside active UoW & lock
- C2.3a-fix1-04: chart reuse media.check_media_info & image gen run outside UoW & lock
- C2.3a-fix1-05: follow-up context_empathy & chat llm.generate run outside UoW & lock
- C2.3a-fix1-06: entitlement check & catalog offers run outside active UoW & lock
- C2.3a-fix1-07: compaction llm.generate runs outside active UoW & lock
- C2.3a-fix1-09: Phase A closes read UoW and Phase A2 commits via get_for_update

Case C2.3a-fix1-08 is covered directly by the existing locked tests in
test_short_locks_and_reading_split_unit.py (unchanged).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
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
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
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


class _SpyTxState:
    """Tracks both active UoW depth (__aenter__..__aexit__) and FOR UPDATE lock."""

    def __init__(self) -> None:
        self.active_uow_depth = 0
        self.in_for_update_lock = False
        self.get_for_update_calls = 0
        self.observed_calls: list[tuple[str, int, bool]] = []
        self.violations: list[str] = []

    def record_slow_call(self, op_name: str) -> None:
        self.observed_calls.append(
            (op_name, self.active_uow_depth, self.in_for_update_lock)
        )
        if self.active_uow_depth != 0 or self.in_for_update_lock:
            self.violations.append(
                f"{op_name} executed with active_uow_depth={self.active_uow_depth}, "
                f"in_for_update_lock={self.in_for_update_lock}"
            )


class _SpyTxUoW(InMemoryBrainUnitOfWork):
    def __init__(self, store: InMemoryBrainStore, spy: _SpyTxState) -> None:
        super().__init__(store)
        self._spy = spy
        self._holds_lock = False
        orig_get_for_update = self.states.get_for_update

        async def _tracked_get_for_update(user_id: str) -> Any:
            self._spy.get_for_update_calls += 1
            self._spy.in_for_update_lock = True
            self._holds_lock = True
            return await orig_get_for_update(user_id)

        self.states.get_for_update = _tracked_get_for_update  # type: ignore[method-assign]

    async def __aenter__(self) -> _SpyTxUoW:
        self._spy.active_uow_depth += 1
        await super().__aenter__()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            await super().__aexit__(exc_type, exc, tb)
        finally:
            if self._holds_lock:
                self._spy.in_for_update_lock = False
                self._holds_lock = False
            self._spy.active_uow_depth = max(0, self._spy.active_uow_depth - 1)

    async def commit(self) -> None:
        await super().commit()
        if self._holds_lock:
            self._spy.in_for_update_lock = False
            self._holds_lock = False

    async def rollback(self) -> None:
        await super().rollback()
        if self._holds_lock:
            self._spy.in_for_update_lock = False
            self._holds_lock = False


class _TxCheckingLlm(FakeLlmClient):
    def __init__(self, spy: _SpyTxState) -> None:
        super().__init__()
        self._spy = spy

    async def generate(self, **kwargs: Any) -> dict[str, Any]:
        self._spy.record_slow_call(f"llm.generate({kwargs.get('task_type')})")
        return await super().generate(**kwargs)


class _TxCheckingAstrology(FakeAstrologyClient):
    def __init__(self, spy: _SpyTxState) -> None:
        super().__init__()
        self._spy = spy

    async def resolve_location(self, **kwargs: Any) -> LocationResolveResult:
        self._spy.record_slow_call("astrology.resolve_location")
        return await super().resolve_location(**kwargs)

    async def generate_or_get_chart_image(self, **kwargs: Any) -> Any:
        self._spy.record_slow_call("astrology.generate_or_get_chart_image")
        return await super().generate_or_get_chart_image(**kwargs)


class _TxCheckingMedia(FakeMediaClient):
    def __init__(self, spy: _SpyTxState) -> None:
        super().__init__()
        self._spy = spy

    async def check_media_info(
        self, media_id: str, *, trace_id: str | None = None
    ) -> Any:
        self._spy.record_slow_call("media.check_media_info")
        return await super().check_media_info(media_id, trace_id=trace_id)


class _TxCheckingOrders(FakeOrdersClient):
    def __init__(self, spy: _SpyTxState) -> None:
        super().__init__()
        self._spy = spy

    async def check_entitlement(self, **kwargs: Any) -> EntitlementCheckResult:
        self._spy.record_slow_call("orders.check_entitlement")
        return await super().check_entitlement(**kwargs)

    async def get_catalog_offers(self, **kwargs: Any) -> list[dict[str, Any]]:
        self._spy.record_slow_call("orders.get_catalog_offers")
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
        display_name="Aarav" if confirmed else None,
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


def _build_use_case(
    store: InMemoryBrainStore,
    spy: _SpyTxState,
    *,
    llm: _TxCheckingLlm | None = None,
    astro: _TxCheckingAstrology | None = None,
    media: _TxCheckingMedia | None = None,
    orders: _TxCheckingOrders | None = None,
    gw: FakeMessagingGatewayClient | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> tuple[
    ProcessTurnUseCase,
    FakeMessagingGatewayClient,
    _TxCheckingLlm,
    _TxCheckingAstrology,
    _TxCheckingMedia,
    _TxCheckingOrders,
]:
    use_llm = llm or _TxCheckingLlm(spy)
    use_astro = astro or _TxCheckingAstrology(spy)
    use_media = media or _TxCheckingMedia(spy)
    use_orders = orders or _TxCheckingOrders(spy)
    use_gw = gw or FakeMessagingGatewayClient()
    alerts = FakeAlertSink()

    def _uow_factory() -> _SpyTxUoW:
        return _SpyTxUoW(store, spy)

    uc = ProcessTurnUseCase(
        uow_factory=_uow_factory,
        gateway_client=use_gw,
        alert_sink=alerts,
        config_store=_make_config_store(config_overrides),
        llm_client=use_llm,
        astrology_client=use_astro,
        orders_client=use_orders,
        media_client=use_media,
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )
    return uc, use_gw, use_llm, use_astro, use_media, use_orders


async def test_c2_3a_fix1_01_conv_v2_llm_runs_outside_active_uow() -> None:
    """Case C2.3a-fix1-01 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user_with_profile(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        flow_override="conv_v2",
    )
    item = _enqueue_turn(store, uid, "Mera naam Aarav hai")

    spy = _SpyTxState()
    llm = _TxCheckingLlm(spy)
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Namaste Aarav ji! Apni janm tithi batayein.",
                "extracted": {"display_name": "Aarav"},
            },
        }
    ]
    uc, gw, *_ = _build_use_case(store, spy, llm=llm)

    await uc.claim_and_process_next()

    assert any(op == "llm.generate(live_agent)" for op, _, _ in spy.observed_calls)
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert store.profiles[pid].display_name == "Aarav"
    assert gw.sent_messages


async def test_c2_3a_fix1_02_goal_guided_llm_runs_outside_active_uow() -> None:
    """Case C2.3a-fix1-02 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user_with_profile(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        flow_override="goal_guided",
    )
    item = _enqueue_turn(store, uid, "Mera naam Aarav hai, Jaipur se hoon")

    spy = _SpyTxState()
    llm = _TxCheckingLlm(spy)
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": (
                    "Namaste Aarav ji! Jaipur bahut sundar shehar hai. "
                    "Janm tithi batayein."
                ),
                "extracted_slots": {
                    "display_name": "Aarav",
                    "birthplace": "Jaipur",
                },
                "detour_handled": False,
                "selected_buttons": [],
                "goal_signal": "continue",
            },
        }
    ]
    astro = _TxCheckingAstrology(spy)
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
    uc, gw, *_ = _build_use_case(store, spy, llm=llm, astro=astro)

    await uc.claim_and_process_next()

    assert any(op == "llm.generate(live_agent)" for op, _, _ in spy.observed_calls)
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert store.profiles[pid].display_name == "Aarav"
    assert gw.sent_messages


async def test_c2_3a_fix1_03_legacy_city_resolve_runs_outside_active_uow() -> None:
    """Case C2.3a-fix1-03 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user_with_profile(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        flow_override="legacy",
    )
    item = _enqueue_turn(store, uid, "15 May 1995, 09:30 AM, Jaipur")

    spy = _SpyTxState()
    astro = _TxCheckingAstrology(spy)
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
    uc, gw, *_ = _build_use_case(store, spy, astro=astro)

    await uc.claim_and_process_next()

    assert any(op == "astrology.resolve_location" for op, _, _ in spy.observed_calls)
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert store.profiles[pid].resolved_city == "Jaipur"
    assert gw.sent_messages


async def test_c2_3a_fix1_04_chart_reuse_media_and_image_run_outside_active_uow() -> (
    None
):
    """Case C2.3a-fix1-04 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user_with_profile(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        flow_override="legacy",
        confirmed=True,
        chart_media_id="med_chart_1",
    )
    item = _enqueue_turn(store, uid, "mera kundli chart bhejo")

    spy = _SpyTxState()
    media = _TxCheckingMedia(spy)
    media.media_status_by_id["med_chart_1"] = "expired"
    astro = _TxCheckingAstrology(spy)
    uc, gw, *_ = _build_use_case(store, spy, media=media, astro=astro)

    await uc.claim_and_process_next()

    observed_ops = [op for op, _, _ in spy.observed_calls]
    assert "media.check_media_info" in observed_ops
    assert "astrology.generate_or_get_chart_image" in observed_ops
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert gw.sent_messages


async def test_c2_3a_fix1_05_followup_llm_calls_run_outside_active_uow() -> None:
    """Case C2.3a-fix1-05 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user_with_profile(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        flow_override="legacy",
        confirmed=True,
        fetched_chart_context_json={
            "kundli_id": "knd_1",
            "topic": "career",
            "chart_facts_summary": "Jupiter-Saturn dasha",
            "reading_summary": "Good growth period",
            "free_followups_used": 0,
        },
    )
    item = _enqueue_turn(store, uid, "aur details batao mere dasha ke baare mein")

    spy = _SpyTxState()
    llm = _TxCheckingLlm(spy)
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
        {
            "status": "Success",
            "result_text": "Jupiter-Saturn dasha mein steady growth ke yog hain.",
        }
    ]
    uc, gw, *_ = _build_use_case(
        store,
        spy,
        llm=llm,
        config_overrides={"max_free_followups_per_reading": 3},
    )

    await uc.claim_and_process_next()

    observed_ops = [op for op, _, _ in spy.observed_calls]
    assert "llm.generate(context_empathy)" in observed_ops
    assert "llm.generate(chat)" in observed_ops
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    ctx = store.states[uid].fetched_chart_context_json or {}
    assert ctx.get("free_followups_used") == 1
    assert gw.sent_messages


async def test_c2_3a_fix1_06_entitlement_and_catalog_run_outside_active_uow() -> None:
    """Case C2.3a-fix1-06 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user_with_profile(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        flow_override="legacy",
        confirmed=True,
        fetched_chart_context_json=None,
    )
    store.states[uid].non_ack_turns_since_pitch = 10
    store.states[uid].last_paywall_pitch_at = FIXED_NOW - timedelta(days=2)
    item = _enqueue_turn(store, uid, "meri shaadi kab hogi?")

    spy = _SpyTxState()
    orders = _TxCheckingOrders(spy)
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
    uc, gw, *_ = _build_use_case(store, spy, orders=orders)

    await uc.claim_and_process_next()

    observed_ops = [op for op, _, _ in spy.observed_calls]
    assert "orders.check_entitlement" in observed_ops
    assert "orders.get_catalog_offers" in observed_ops
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert gw.sent_messages


async def test_c2_3a_fix1_07_compaction_llm_runs_outside_active_uow() -> None:
    """Case C2.3a-fix1-07 (verify.md Finding #8, CHG-002#6, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user_with_profile(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        flow_override="legacy",
        confirmed=True,
        fetched_chart_context_json=None,
    )
    # Seed enough history messages (~12,000 tokens) to cross the 60% threshold.
    long_body = "career aur shaadi ke baare mein vistar se batayein " * 50
    for idx in range(20):
        mid = generate_id("msg_")
        store.chat_messages.append(
            ChatMessage(
                id=mid,
                user_id=uid,
                direction="inbound" if idx % 2 == 0 else "outbound",
                content_text=f"Message {idx}: {long_body}",
                created_at=FIXED_NOW - timedelta(minutes=30 - idx),
            )
        )
    store.states[uid].non_ack_turns_since_pitch = 10
    store.states[uid].last_paywall_pitch_at = FIXED_NOW - timedelta(days=2)
    item = _enqueue_turn(store, uid, "meri shaadi kab hogi?")

    spy = _SpyTxState()
    llm = _TxCheckingLlm(spy)
    llm.responses_by_task_type["context_empathy"] = [
        {
            "status": "Success",
            "result_json": {"is_in_context_followup": False},
        },
        {
            "status": "Success",
            "result_text": "User asked about career and marriage timing.",
        },
    ]
    orders = _TxCheckingOrders(spy)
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
    uc, *_ = _build_use_case(
        store,
        spy,
        llm=llm,
        orders=orders,
    )

    await uc.claim_and_process_next()

    observed_ops = [op for op, _, _ in spy.observed_calls]
    assert "llm.generate(context_empathy)" in observed_ops
    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    summaries = [s for s in store.compacted_summaries if s.user_id == uid]
    assert summaries, "Expected compacted summary to be persisted"
    assert summaries[-1].summary_text.strip()


async def test_c2_3a_fix1_09_phase_a2_reacquires_for_update_and_commits_mutations() -> (
    None
):
    """Case C2.3a-fix1-09 (CHG-002 Stays the same, D-019, REQ-CONV-031)."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user_with_profile(
        store,
        stage=FlowStage.BIRTH_COLLECTION,
        has_received_free_overview=False,
        flow_override="conv_v2",
        confirmed=False,
    )
    item = _enqueue_turn(store, uid, "Mera naam Kabir hai, 12 Aug 1994, 08:00 AM")

    spy = _SpyTxState()
    llm = _TxCheckingLlm(spy)
    llm.responses_by_task_type["live_agent"] = [
        {
            "status": "Success",
            "result_json": {
                "reply_text": "Dhanyavaad Kabir ji! Ab apna janm shehar batayein.",
                "extracted": {
                    "display_name": "Kabir",
                    "birth_date": "1994-08-12",
                    "birth_time": "08:00",
                },
            },
        }
    ]
    uc, gw, *_ = _build_use_case(store, spy, llm=llm)

    await uc.claim_and_process_next()

    assert not spy.violations, f"Active UoW/lock violations: {spy.violations}"
    assert spy.get_for_update_calls >= 1, "Phase A2 must re-acquire get_for_update"
    assert store.turn_queue[item.turn_id].status == TurnStatus.COMPLETED
    assert store.profiles[pid].display_name == "Kabir"
    assert store.profiles[pid].birth_date == date(1994, 8, 12)
    directions = {m.direction for m in store.chat_messages if m.user_id == uid}
    assert "inbound" in directions
    assert "outbound" in directions
    assert gw.sent_messages
