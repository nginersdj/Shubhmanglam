"""Unit tests for Task 3.2c-fix2 (3.2c-fix2#01-#06, #10, #11)."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, time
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
from conversation_brain.application.credits_released_use_case import (
    CreditsReleasedCommand,
    CreditsReleasedUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.domain.entities import (
    BirthProfile,
    ConversationState,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.errors import OrdersPermanentError, OrdersTransientError
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    FlowStage,
    ProfileConfirmStatus,
    TurnStatus,
)
from conversation_brain.ports.clients import (
    EntitlementCheckResult,
    HoldHeartbeatResult,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)

HURRIED_FAMILY_QUESTION = (
    "Jaldi batao please, pichle 2 saal se career aur shaadi ke baare mein "
    "bahut chinta ho rahi hai, poori detail mein turant batao"
)


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _seed_user(
    store: InMemoryBrainStore,
    *,
    relationship: str = "daughter",
    display_name: str = "Riya Sharma",
    stage: FlowStage = FlowStage.PROBING,
    has_received_free_overview: bool = True,
    pending_precautionary_json: dict[str, Any] | None = None,
) -> tuple[str, str]:
    uid = generate_id("usr_")
    pid = generate_id("prf_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
        active_profile_id=pid,
        reply_mode="text",
    )
    store.profiles[pid] = BirthProfile(
        profile_id=pid,
        user_id=uid,
        relationship=relationship,
        display_name=display_name,
        birth_date=date(1998, 5, 12),
        birth_time=time(10, 15),
        time_accuracy="Exact",
        resolved_city="Jaipur",
        resolved_state="Rajasthan",
        latitude=26.9124,
        longitude=75.7873,
        kundli_id="knd_fix2_1",
        chart_media_id="med_fix2_1",
        confirmation_status=ProfileConfirmStatus.CONFIRMED.value,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=stage,
        has_received_free_overview=has_received_free_overview,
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
    alerts: FakeAlertSink | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> ProcessTurnUseCase:
    return ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts or FakeAlertSink(),
        config_store=_make_config_store(config_overrides),
        llm_client=llm,
        voice_client=FakeVoiceSpeechClient(),
        astrology_client=FakeAstrologyClient(),
        orders_client=orders,
        media_client=FakeMediaClient(),
        scripture_port=FakeScriptureAdapter(),
        clock=lambda: FIXED_NOW,
    )


def _find_button_id(
    gateway: FakeMessagingGatewayClient, *, contains: str
) -> str | None:
    for msg in reversed(gateway.sent_messages):
        if msg.interactive and isinstance(msg.interactive.get("buttons"), list):
            for btn in msg.interactive["buttons"]:
                btn_id = str(btn.get("id", ""))
                if contains in btn_id.lower():
                    return btn_id
    return None


def _paid_llm_responses() -> list[dict[str, Any] | Exception]:
    return [
        {
            "status": "Success",
            "result_text": (
                "1. Core snapshot\n2. Planetary summary\n3. Timing\n"
                "4. Practical steps\n5. Guidance"
            ),
        }
    ]


class _FailingEntitlementOrdersClient(FakeOrdersClient):
    def __init__(self, exc: Exception) -> None:
        super().__init__()
        self._exc = exc

    async def check_entitlement(
        self,
        *,
        user_id: str,
        action_type: str,
        profile_id: str | None = None,
        trace_id: str | None = None,
        turn_id: str | None = None,
    ) -> EntitlementCheckResult:
        self.entitlement_calls.append(
            {
                "user_id": user_id,
                "action_type": action_type,
                "profile_id": profile_id,
                "trace_id": trace_id,
                "turn_id": turn_id,
            }
        )
        raise self._exc


async def test_3_2c_fix2_01_locked_family_probing_sends_precautionary() -> None:
    """Case 3.2c-fix2#01: Locked non-self profile in PROBING sends precautionary."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user(store, relationship="daughter", stage=FlowStage.PROBING)
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=2,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="profile_unlock_and_reading",
        profile_already_unlocked=False,
    )
    llm = FakeLlmClient()
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(store, user_id=uid, text=HURRIED_FAMILY_QUESTION)
    await uc.claim_and_process_next()

    assert orders.reserve_hold_calls == []
    assert len(orders.entitlement_calls) == 1
    assert orders.entitlement_calls[0]["profile_id"] == pid
    assert orders.entitlement_calls[0]["action_type"] == "profile_unlock_and_reading"

    state = store.states[uid]
    assert state.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert state.pending_precautionary_json is not None
    assert (
        state.pending_precautionary_json["action_type"] == "profile_unlock_and_reading"
    )
    assert state.pending_precautionary_json["credits_required"] == 2

    interactive_msgs = [m for m in gateway.sent_messages if m.interactive is not None]
    assert len(interactive_msgs) >= 1
    interactive = interactive_msgs[-1].interactive
    assert interactive is not None
    body_text = interactive.get("body_text", "")
    assert "2" in body_text
    assert interactive_msgs[-1].message_type == "interactive"
    assert _find_button_id(gateway, contains="confirm") is not None
    assert _find_button_id(gateway, contains="cancel") is not None


async def test_3_2c_fix2_02_locked_family_confirm_reserves_unlock() -> None:
    """Case 3.2c-fix2#02: Confirming precautionary reserves unlock & reading."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user(store, relationship="daughter", stage=FlowStage.PROBING)
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=2,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="profile_unlock_and_reading",
        profile_already_unlocked=False,
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = _paid_llm_responses()
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(store, user_id=uid, text=HURRIED_FAMILY_QUESTION)
    await uc.claim_and_process_next()
    confirm_id = _find_button_id(gateway, contains="confirm")
    assert confirm_id is not None

    _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm",
        interactive_reply={"id": confirm_id, "title": "Confirm"},
    )
    await uc.claim_and_process_next()

    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "profile_unlock_and_reading"
    assert orders.reserve_hold_calls[0]["profile_id"] == pid
    assert any(c.action == "commit" for c in orders.calls)
    assert store.states[uid].stage == FlowStage.POST_OVERVIEW
    assert store.states[uid].pending_precautionary_json is None


async def test_3_2c_fix2_03_unlocked_family_probing_uses_deep_question() -> None:
    """Case 3.2c-fix2#03: Unlocked spouse profile in PROBING uses deep_question."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user(
        store,
        relationship="spouse",
        display_name="Priya Sharma",
        stage=FlowStage.PROBING,
    )
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
        profile_already_unlocked=True,
    )
    llm = FakeLlmClient()
    llm.responses_by_task_type["paid_reading"] = _paid_llm_responses()
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(store, user_id=uid, text=HURRIED_FAMILY_QUESTION)
    await uc.claim_and_process_next()

    assert orders.reserve_hold_calls == []
    state = store.states[uid]
    assert state.stage == FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert state.pending_precautionary_json is not None
    assert state.pending_precautionary_json["action_type"] == "deep_question"
    assert state.pending_precautionary_json["credits_required"] == 1

    confirm_id = _find_button_id(gateway, contains="confirm")
    assert confirm_id is not None
    _enqueue_turn(
        store,
        user_id=uid,
        text="Confirm",
        interactive_reply={"id": confirm_id, "title": "Confirm"},
    )
    await uc.claim_and_process_next()

    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "deep_question"
    assert orders.reserve_hold_calls[0]["profile_id"] == pid
    assert any(c.action == "commit" for c in orders.calls)


async def test_3_2c_fix2_04_locked_family_insufficient_credits_paywall() -> None:
    """Case 3.2c-fix2#04: Insufficient credits in PROBING routes to paywall, 0 hold."""
    store = InMemoryBrainStore()
    uid, pid = _seed_user(store, relationship="daughter", stage=FlowStage.PROBING)
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=False,
        credits_required=2,
        available_credits=0,
        held_credits=0,
        shortfall_credits=2,
        resolved_action_type="profile_unlock_and_reading",
        profile_already_unlocked=False,
    )
    llm = FakeLlmClient()
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(store, user_id=uid, text=HURRIED_FAMILY_QUESTION)
    await uc.claim_and_process_next()

    assert orders.reserve_hold_calls == []
    assert len(orders.entitlement_calls) == 1
    assert orders.entitlement_calls[0]["profile_id"] == pid
    assert store.states[uid].stage != FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert len(gateway.sent_messages) >= 1


async def test_3_2c_fix2_05_locked_family_profile_cancel_clears_state_no_hold() -> None:
    """Case 3.2c-fix2#05: Cancelling precautionary notice clears state, 0 hold."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user(store, relationship="daughter", stage=FlowStage.PROBING)
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=2,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="profile_unlock_and_reading",
        profile_already_unlocked=False,
    )
    llm = FakeLlmClient()
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(store, user_id=uid, text=HURRIED_FAMILY_QUESTION)
    await uc.claim_and_process_next()
    cancel_id = _find_button_id(gateway, contains="cancel")
    assert cancel_id is not None

    _enqueue_turn(
        store,
        user_id=uid,
        text="Cancel",
        interactive_reply={"id": cancel_id, "title": "Cancel"},
    )
    await uc.claim_and_process_next()

    assert orders.reserve_hold_calls == []
    assert store.states[uid].pending_precautionary_json is None
    assert store.states[uid].stage == FlowStage.POST_OVERVIEW
    assert len(gateway.sent_messages) >= 2


async def test_3_2c_fix2_06_self_profile_probing_still_routes_initial_overview() -> (
    None
):
    """Case 3.2c-fix2#06: Regression — self profile keeps direct initial_overview."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user(
        store,
        relationship="self",
        display_name="Aarav Sharma",
        stage=FlowStage.PROBING,
        has_received_free_overview=False,
    )
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    llm = FakeLlmClient()
    llm.responses_by_task_type["free_reading"] = [
        {"status": "Success", "result_text": "Aapka samay ab sudhar raha hai."}
    ]
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"max_free_probes": 2},
    )

    _enqueue_turn(store, user_id=uid, text=HURRIED_FAMILY_QUESTION)
    await uc.claim_and_process_next()

    assert len(orders.reserve_hold_calls) == 1
    assert orders.reserve_hold_calls[0]["action_type"] == "initial_overview"
    assert store.states[uid].has_received_free_overview is True
    assert store.states[uid].stage == FlowStage.POST_OVERVIEW
    assert not any(m.interactive is not None for m in gateway.sent_messages)


async def test_3_2c_fix2_10_hold_expired_heartbeat_and_callback_single_notice() -> None:
    """Case 3.2c-fix2#10: hold_expired abort + timeout_auto_release -> <=1 notice."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user(
        store,
        relationship="self",
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    gateway = FakeMessagingGatewayClient()
    orders = FakeOrdersClient()
    orders.default_entitlement = EntitlementCheckResult(
        eligible=True,
        credits_required=1,
        available_credits=5,
        held_credits=0,
        shortfall_credits=0,
        resolved_action_type="deep_question",
    )
    orders.heartbeat_outcomes = [
        OrdersPermanentError("Hold expired", status_code=404),
        HoldHeartbeatResult(status="Expired", hold_id="hld_fake_1"),
    ]

    async def _slow_paid_reading(_call: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0.15)
        return {"status": "Success", "result_text": "Reading text"}

    llm = FakeLlmClient()
    llm.response_handler = _slow_paid_reading
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        config_overrides={"hold_heartbeat_interval_sec": 0.02},
    )

    # Start reading directly via ReadingOrchestrator
    await uc.reading_orchestrator.start_post_payment_reading(
        user_id=uid,
        question="Meri naukri kab lagegi?",
        job_id=generate_id("djob_"),
        pre_payment_confirmed=True,
    )
    # Heartbeat detected expired hold -> release_hold should NOT be called
    assert not any(c.action == "release" for c in orders.calls)

    # Subsequent timeout_auto_release callback from orders-payments
    cb_uc = CreditsReleasedUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
    )
    await cb_uc.execute(
        CreditsReleasedCommand(
            event_id=generate_id("evt_"),
            user_id=uid,
            credits_released=1,
            new_available_balance=5,
            release_reason="timeout_auto_release",
            hold_id="hld_fake_1",
            trace_id=generate_id("trc_"),
        )
    )

    release_or_expiry_msgs = [
        m
        for m in gateway.sent_messages
        if m.text
        and any(
            kw in m.text.lower()
            for kw in ("credit", "credits", "release", "kate", "wapas")
        )
    ]
    assert len(release_or_expiry_msgs) <= 1, (
        f"Expected at most 1 expiry/release notice, got {len(release_or_expiry_msgs)}: "
        f"{[m.text for m in release_or_expiry_msgs]}"
    )


async def test_3_2c_fix2_11_post_payment_entitlement_failure_safe() -> None:
    """Case 3.2c-fix2#11: Entitlement error never sends misleading 1-credit prompt."""
    store = InMemoryBrainStore()
    uid, _ = _seed_user(
        store,
        relationship="daughter",
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
    )
    gateway = FakeMessagingGatewayClient()
    orders = _FailingEntitlementOrdersClient(
        OrdersTransientError("orders-payments unavailable")
    )
    alerts = FakeAlertSink()
    llm = FakeLlmClient()
    uc = _build_uc(
        store,
        gateway=gateway,
        orders=orders,
        llm=llm,
        alerts=alerts,
    )

    await uc.reading_orchestrator.start_post_payment_reading(
        user_id=uid,
        question="Riya ki padhai kaisi rahegi?",
        job_id=generate_id("djob_"),
        pre_payment_confirmed=False,
    )

    assert orders.reserve_hold_calls == []
    state = store.states[uid]
    assert state.stage != FlowStage.AWAITING_PRECAUTIONARY_CONFIRM
    assert state.pending_precautionary_json is None
    assert len(alerts.emitted) >= 1
    assert len(gateway.sent_messages) >= 1
    for msg in gateway.sent_messages:
        assert msg.interactive is None
