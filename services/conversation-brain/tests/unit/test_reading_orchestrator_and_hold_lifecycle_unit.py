"""Unit tests for Task 3.2b: ReadingOrchestrator, Hold Lifecycle, Overrides & PII."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import structlog.testing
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
    SentMessageCall,
)
from conversation_brain.adapters.providers.fake_scripture_adapter import (
    FakeScriptureAdapter,
)
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ChatMessage,
    ConversationState,
    HoldSettlementOutboxItem,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import (
    AstrologyError,
    LlmError,
    OrdersPermanentError,
    OrdersTransientError,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    OutboxAction,
    OutboxStatus,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import ReserveHoldResult, SendMessageResult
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


def _seed_ready_for_paid_confirm(
    store: InMemoryBrainStore,
    *,
    question: str = "Meri naukri aur promotion ka samay bataiye",
    topic: str = "career",
    is_under_12: bool = False,
    stage: FlowStage = FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
    has_received_free_overview: bool = True,
    action_type: str = "deep_question",
    chart_media_id: str | None = "med_chart_1",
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
        relationship="child" if is_under_12 else "self",
        display_name="Ananya Verma",
        birth_date=date(2018, 5, 10) if is_under_12 else date(1992, 8, 15),
        birth_time=time(14, 30),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_seed_1",
        chart_media_id=chart_media_id,
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
        is_under_12=is_under_12,
    )
    pending_prec = (
        {
            "action_type": action_type,
            "credits_required": 1,
            "profile_id": pid,
            "question": question,
            "topic": topic,
        }
        if stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
        else None
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
        pending_precautionary_json=pending_prec,
        probing_state_json=(
            {
                "probe_count": 2,
                "asked_questions": ["q1", "q2"],
                "worry": question,
                "topic": topic,
            }
            if stage == FlowStage.PROBING
            else {}
        ),
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid, pid


def _enqueue_turn(
    store: InMemoryBrainStore,
    *,
    user_id: str,
    turn_id: str | None = None,
    text: str = "Confirm",
    interactive_reply: dict[str, Any] | None = None,
) -> str:
    tid = turn_id or generate_id("trn_")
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
        created_at=FIXED_NOW,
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
) -> ProcessTurnUseCase:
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
        clock=lambda: FIXED_NOW,
    )


async def test_3_2b_5_hold_heartbeat_lease_extension_expiry_and_ceiling() -> None:
    """Case 3.2b#5: Periodic heartbeat, lease extension, 404 expiry & ceiling abort."""
    # (a) Generation > 2 heartbeat intervals completes cleanly within ceiling
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(store_a)
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    llm_a = FakeLlmClient()
    llm_a.delay_sec = 0.14
    llm_a.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Career yog uttam hain."},
        {"status": "Success", "result_text": "SAAR: October se growth."},
    ]
    uc_a = _build_uc(
        store_a,
        gateway=gateway_a,
        orders=orders_a,
        llm=llm_a,
        config_overrides={
            "hold_heartbeat_interval_sec": 0.05,
            "hold_max_ceiling_sec": 5.0,
        },
    )
    tid_a = _enqueue_turn(
        store_a,
        user_id=uid_a,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_a.claim_and_process_next()

    assert len(orders_a.heartbeat_calls) >= 2
    assert store_a.states[uid_a].active_hold_id is None
    assert store_a.states[uid_a].active_turn_is_paid is False
    assert any(c.action == "commit" for c in orders_a.calls)
    assert store_a.turn_queue[tid_a].status == TurnStatus.COMPLETED

    # (b) Heartbeat 404 Hold Expired mid-generation -> abort Part 1, no commit
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_ready_for_paid_confirm(store_b)
    gateway_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    orders_b.heartbeat_error = OrdersPermanentError(
        "Hold expired", status_code=404, domain_status="Hold Expired / Not Found"
    )
    llm_b = FakeLlmClient()
    llm_b.delay_sec = 0.12
    llm_b.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Should not be delivered."},
        {"status": "Success", "result_text": "SAAR: Should not be delivered."},
    ]
    uc_b = _build_uc(
        store_b,
        gateway=gateway_b,
        orders=orders_b,
        llm=llm_b,
        config_overrides={
            "hold_heartbeat_interval_sec": 0.03,
            "hold_max_ceiling_sec": 5.0,
        },
    )
    tid_b = _enqueue_turn(
        store_b,
        user_id=uid_b,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_b.claim_and_process_next()

    assert not any(c.action == "commit" for c in orders_b.calls)
    assert not any(
        m.idempotency_key == f"msg:{tid_b}:p1:a1" for m in gateway_b.sent_messages
    )
    assert len(gateway_b.sent_messages) >= 1  # warm apology
    assert store_b.states[uid_b].active_hold_id is None
    assert store_b.states[uid_b].active_turn_is_paid is False

    # (c) Exceeds hold_max_ceiling_sec -> abort Part 1, no commit, warm apology
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_ready_for_paid_confirm(store_c)
    gateway_c = FakeMessagingGatewayClient()
    orders_c = FakeOrdersClient()
    llm_c = FakeLlmClient()
    llm_c.delay_sec = 0.16
    llm_c.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Too late."},
        {"status": "Success", "result_text": "SAAR: Too late."},
    ]
    uc_c = _build_uc(
        store_c,
        gateway=gateway_c,
        orders=orders_c,
        llm=llm_c,
        config_overrides={
            "hold_heartbeat_interval_sec": 0.03,
            "hold_max_ceiling_sec": 0.08,
        },
    )
    tid_c = _enqueue_turn(
        store_c,
        user_id=uid_c,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_c.claim_and_process_next()

    assert not any(c.action == "commit" for c in orders_c.calls)
    assert not any(
        m.idempotency_key == f"msg:{tid_c}:p1:a1" for m in gateway_c.sent_messages
    )
    assert len(gateway_c.sent_messages) >= 1  # warm apology
    assert store_c.states[uid_c].active_hold_id is None
    assert store_c.states[uid_c].active_turn_is_paid is False


async def test_3_2b_6_part1_accepted_uncertain_failed_and_window_closed() -> None:
    """Case 3.2b#6: Part 1 Accepted / Uncertain / Failed / Window Closed outcomes."""
    # (a) Part 1 Accepted -> commit_hold, cache, reset followups, Part 2+ & SAAR
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(store_a)
    store_a.states[uid_a].fetched_chart_context_json = {"free_followups_used": 4}
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    orders_a.reserve_hold_outcomes = [
        ReserveHoldResult(status="Success", hold_id="hld_1", credits_held=1)
    ]
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["paid_reading"] = [
        {
            "status": "Success",
            "result_text": "Part 1: Lagna overview.\n\nPart 2: Career timing details.",
        },
        {"status": "Success", "result_text": "SAAR: Career growth ahead."},
    ]
    uc_a = _build_uc(store_a, gateway=gateway_a, orders=orders_a, llm=llm_a)
    _enqueue_turn(
        store_a,
        user_id=uid_a,
        turn_id="trn_1",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_a.claim_and_process_next()

    assert any(
        c.action == "commit"
        and c.hold_id == "hld_1"
        and c.idempotency_key == "commit:trn_1"
        for c in orders_a.calls
    )
    assert store_a.states[uid_a].last_reading_cache_json is not None
    ctx_a = store_a.states[uid_a].fetched_chart_context_json
    assert ctx_a is not None
    assert ctx_a["free_followups_used"] == 0
    assert any(m.idempotency_key == "msg:trn_1:p1:a1" for m in gateway_a.sent_messages)
    assert len(gateway_a.sent_messages) >= 2  # Part 1 + Part 2/SAAR

    # (b) Part 1 Uncertain -> optimistic commit + alert, never resend Part 1
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_ready_for_paid_confirm(store_b)
    gateway_b = FakeMessagingGatewayClient()
    gateway_b.send_outcomes = ["Uncertain", "Accepted", "Accepted"]
    orders_b = FakeOrdersClient()
    orders_b.reserve_hold_outcomes = [
        ReserveHoldResult(status="Success", hold_id="hld_1", credits_held=1)
    ]
    alerts_b = FakeAlertSink()
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["paid_reading"] = [
        {
            "status": "Success",
            "result_text": "Part 1: Reading.\n\nPart 2: More details.",
        },
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    uc_b = _build_uc(
        store_b, gateway=gateway_b, orders=orders_b, llm=llm_b, alerts=alerts_b
    )
    _enqueue_turn(
        store_b,
        user_id=uid_b,
        turn_id="trn_1",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_b.claim_and_process_next()

    assert any(
        c.action == "commit"
        and c.hold_id == "hld_1"
        and c.idempotency_key == "commit:trn_1"
        for c in orders_b.calls
    )
    assert any(a.category == "uncertain_delivery_committed" for a in alerts_b.emitted)
    p1_calls = [m for m in gateway_b.sent_messages if ":p1:" in m.idempotency_key]
    assert len(p1_calls) == 1  # never resent Part 1
    assert len(gateway_b.sent_messages) >= 2

    # (c) Part 1 Failed -> notified_released_holds BEFORE release_hold + apology
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_ready_for_paid_confirm(store_c)
    gateway_c = FakeMessagingGatewayClient()
    gateway_c.send_outcomes = ["Failed", "Accepted"]  # Part 1 fails, apology succeeds
    orders_c = FakeOrdersClient()
    orders_c.reserve_hold_outcomes = [
        ReserveHoldResult(status="Success", hold_id="hld_1", credits_held=1)
    ]
    recorded_before_release: list[bool] = []
    orders_c.on_release = lambda hid: recorded_before_release.append(
        hid in store_c.notified_released_holds
    )
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Reading."},
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    uc_c = _build_uc(store_c, gateway=gateway_c, orders=orders_c, llm=llm_c)
    _enqueue_turn(
        store_c,
        user_id=uid_c,
        turn_id="trn_1",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_c.claim_and_process_next()

    assert recorded_before_release == [True]
    assert any(
        c.action == "release"
        and c.hold_id == "hld_1"
        and c.idempotency_key == "release:trn_1"
        and c.reason == "caller_release"
        for c in orders_c.calls
    )
    assert len(gateway_c.sent_messages) >= 2  # Part 1 + warm apology

    # (d) Part 1 Window Closed -> release_hold WITHOUT notified_released_holds/apology
    store_d = InMemoryBrainStore()
    uid_d, _ = _seed_ready_for_paid_confirm(store_d)
    gateway_d = FakeMessagingGatewayClient()
    gateway_d.send_outcomes = ["Window Closed"]
    orders_d = FakeOrdersClient()
    orders_d.reserve_hold_outcomes = [
        ReserveHoldResult(status="Success", hold_id="hld_1", credits_held=1)
    ]
    llm_d = FakeLlmClient()
    llm_d.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Reading."},
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    uc_d = _build_uc(store_d, gateway=gateway_d, orders=orders_d, llm=llm_d)
    _enqueue_turn(
        store_d,
        user_id=uid_d,
        turn_id="trn_1",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_d.claim_and_process_next()

    assert "hld_1" not in store_d.notified_released_holds
    assert any(
        c.action == "release"
        and c.hold_id == "hld_1"
        and c.idempotency_key == "release:trn_1"
        and c.reason == "caller_release"
        for c in orders_d.calls
    )
    assert len(gateway_d.sent_messages) == 1  # only Part 1 attempt, no apology


async def test_3_2b_7_initial_overview_chart_first_and_part1_commit_gate() -> None:
    """Case 3.2b#7: Initial overview chart-first best-effort; Part 1 commit gate."""
    # (a) Chart succeeds, Part 1 Accepted -> chart before Part 1, commit, overview
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(
        store_a,
        stage=FlowStage.PROBING,
        has_received_free_overview=False,
        action_type="initial_overview",
        chart_media_id="med_chart_1",
    )
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapka kundli overview ready hai."}
    ]
    uc_a = _build_uc(store_a, gateway=gateway_a, orders=orders_a, llm=llm_a)
    tid_a = _enqueue_turn(store_a, user_id=uid_a, text="Ji bataiye")
    await uc_a.claim_and_process_next()

    keys_a = [m.idempotency_key for m in gateway_a.sent_messages]
    assert f"msg:{tid_a}:chart:a1" in keys_a
    assert f"msg:{tid_a}:p1:a1" in keys_a
    assert keys_a.index(f"msg:{tid_a}:chart:a1") < keys_a.index(f"msg:{tid_a}:p1:a1")
    assert any(c.action == "commit" for c in orders_a.calls)
    assert store_a.states[uid_a].has_received_free_overview is True

    # (b) Chart fails, Part 1 Accepted -> still sends Part 1 and commits
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_ready_for_paid_confirm(
        store_b,
        stage=FlowStage.PROBING,
        has_received_free_overview=False,
        action_type="initial_overview",
        chart_media_id="med_chart_1",
    )
    gateway_b = FakeMessagingGatewayClient()
    gateway_b.send_outcomes = ["Failed", "Accepted"]
    orders_b = FakeOrdersClient()
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapka kundli overview ready hai."}
    ]
    uc_b = _build_uc(store_b, gateway=gateway_b, orders=orders_b, llm=llm_b)
    tid_b = _enqueue_turn(store_b, user_id=uid_b, text="Ji bataiye")
    await uc_b.claim_and_process_next()

    assert any(
        m.idempotency_key == f"msg:{tid_b}:p1:a1" for m in gateway_b.sent_messages
    )
    assert any(c.action == "commit" for c in orders_b.calls)
    assert store_b.states[uid_b].has_received_free_overview is True

    # (c) Chart succeeds, Part 1 Failed -> releases hold (caller_release), no commit
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_ready_for_paid_confirm(
        store_c,
        stage=FlowStage.PROBING,
        has_received_free_overview=False,
        action_type="initial_overview",
        chart_media_id="med_chart_1",
    )
    gateway_c = FakeMessagingGatewayClient()
    gateway_c.send_outcomes = ["Accepted", "Failed", "Accepted"]
    orders_c = FakeOrdersClient()
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapka kundli overview ready hai."}
    ]
    uc_c = _build_uc(store_c, gateway=gateway_c, orders=orders_c, llm=llm_c)
    _enqueue_turn(store_c, user_id=uid_c, text="Ji bataiye")
    await uc_c.claim_and_process_next()

    assert not any(c.action == "commit" for c in orders_c.calls)
    assert any(
        c.action == "release" and c.reason == "caller_release" for c in orders_c.calls
    )


async def test_3_2b_8_paid_8part_saar_retries_scripture_and_404_recreate() -> None:
    """Case 3.2b#8: 8-part + SAAR, retries, fallback, non-fatal SAAR/scripture, 404."""
    # (a) Happy path 8-part + SAAR: Part 2 retries once; Part 3 falls back to text
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(store_a, reply_mode="voice")
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    scripture_a = FakeScriptureAdapter()
    alerts_a = FakeAlertSink()

    def _gw_handler(call: SentMessageCall) -> SendMessageResult:
        if ":p2:a1" in call.idempotency_key:
            return SendMessageResult(status="Failed", failure_reason="temp_err")
        if ":p3:a1" in call.idempotency_key or ":p3:a2" in call.idempotency_key:
            return SendMessageResult(status="Failed", failure_reason="temp_err")
        return SendMessageResult(status="Accepted", message_id="msg_ok")

    gateway_a.send_handler = _gw_handler
    llm_a = FakeLlmClient()
    long_8part = "\n\n".join(
        f"Part {i}: Detailed Vedic astrological guidance for section {i} "
        + ("shanti " * 25)
        for i in range(1, 9)
    )
    llm_a.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": long_8part},
        {"status": "Success", "result_text": "SAAR:\n- Point 1\n- Point 2"},
    ]
    uc_a = _build_uc(
        store_a,
        gateway=gateway_a,
        orders=orders_a,
        llm=llm_a,
        scripture=scripture_a,
        alerts=alerts_a,
        config_overrides={"voice_part_max_chars": 500},
    )
    tid_a = _enqueue_turn(
        store_a,
        user_id=uid_a,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_a.claim_and_process_next()

    assert len(scripture_a.calls) == 1
    assert any(c.action == "commit" for c in orders_a.calls)
    sent_keys = [m.idempotency_key for m in gateway_a.sent_messages]
    assert f"msg:{tid_a}:p1:a1" in sent_keys
    assert f"msg:{tid_a}:p2:a1" in sent_keys
    assert f"msg:{tid_a}:p2:a2" in sent_keys
    p3_calls = [
        m for m in gateway_a.sent_messages if f"msg:{tid_a}:p3:" in m.idempotency_key
    ]
    assert len(p3_calls) >= 3
    assert p3_calls[-1].message_type == "text"

    # (b) SAAR 503 -> non-fatal: main reading delivered, commit, warning alert
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_ready_for_paid_confirm(store_b)
    gateway_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    alerts_b = FakeAlertSink()
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Main paid reading."},
        LlmError(
            "All providers failed",
            status_code=503,
            domain_status="All Providers Failed",
        ),
    ]
    uc_b = _build_uc(
        store_b, gateway=gateway_b, orders=orders_b, llm=llm_b, alerts=alerts_b
    )
    _enqueue_turn(
        store_b,
        user_id=uid_b,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_b.claim_and_process_next()

    assert any(c.action == "commit" for c in orders_b.calls)
    assert any(a.severity == "warning" for a in alerts_b.emitted)
    assert len(gateway_b.sent_messages) >= 1

    # (c) ScriptureKnowledgePort raises -> proceeds with chart facts alone
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_ready_for_paid_confirm(store_c)
    gateway_c = FakeMessagingGatewayClient()
    orders_c = FakeOrdersClient()
    scripture_c = FakeScriptureAdapter(fail_with=RuntimeError("scripture timeout"))
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Reading from chart facts."},
        {"status": "Success", "result_text": "SAAR: Key takeaways."},
    ]
    uc_c = _build_uc(
        store_c, gateway=gateway_c, orders=orders_c, llm=llm_c, scripture=scripture_c
    )
    _enqueue_turn(
        store_c,
        user_id=uid_c,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_c.claim_and_process_next()

    assert any(c.action == "commit" for c in orders_c.calls)
    assert len(gateway_c.sent_messages) >= 1

    # (d) AstrologyClient.get_chart 404 -> silently re-creates kundli & updates profile
    store_d = InMemoryBrainStore()
    uid_d, pid_d = _seed_ready_for_paid_confirm(store_d)
    gateway_d = FakeMessagingGatewayClient()
    orders_d = FakeOrdersClient()
    astro_d = FakeAstrologyClient()
    astro_d.get_chart_outcomes = [
        AstrologyError("Not found", status_code=404, domain_status="Not Found")
    ]
    llm_d = FakeLlmClient()
    llm_d.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Reading after kundli recreate."},
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    uc_d = _build_uc(
        store_d, gateway=gateway_d, orders=orders_d, llm=llm_d, astro=astro_d
    )
    _enqueue_turn(
        store_d,
        user_id=uid_d,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_d.claim_and_process_next()

    assert len(astro_d.chart_calls) == 1
    assert store_d.profiles[pid_d].kundli_id == "knd_fake_1"
    assert any(c.action == "commit" for c in orders_d.calls)


async def test_3_2b_9_special_content_overrides_minor_grief_and_body() -> None:
    """Case 3.2b#9: Child (<12), grief/bereavement, and body/weight overrides."""
    # (a) Child is_under_12=True -> include_marriage_windows=False + child-safe
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(
        store_a,
        question="Mere bete ki shaadi aur career aur paisa kaisa rahega?",
        topic="marriage",
        is_under_12=True,
    )
    astro_a = FakeAstrologyClient()
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["paid_reading"] = [
        {
            "status": "Success",
            "result_text": "Bacche ki shiksha aur swasthya uttam rahega.",
        },
        {"status": "Success", "result_text": "SAAR: Shiksha par dhyan dein."},
    ]
    uc_a = _build_uc(
        store_a,
        gateway=FakeMessagingGatewayClient(),
        orders=FakeOrdersClient(),
        llm=llm_a,
        astro=astro_a,
    )
    _enqueue_turn(
        store_a,
        user_id=uid_a,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_a.claim_and_process_next()

    assert len(astro_a.get_transits_calls) == 1
    assert astro_a.get_transits_calls[0]["include_marriage_windows"] is False
    reading_call_a = next(c for c in llm_a.calls if c["task_type"] == "paid_reading")
    instr_a = reading_call_a["instructions"].lower()
    assert "child" in instr_a or "under 12" in instr_a or "minor" in instr_a
    assert "marriage" in instr_a and (
        "strip" in instr_a
        or "exclude" in instr_a
        or "avoid" in instr_a
        or "do not" in instr_a
    )

    # (b) Grief / bereavement override
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_ready_for_paid_confirm(
        store_b,
        question=(
            "Mere pita ji ka dehant ho gaya hai, main bahut dukh aur grief mein hoon"
        ),
        topic="family",
    )
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["paid_reading"] = [
        {
            "status": "Success",
            "result_text": "Ishwar aapko is kathin samay mein shakti dein.",
        },
        {"status": "Success", "result_text": "SAAR: Man ko shanti milegi."},
    ]
    uc_b = _build_uc(
        store_b,
        gateway=FakeMessagingGatewayClient(),
        orders=FakeOrdersClient(),
        llm=llm_b,
    )
    _enqueue_turn(
        store_b,
        user_id=uid_b,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_b.claim_and_process_next()

    reading_call_b = next(c for c in llm_b.calls if c["task_type"] == "paid_reading")
    instr_b = reading_call_b["instructions"].lower()
    assert "grief" in instr_b or "bereavement" in instr_b

    # (c) Body / weight sensitive focus override
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_ready_for_paid_confirm(
        store_c,
        question="Mera weight bahut badh gaya hai, body image ko lekar chinta hoti hai",
        topic="health",
    )
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["paid_reading"] = [
        {
            "status": "Success",
            "result_text": "Sattvic dincharya aur santulan se laabh hoga.",
        },
        {"status": "Success", "result_text": "SAAR: Santulit jeevan shaili apnayein."},
    ]
    uc_c = _build_uc(
        store_c,
        gateway=FakeMessagingGatewayClient(),
        orders=FakeOrdersClient(),
        llm=llm_c,
    )
    _enqueue_turn(
        store_c,
        user_id=uid_c,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_c.claim_and_process_next()

    reading_call_c = next(c for c in llm_c.calls if c["task_type"] == "paid_reading")
    instr_c = reading_call_c["instructions"].lower()
    assert "body" in instr_c or "weight" in instr_c


async def test_3_2b_10_llm_compaction_retry_refusal_and_astro_errors() -> None:
    """Case 3.2b#10: LLM 422 compaction retry, 502/503/429 release, refusal, astro."""
    # (a) LLM 422 Limit Exceeded once -> force-compacts and retries once -> commits
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(store_a)
    for i in range(6):
        store_a.chat_messages.append(
            ChatMessage(
                id=generate_id("cmsg_"),
                user_id=uid_a,
                direction="inbound" if i % 2 == 0 else "outbound",
                content_text=f"Old history turn {i} " + ("detail " * 50),
                token_estimate=500,
                created_at=FIXED_NOW - timedelta(minutes=10 - i),
            )
        )
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    llm_a = FakeLlmClient()
    llm_a.responses_by_task_type["paid_reading"] = [
        LlmError(
            "Context limit exceeded",
            status_code=422,
            domain_status="Invalid Input / Limit Exceeded",
        ),
        {"status": "Success", "result_text": "Part 1: Reading after compaction."},
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    llm_a.responses_by_task_type["context_empathy"] = [
        {"status": "Success", "result_text": "Compacted history summary."}
    ]
    uc_a = _build_uc(store_a, gateway=gateway_a, orders=orders_a, llm=llm_a)
    _enqueue_turn(
        store_a,
        user_id=uid_a,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_a.claim_and_process_next()

    assert len(store_a.compacted_summaries) >= 1
    assert any(c.action == "commit" for c in orders_a.calls)

    # (b) LLM fails twice with 422, or 502/503/429 -> releases hold, apology, Ops alert
    llm_failure_cases: list[list[Exception]] = [
        [
            LlmError(
                "Too big",
                status_code=422,
                domain_status="Invalid Input / Limit Exceeded",
            ),
            LlmError(
                "Still too big",
                status_code=422,
                domain_status="Invalid Input / Limit Exceeded",
            ),
        ],
        [LlmError("Bad format", status_code=502, domain_status="Formatting Error")],
        [LlmError("Down", status_code=503, domain_status="All Providers Failed")],
        [LlmError("Budget", status_code=429, domain_status="Budget Exceeded")],
        [LlmError("Disabled", status_code=503, domain_status="Service Disabled")],
    ]
    for errs in llm_failure_cases:
        store_b = InMemoryBrainStore()
        uid_b, _ = _seed_ready_for_paid_confirm(store_b)
        gateway_b = FakeMessagingGatewayClient()
        orders_b = FakeOrdersClient()
        alerts_b = FakeAlertSink()
        llm_b = FakeLlmClient()
        llm_b.responses_by_task_type["paid_reading"] = list(errs)
        uc_b = _build_uc(
            store_b, gateway=gateway_b, orders=orders_b, llm=llm_b, alerts=alerts_b
        )
        _enqueue_turn(
            store_b,
            user_id=uid_b,
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_b.claim_and_process_next()

        assert any(
            c.action == "release" and c.reason == "caller_release"
            for c in orders_b.calls
        )
        assert len(gateway_b.sent_messages) >= 1
        assert len(alerts_b.emitted) >= 1

    # (c) LLM 422 Refused / Blocked -> safe alternative + release hold
    store_c = InMemoryBrainStore()
    uid_c, _ = _seed_ready_for_paid_confirm(store_c)
    gateway_c = FakeMessagingGatewayClient()
    orders_c = FakeOrdersClient()
    llm_c = FakeLlmClient()
    llm_c.responses_by_task_type["paid_reading"] = [
        LlmError(
            "Blocked", status_code=422, domain_status="Refused / Blocked by Provider"
        )
    ]
    uc_c = _build_uc(store_c, gateway=gateway_c, orders=orders_c, llm=llm_c)
    _enqueue_turn(
        store_c,
        user_id=uid_c,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_c.claim_and_process_next()

    assert any(
        c.action == "release" and c.reason == "caller_release" for c in orders_c.calls
    )
    assert len(gateway_c.sent_messages) >= 1

    # (d) astrology-kundli 429 Quota or 503 All Providers Failed -> release + alert
    for astro_err in (
        AstrologyError(
            "Quota", status_code=429, domain_status="Quota / Budget Exceeded"
        ),
        AstrologyError("Failed", status_code=503, domain_status="All Providers Failed"),
    ):
        store_d = InMemoryBrainStore()
        uid_d, _ = _seed_ready_for_paid_confirm(store_d)
        gateway_d = FakeMessagingGatewayClient()
        orders_d = FakeOrdersClient()
        alerts_d = FakeAlertSink()
        astro_d = FakeAstrologyClient()
        astro_d.get_chart_outcomes = [astro_err]
        uc_d = _build_uc(
            store_d,
            gateway=gateway_d,
            orders=orders_d,
            llm=FakeLlmClient(),
            astro=astro_d,
            alerts=alerts_d,
        )
        _enqueue_turn(
            store_d,
            user_id=uid_d,
            interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
        )
        await uc_d.claim_and_process_next()

        assert any(
            c.action == "release" and c.reason == "caller_release"
            for c in orders_d.calls
        )
        assert len(gateway_d.sent_messages) >= 1
        assert len(alerts_d.emitted) >= 1


async def test_3_2b_11_suppress_delivery_and_hold_settlement_outbox_durability() -> (
    None
):
    """Case 3.2b#11: suppress_delivery silences reading; commit 5xx -> outbox."""
    # (a) Mid-reading Crisis bypass sets suppress_delivery=True before Part 1 send
    store_a = InMemoryBrainStore()
    uid_a, _ = _seed_ready_for_paid_confirm(store_a)
    gateway_a = FakeMessagingGatewayClient()
    orders_a = FakeOrdersClient()
    llm_a = FakeLlmClient()

    def _trigger_crisis_mid_llm(call: dict[str, Any]) -> dict[str, Any]:
        store_a.states[uid_a].suppress_delivery = True
        return {"status": "Success", "result_text": "Part 1: Must be suppressed."}

    llm_a.response_handler = _trigger_crisis_mid_llm
    uc_a = _build_uc(store_a, gateway=gateway_a, orders=orders_a, llm=llm_a)
    _enqueue_turn(
        store_a,
        user_id=uid_a,
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_a.claim_and_process_next()

    assert len(gateway_a.sent_messages) == 0
    assert not any(c.action == "commit" for c in orders_a.calls)

    # (b) commit_hold fails 3 times with 5xx -> persisted in hold_settlement_outbox
    store_b = InMemoryBrainStore()
    uid_b, _ = _seed_ready_for_paid_confirm(store_b)
    gateway_b = FakeMessagingGatewayClient()
    orders_b = FakeOrdersClient()
    orders_b.reserve_hold_outcomes = [
        ReserveHoldResult(status="Success", hold_id="hld_obx", credits_held=1)
    ]
    orders_b.set_outcomes(
        "hld_obx",
        [
            OrdersTransientError("503 #1", status_code=503),
            OrdersTransientError("503 #2", status_code=503),
            OrdersTransientError("503 #3", status_code=503),
        ],
    )
    llm_b = FakeLlmClient()
    llm_b.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Reading delivered."},
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    uc_b = _build_uc(store_b, gateway=gateway_b, orders=orders_b, llm=llm_b)
    _enqueue_turn(
        store_b,
        user_id=uid_b,
        turn_id="trn_obx",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )
    await uc_b.claim_and_process_next()

    outbox_items = list(store_b.hold_settlement_outbox.values())
    assert any(
        item.hold_id == "hld_obx"
        and item.action == OutboxAction.COMMIT
        and item.idempotency_key == "commit:trn_obx"
        and item.status == OutboxStatus.PENDING
        for item in outbox_items
    )

    # (c) Outbox worker: 404 -> dead_letter + critical; 20 transient -> dead_letter
    clock_c = [FIXED_NOW]
    store_c = InMemoryBrainStore()
    orders_c = FakeOrdersClient()
    alerts_c = FakeAlertSink()
    outbox_uc = HoldSettlementOutboxUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_c),
        orders_client=orders_c,
        alert_sink=alerts_c,
        clock=lambda: clock_c[0],
    )

    obx_404 = generate_id("obx_")
    store_c.hold_settlement_outbox[obx_404] = HoldSettlementOutboxItem(
        id=obx_404,
        hold_id="hld_404",
        action=OutboxAction.COMMIT,
        idempotency_key="commit:trn_404",
        run_at=clock_c[0],
    )
    orders_c.set_outcomes("hld_404", [OrdersPermanentError("404", status_code=404)])
    await outbox_uc.process_due_items()
    assert store_c.hold_settlement_outbox[obx_404].status == OutboxStatus.DEAD_LETTER
    assert any(a.severity == "critical" for a in alerts_c.emitted)

    obx_20 = generate_id("obx_")
    store_c.hold_settlement_outbox[obx_20] = HoldSettlementOutboxItem(
        id=obx_20,
        hold_id="hld_20",
        action=OutboxAction.COMMIT,
        idempotency_key="commit:trn_20",
        run_at=clock_c[0],
    )
    orders_c.set_outcomes("hld_20", [OrdersTransientError("503") for _ in range(25)])
    for _ in range(20):
        await outbox_uc.process_due_items()
        item = store_c.hold_settlement_outbox[obx_20]
        if item.run_at is not None and item.run_at > clock_c[0]:
            clock_c[0] = item.run_at

    assert store_c.hold_settlement_outbox[obx_20].attempts == 20
    assert store_c.hold_settlement_outbox[obx_20].status == OutboxStatus.DEAD_LETTER


async def test_3_2b_12_structured_logs_redaction_and_no_pii_leak() -> None:
    """Case 3.2b#12: INFO logs contain correlation IDs and NEVER leak PII."""
    store = InMemoryBrainStore()
    uid, _ = _seed_ready_for_paid_confirm(
        store,
        question="Secret personal career question XYZ987",
        stage=FlowStage.AWAITING_PRECAUTIONARY_CONFIRM,
    )
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = [
        {"status": "Success", "result_text": "Part 1: Reading for Ananya Verma."},
        {"status": "Success", "result_text": "SAAR: Summary."},
    ]
    uc = _build_uc(store, gateway=gateway, orders=orders, llm=llm)
    tid = _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm Secret personal career question XYZ987",
        interactive_reply={"id": "precautionary_confirm", "title": "Confirm"},
    )

    with structlog.testing.capture_logs() as captured:
        await uc.claim_and_process_next()

    assert any(c.action == "commit" for c in orders.calls)
    assert len(captured) >= 1
    info_logs = [entry for entry in captured if entry.get("log_level") == "info"]
    assert len(info_logs) >= 1
    assert any(
        entry.get("user_id") == uid and entry.get("turn_id") == tid
        for entry in info_logs
    )
    serialized = " ".join(str(entry) for entry in info_logs)
    assert "919876543210" not in serialized
    assert "Ananya Verma" not in serialized
    assert "Secret personal career question XYZ987" not in serialized
