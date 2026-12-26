"""Unit tests for Task 3.2b: Probing, Follow-Up Classifier & Precautionary Notice."""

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
    FakeVoiceSpeechClient,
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
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import EntitlementCheckResult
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


def _seed_confirmed_user(
    store: InMemoryBrainStore,
    *,
    stage: FlowStage = FlowStage.PROBING,
    has_received_free_overview: bool = False,
    fetched_chart_context_json: dict[str, Any] | None = None,
    last_reading_cache_json: dict[str, Any] | None = None,
    pending_precautionary_json: dict[str, Any] | None = None,
    reply_mode: str = "text",
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        reply_mode=reply_mode,
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship="self",
        display_name="Ananya Verma",
        birth_date=date(1992, 8, 15),
        birth_time=time(14, 30),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_seed_1",
        chart_media_id="med_chart_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        fetched_chart_context_json=fetched_chart_context_json,
        last_reading_cache_json=last_reading_cache_json,
        pending_precautionary_json=pending_precautionary_json,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, pid


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    text: str = "",
    interactive_reply: dict[str, Any] | None = None,
    now: datetime = FIXED_NOW,
) -> str:
    tid = generate_id("trn_")
    item: dict[str, Any] = {
        "item_type": "interactive" if interactive_reply else "text",
        "text": text,
    }
    if interactive_reply is not None:
        item["interactive_reply"] = interactive_reply
    store.turn_queue[tid] = TurnQueueItem(
        turn_id=tid,
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={"items": [item]},
        trace_id=generate_id("trc_"),
        status=TurnStatus.QUEUED,
        created_at=now,
    )
    return tid


def _build_uc(
    store: InMemoryBrainStore,
    *,
    gateway: FakeMessagingGatewayClient,
    orders: FakeOrdersClient,
    llm: FakeLlmClient,
    astro: FakeAstrologyClient | None = None,
    alerts: FakeAlertSink | None = None,
    scripture: FakeScriptureAdapter | None = None,
    config_overrides: dict[str, Any] | None = None,
    clock_ref: list[datetime] | None = None,
) -> ProcessTurnUseCase:
    current = clock_ref if clock_ref is not None else [FIXED_NOW]
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts or FakeAlertSink(),
        config_store=_make_config_store(config_overrides),
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=astro or FakeAstrologyClient(),
        orders_client=orders,
        media_client=FakeMediaClient(),
        scripture_port=scripture or FakeScriptureAdapter(),
        clock=lambda: current[0],
    )


async def test_3_2b_1_durable_probing_zero_hold_and_hurried_stop() -> None:
    """Case 3.2b#1: Durable probing across 6h with 0 holds; hurried stops turn 1."""
    # (a) 2 brief probe turns separated by 6 hours -> 0 holds during probing,
    # transitions to reading once max_free_probes=2 is reached.
    clock_ref = [FIXED_NOW]
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(store, stage=FlowStage.PROBING)
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapki kundli mein Guru ki kripa hai."}
    ]

    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
        clock_ref=clock_ref,
    )

    _enqueue_turn(
        store, user_id=uid, text="Career ke baare mein jaanna hai", now=clock_ref[0]
    )
    await uc.claim_and_process_next()

    state = store.states[uid]
    assert len(orders.reserve_hold_calls) == 0
    assert state.stage == FlowStage.PROBING
    assert state.probing_state_json.get("probe_count", 0) == 1
    assert state.probing_state_json.get("asked_questions")

    # 6 hours later, user replies briefly -> reaches max_free_probes=2 -> runs reading
    clock_ref[0] = FIXED_NOW + timedelta(hours=6)
    _enqueue_turn(store, user_id=uid, text="Job switch karna hai", now=clock_ref[0])
    await uc.claim_and_process_next()

    state = store.states[uid]
    assert state.has_received_free_overview is True
    assert state.stage == FlowStage.POST_OVERVIEW
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "initial_overview"

    # (b) Detailed/hurried question on probe turn 1 -> stops immediately
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_confirmed_user(store_b, stage=FlowStage.PROBING)
    gateway_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapka samay ab sudhar raha hai."}
    ]
    uc_b = _build_uc(
        store_b,
        gateway=gateway_b,
        orders=orders_b,
        llm=llm_b,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(
        store_b,
        user_id=uid_b,
        text=(
            "Jaldi batao please, pichle 2 saal se meri naukri mein promotion ruka "
            "hua hai aur ghar mein shaadi ke liye bahut pressure hai, turant batao"
        ),
    )
    await uc_b.claim_and_process_next()

    state_b = store_b.states[uid_b]
    assert state_b.has_received_free_overview is True
    assert state_b.stage == FlowStage.POST_OVERVIEW
    assert len(orders_b.reserve_hold_calls) == 1


async def test_3_2b_2_followup_cap_unlimited_new_topic_and_repeat_cache() -> None:
    """Case 3.2b#2: Follow-up classifier, cap, unlimited, new topic & repeat."""
    base_context = {
        "kundli_id": "knd_seed_1",
        "topic": "career",
        "chart_facts_summary": "Mesh lagna, Jupiter Mahadasha",
        "reading_summary": "Career growth starts after October.",
        "free_followups_used": 2,
    }

    # (a) Under cap (2 < 5) & followup=True -> chat, increments to 3, 0 credits
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_confirmed_user(
        store_a,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        fetched_chart_context_json=dict(base_context),
    )
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["context_empathy"] = [
        {
            "status": "Success",
            "result_json": {"is_in_context_followup": True, "detected_topic": "career"},
        }
    ]
    llm_a.responses_by_task_type["chat"] = [
        {"status": "Success", "result_text": "October ke baad naya avsar milega."}
    ]
    uc_a = _build_uc(
        store_a,
        gateway=gateway_a,
        orders=orders_a,
        llm=llm_a,
        config_overrides={"max_free_followups_per_reading": 5},
    )
    _enqueue_turn(store_a, user_id=uid_a, text="October mein kis week mein try karoon?")
    await uc_a.claim_and_process_next()

    assert len(orders_a.entitlement_calls) == 0
    assert len(orders_a.reserve_hold_calls) == 0
    assert any(
        c["task_type"] == "chat" and c["expected_output_format"] == "plain_text"
        for c in llm_a.calls
    )
    ctx_a = store_a.states[uid_a].fetched_chart_context_json
    assert ctx_a is not None
    assert ctx_a["free_followups_used"] == 3

    # (b) At cap (5 == 5) -> proceeds to entitlement check & precautionary notice
    store_b = InMemoryBrainStore()
    ctx_at_cap = dict(base_context, free_followups_used=5)
    uid_b, _ = _seed_confirmed_user(
        store_b,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        fetched_chart_context_json=ctx_at_cap,
    )
    gateway_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    orders_b.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    llm_b = FakeLlmClient()
    uc_b = _build_uc(
        store_b,
        gateway=gateway_b,
        orders=orders_b,
        llm=llm_b,
        config_overrides={"max_free_followups_per_reading": 5},
    )
    _enqueue_turn(
        store_b, user_id=uid_b, text="Aur promotion ke baare mein detail batao"
    )
    await uc_b.claim_and_process_next()

    assert len(orders_b.entitlement_calls) == 1
    assert len(orders_b.reserve_hold_calls) == 0
    assert store_b.states[uid_b].stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert store_b.states[uid_b].pending_precautionary_json is not None

    # (c) max_free_followups_per_reading=0 (unlimited) & used=12 -> free chat
    store_c = InMemoryBrainStore()
    ctx_unlimited = dict(base_context, free_followups_used=12)
    uid_c, _ = _seed_confirmed_user(
        store_c,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        fetched_chart_context_json=ctx_unlimited,
    )
    gateway_c = FakeMessagingGatewayClient()
    orders_c = FakeOrdersClient()
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["context_empathy"] = [
        {
            "status": "Success",
            "result_json": {"is_in_context_followup": True, "detected_topic": "career"},
        }
    ]
    llm_c.responses_by_task_type["chat"] = [
        {"status": "Success", "result_text": "Ji, aap dhairya rakhein."}
    ]
    uc_c = _build_uc(
        store_c,
        gateway=gateway_c,
        orders=orders_c,
        llm=llm_c,
        config_overrides={"max_free_followups_per_reading": 0},
    )
    _enqueue_turn(store_c, user_id=uid_c, text="Kya main resume abhi update kar loon?")
    await uc_c.claim_and_process_next()

    assert len(orders_c.entitlement_calls) == 0
    assert len(orders_c.reserve_hold_calls) == 0
    assert any(c["task_type"] == "chat" for c in llm_c.calls)

    # (d) New topic (is_in_context_followup=False) -> entitlement & precautionary
    store_d = InMemoryBrainStore()
    uid_d, _ = _seed_confirmed_user(
        store_d,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        fetched_chart_context_json=dict(base_context),
    )
    gateway_d = FakeMessagingGatewayClient()
    orders_d = FakeOrdersClient()
    orders_d.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    llm_d = FakeLlmClient()
    llm_d.responses_by_task_type["context_empathy"] = [
        {
            "status": "Success",
            "result_json": {
                "is_in_context_followup": False,
                "detected_topic": "marriage",
            },
        }
    ]
    uc_d = _build_uc(
        store_d,
        gateway=gateway_d,
        orders=orders_d,
        llm=llm_d,
        config_overrides={"max_free_followups_per_reading": 5},
    )
    _enqueue_turn(
        store_d, user_id=uid_d, text="Meri shaadi kab hogi aur life partner kaisa hoga?"
    )
    await uc_d.claim_and_process_next()

    assert len(orders_d.entitlement_calls) == 1
    assert len(orders_d.reserve_hold_calls) == 0
    assert store_d.states[uid_d].stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM

    # (e) Repeat last reading request -> resends cached text with 0 LLM/Orders calls
    store_e = InMemoryBrainStore()
    uid_e, _ = _seed_confirmed_user(
        store_e,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        fetched_chart_context_json=dict(base_context),
        last_reading_cache_json={
            "parts": ["Cached Part 1: Aapki kundli mein Guru balwan hain."],
            "saar": "SAAR: October se shubh samay.",
        },
    )
    gateway_e = FakeMessagingGatewayClient()
    orders_e = FakeOrdersClient()
    llm_e = FakeLlmClient()
    uc_e = _build_uc(store_e, gateway=gateway_e, orders=orders_e, llm=llm_e)
    _enqueue_turn(store_e, user_id=uid_e, text="Please repeat my last reading")
    await uc_e.claim_and_process_next()

    assert len(orders_e.entitlement_calls) == 0
    assert len(orders_e.reserve_hold_calls) == 0
    assert len(llm_e.calls) == 0
    assert len(gateway_e.sent_messages) >= 1
    assert any("Cached Part 1" in (m.text or "") for m in gateway_e.sent_messages)


async def test_3_2b_3_precautionary_confirm_cancel_and_overview_skip() -> None:
    """Case 3.2b#3: Precautionary notice confirm/cancel and overview skip."""
    # (a) & (b): New paid topic -> precautionary (0 hold) -> Confirm -> hold & reading
    store = InMemoryBrainStore()
    uid, _ = _seed_confirmed_user(
        store,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=3,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = [
        {
            "status": "Success",
            "result_text": "Part 1: Shaadi ke yog 2027 mein prabal hain.",
        },
        {"status": "Success", "result_text": "SAAR: 2027 Q1 shubh hai."},
    ]
    uc = _build_uc(store, gateway=gateway, orders=orders, llm=llm)

    _enqueue_turn(store, user_id=uid, text="Meri shaadi kab hogi?")
    await uc.claim_and_process_next()

    assert len(orders.reserve_hold_calls) == 0
    assert store.states[uid].stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert store.states[uid].pending_precautionary_json is not None
    assert len(gateway.sent_messages) == 1
    assert gateway.sent_messages[0].interactive is not None

    # (b) Confirm -> clears pending_precautionary_json, reserves hold:<turn_id>
    confirm_turn_id = _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc.claim_and_process_next()

    assert store.states[uid].pending_precautionary_json is None
    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["idempotency_key"] == f"hold:{confirm_turn_id}"
    assert store.states[uid].stage == FlowStage.POST_OVERVIEW

    # (c) Cancel -> clears pending_precautionary_json, returns post_overview, 0 hold
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_confirmed_user(
        store_c,
        stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
        has_received_free_overview=True,
        pending_precautionary_json={
            "action_type": "deep_question",
            "credits_required": 1,
            "profile_id": "prf_1",
            "question": "Meri shaadi kab hogi?",
            "topic": "marriage",
        },
    )
    gateway_c = FakeMessagingGatewayClient()
    orders_c = FakeOrdersClient()
    uc_c = _build_uc(store_c, gateway=gateway_c, orders=orders_c, llm=FakeLlmClient())

    _enqueue_turn(
        store_c,
        user_id=uid_c,
        text="Cancel",
        interactive_reply={"id": "precautionary_cancel", "title": "Cancel"},
    )
    await uc_c.claim_and_process_next()

    assert store_c.states[uid_c].pending_precautionary_json is None
    assert store_c.states[uid_c].stage == FlowStage.POST_OVERVIEW
    assert len(orders_c.reserve_hold_calls) == 0

    # (d) Initial overview skips precautionary notice and calls reserve_hold directly
    store_d = InMemoryBrainStore()
    uid_d, _ = _seed_confirmed_user(
        store_d,
        stage=FlowStage.PROBING,
        has_received_free_overview=False,
    )
    store_d.states[uid_d].probing_state_json = {
        "probe_count": 2,
        "asked_questions": ["q1", "q2"],
    }
    gateway_d = FakeMessagingGatewayClient()
    orders_d = FakeOrdersClient()
    llm_d = FakeLlmClient()
    llm_d.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Namaste, aapki kundli ka parichay."}
    ]
    uc_d = _build_uc(store_d, gateway=gateway_d, orders=orders_d, llm=llm_d)

    t_init = _enqueue_turn(store_d, user_id=uid_d, text="Ji career aur family dono")
    await uc_d.claim_and_process_next()

    assert len(orders_d.reserve_hold_calls) == 1
    assert orders_d.reserve_hold_calls[0]["action_type"] == "initial_overview"
    assert orders_d.reserve_hold_calls[0]["idempotency_key"] == f"hold:{t_init}"
    assert store_d.states[uid_d].pending_precautionary_json is None


async def test_3_2b_4_entitlement_and_reserve_hold_error_paths() -> None:
    """Case 3.2b#4: Insufficient credits, 409 races, 503 disabled, 400 invalid."""
    # (a) check_entitlement eligible=False -> 0 astrology/llm calls, paywall outcome
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_confirmed_user(
        store_a, stage=FlowStage.POST_OVERVIEW, has_received_free_overview=True
    )
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    orders_a.default_entitlement = EntitlementCheckResult(
        eligible=False,
        credits_required=1,
        available_credits=0,
        held_credits=0,
        shortfall_credits=1,
        resolved_action_type="deep_question",
    )
    astro_a = FakeAstrologyClient()
    llm_a = FakeLlmClient()
    uc_a = _build_uc(
        store_a, gateway=gateway_a, orders=orders_a, llm=llm_a, astro=astro_a
    )

    _enqueue_turn(store_a, user_id=uid_a, text="Meri shaadi kab hogi?")
    await uc_a.claim_and_process_next()

    assert len(astro_a.get_chart_calls) == 0
    assert not any(c["task_type"] == "paid_reading" for c in llm_a.calls)
    assert len(orders_a.reserve_hold_calls) == 0
    assert len(gateway_a.sent_messages) >= 1

    # (b) reserve_hold races with 409 Insufficient Credits -> paywall, 0 astrology/llm
    store_b = InMemoryBrainStore()
    uid_b, pid_b = _seed_confirmed_user(
        store_b,
        stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
        has_received_free_overview=True,
        pending_precautionary_json={
            "action_type": "deep_question",
            "credits_required": 1,
            "profile_id": "prf_1",
            "question": "Meri shaadi kab hogi?",
            "topic": "marriage",
        },
    )
    store_b.states[uid_b].pending_precautionary_json["profile_id"] = pid_b  # type: ignore[index]
    gateway_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    orders_b.reserve_hold_error = OrdersConflictError(
        "Insufficient credits", domain_status="Insufficient Credits"
    )
    astro_b = FakeAstrologyClient()
    llm_b = FakeLlmClient()
    uc_b = _build_uc(
        store_b, gateway=gateway_b, orders=orders_b, llm=llm_b, astro=astro_b
    )

    _enqueue_turn(
        store_b,
        user_id=uid_b,
        text="Confirm",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_b.claim_and_process_next()

    assert len(astro_b.get_chart_calls) == 0
    assert not any(c["task_type"] == "paid_reading" for c in llm_b.calls)
    assert len(gateway_b.sent_messages) >= 1

    # (c) reserve_hold returns 409 Hold Already Active -> polite wait, no double-hold
    store_c = InMemoryBrainStore()
    uid_c, pid_c = _seed_confirmed_user(
        store_c,
        stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
        has_received_free_overview=True,
        pending_precautionary_json={
            "action_type": "deep_question",
            "credits_required": 1,
            "profile_id": "prf_1",
            "question": "Career question",
            "topic": "career",
        },
    )
    store_c.states[uid_c].pending_precautionary_json["profile_id"] = pid_c  # type: ignore[index]
    gateway_c = FakeMessagingGatewayClient()
    orders_c = FakeOrdersClient()
    orders_c.reserve_hold_error = OrdersConflictError(
        "Hold already active", domain_status="Hold Already Active"
    )
    uc_c = _build_uc(store_c, gateway=gateway_c, orders=orders_c, llm=FakeLlmClient())

    _enqueue_turn(
        store_c,
        user_id=uid_c,
        text="Confirm",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_c.claim_and_process_next()

    assert len(orders_c.reserve_hold_calls) == 1
    assert len(gateway_c.sent_messages) >= 1

    # (d) reserve_hold 503 Service Disabled or 400 Invalid Input -> apology + alert
    for err in (
        OrdersTransientError(
            "Disabled", status_code=503, domain_status="Service Disabled"
        ),
        OrdersPermanentError("Bad req", status_code=400, domain_status="Invalid Input"),
    ):
        store_d = InMemoryBrainStore()
        uid_d, pid_d = _seed_confirmed_user(
            store_d,
            stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
            has_received_free_overview=True,
            pending_precautionary_json={
                "action_type": "deep_question",
                "credits_required": 1,
                "profile_id": "prf_1",
                "question": "Career question",
                "topic": "career",
            },
        )
        store_d.states[uid_d].pending_precautionary_json["profile_id"] = pid_d  # type: ignore[index]
        gateway_d = FakeMessagingGatewayClient()
        orders_d = FakeOrdersClient()
        orders_d.reserve_hold_error = err
        alerts_d = FakeAlertSink()
        uc_d = _build_uc(
            store_d,
            gateway=gateway_d,
            orders=orders_d,
            llm=FakeLlmClient(),
            alerts=alerts_d,
        )

        _enqueue_turn(
            store_d,
            user_id=uid_d,
            text="Confirm",
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_d.claim_and_process_next()

        assert len(gateway_d.sent_messages) >= 1
        assert len(alerts_d.emitted) >= 1
