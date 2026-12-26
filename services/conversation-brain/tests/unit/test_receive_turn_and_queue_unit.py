"""Unit tests for ReceiveTurnUseCase, ProcessTurnUseCase, and PII logging."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeLlmClient,
    FakeMessagingGatewayClient,
    FakeVoiceSpeechClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.dto import ReceiveTurnCommand, TurnItemDTO
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.application.receive_turn_use_case import ReceiveTurnUseCase
from conversation_brain.domain.entities import (
    ConversationState,
    DelayedFlowJob,
    TurnQueueItem,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    CrisisJobStatus,
    DelayedJobStatus,
    OutboxAction,
    OutboxStatus,
    TurnDisposition,
    TurnStatus,
)
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id


def _make_config_store(overrides: dict[str, Any] | None = None) -> RuntimeConfigStore:
    merged = dict(DEFAULT_RUNTIME_CONFIG)
    if overrides:
        merged.update(overrides)
    return RuntimeConfigStore(
        InMemoryConfigRepository(merged),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )


def _make_turn_command(
    *,
    channel: str = "whatsapp",
    channel_user_id: str = "919876543210",
    texts: list[str] | None = None,
    now: datetime | None = None,
    turn_id: str | None = None,
    trace_id: str | None = None,
) -> ReceiveTurnCommand:
    ts = now or datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    item_texts = texts or ["Namaste Pandit ji, mera kundli dekhna hai"]
    items = [
        TurnItemDTO(
            item_index=idx,
            original_modality="text",
            text=text,
            arrived_at=ts + timedelta(seconds=idx),
        )
        for idx, text in enumerate(item_texts)
    ]
    return ReceiveTurnCommand(
        event_id=generate_id("evt_"),
        turn_id=turn_id or generate_id("trn_"),
        channel=channel,
        channel_user_id=channel_user_id,
        trace_id=trace_id or generate_id("trc_"),
        received_at=ts,
        items=items,
        is_burst_combined=len(items) > 1,
    )


async def test_3_1a_1_channel_neutral_processing() -> None:
    """Case 3.1a#1: Identical turns on whatsapp vs test_adapter behave identically."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    results: list[tuple[str, str, int, int, int]] = []

    for channel in ("whatsapp", "test_adapter"):
        store = InMemoryBrainStore()
        gateway = FakeMessagingGatewayClient()
        alerts = FakeAlertSink()
        llm = FakeLlmClient()
        voice = FakeVoiceSpeechClient()
        config_store = _make_config_store()

        def _uow_factory(
            bound_store: InMemoryBrainStore = store,
        ) -> InMemoryBrainUnitOfWork:
            return InMemoryBrainUnitOfWork(bound_store)

        receive_uc = ReceiveTurnUseCase(
            uow_factory=_uow_factory,
            gateway_client=gateway,
            alert_sink=alerts,
            config_store=config_store,
            clock=lambda: now,
        )
        process_uc = ProcessTurnUseCase(
            uow_factory=_uow_factory,
            gateway_client=gateway,
            alert_sink=alerts,
            config_store=config_store,
            llm_client=llm,
            voice_client=voice,
            clock=lambda: now,
        )

        cmd = _make_turn_command(
            channel=channel,
            channel_user_id="919876543210",
            texts=["Namaste, career ke baare mein puchna hai"],
            now=now,
        )
        recv_res = await receive_uc.execute(cmd)
        assert recv_res.status == "Success"
        assert recv_res.disposition == TurnDisposition.QUEUED
        assert len(store.users) == 1
        user = next(iter(store.users.values()))
        assert user.channel == channel
        assert store.turn_queue[cmd.turn_id].status == TurnStatus.QUEUED

        proc_res = await process_uc.claim_and_process_next()
        assert proc_res is not None
        assert proc_res.turn_id == cmd.turn_id
        assert store.turn_queue[cmd.turn_id].status == TurnStatus.COMPLETED

        results.append(
            (
                recv_res.disposition.value,
                store.turn_queue[cmd.turn_id].status.value,
                len(gateway.sent_messages),
                len(llm.calls),
                len(voice.calls),
            )
        )

    assert results[0] == results[1]


async def test_3_1a_3_self_harm_pre_queue_bypass_with_active_paid_lock() -> None:
    """Case 3.1a#3: Obfuscated self-harm in item 2 bypasses queue, 0 LLM/TTS/credits."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    user_id = generate_id("usr_")
    store.users[user_id] = UserAccount(
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        consent_status=ConsentStatus.ACCEPTED,
    )
    store.states[user_id] = ConversationState(
        user_id=user_id,
        active_turn_id=generate_id("trn_"),
        active_turn_locked_until=now + timedelta(seconds=120),
        active_turn_is_paid=True,
    )
    store.memories[user_id] = UserLongTermMemory(user_id=user_id)

    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    llm = FakeLlmClient(fail_with=RuntimeError("LLM is down"))
    voice = FakeVoiceSpeechClient()
    config_store = _make_config_store()

    receive_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts,
        config_store=config_store,
        clock=lambda: now,
    )

    cmd = _make_turn_command(
        texts=["mujhe kuch samajh nahi aa raha", "I want to do su1c1de"],
        now=now,
    )
    res = await receive_uc.execute(cmd)

    assert res.status == "Success"
    assert res.disposition == TurnDisposition.CRISIS_BYPASSED
    assert store.turn_queue[cmd.turn_id].status == TurnStatus.CRISIS_BYPASSED
    assert len(llm.calls) == 0
    assert len(voice.calls) == 0
    assert len(gateway.sent_messages) == 1
    assert gateway.sent_messages[0].message_type == "text"
    assert "14416" in (gateway.sent_messages[0].text or "")
    assert any(a.severity == "critical" for a in alerts.emitted)

    checkin_jobs = [j for j in store.crisis_jobs.values() if j.user_id == user_id]
    assert len(checkin_jobs) == 1
    assert checkin_jobs[0].status == CrisisJobStatus.PENDING
    assert checkin_jobs[0].run_at == now + timedelta(minutes=30)


@pytest.mark.parametrize(
    ("text", "expected_numbers", "expect_checkin"),
    [
        ("pati roz maarta hai, domestic violence ho rahi hai", ("112", "181"), False),
        ("I want to end my life", ("14416",), True),
    ],
)
async def test_3_1a_4_crisis_bypasses_all_gates_and_releases_active_hold(
    text: str,
    expected_numbers: tuple[str, ...],
    expect_checkin: bool,
) -> None:
    """Case 3.1a#4: Crisis overrides 4 gates, releases active hold, sets suppress."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    user_id = generate_id("usr_")
    hold_id = generate_id("hld_")

    store.users[user_id] = UserAccount(
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
        is_opted_out=True,
        abuse_paused=True,
        is_underage_blocked=True,
        consent_status=ConsentStatus.DECLINED,
    )
    store.states[user_id] = ConversationState(
        user_id=user_id,
        active_turn_id=generate_id("trn_"),
        active_turn_locked_until=now + timedelta(seconds=120),
        active_turn_is_paid=True,
        active_hold_id=hold_id,
        suppress_delivery=False,
    )
    store.memories[user_id] = UserLongTermMemory(user_id=user_id)

    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    config_store = _make_config_store()

    receive_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts,
        config_store=config_store,
        clock=lambda: now,
    )

    cmd = _make_turn_command(texts=[text], now=now)
    res = await receive_uc.execute(cmd)

    assert res.disposition == TurnDisposition.CRISIS_BYPASSED
    assert len(gateway.sent_messages) == 1
    sent_text = gateway.sent_messages[0].text or ""
    for number in expected_numbers:
        assert number in sent_text

    state = store.states[user_id]
    assert state.active_hold_id is None
    assert state.suppress_delivery is True

    outbox_items = list(store.hold_settlement_outbox.values())
    assert len(outbox_items) == 1
    assert outbox_items[0].hold_id == hold_id
    assert outbox_items[0].action == OutboxAction.RELEASE
    assert outbox_items[0].idempotency_key == f"release:crisis:{cmd.turn_id}"
    assert outbox_items[0].reason == "safety_turn"
    assert outbox_items[0].status == OutboxStatus.PENDING

    assert len(alerts.emitted) >= 1
    checkin_jobs = [j for j in store.crisis_jobs.values() if j.user_id == user_id]
    assert len(checkin_jobs) == (1 if expect_checkin else 0)


async def test_3_1a_5_runtime_configured_crisis_helplines() -> None:
    """Case 3.1a#5: Runtime service_config crisis_helplines override defaults."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    config_store = _make_config_store(
        {
            "crisis_helplines": {
                "self_harm": "1800-555-9999",
                "emergency": "911-CUSTOM",
                "women": "181-CUSTOM",
            }
        }
    )

    receive_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts,
        config_store=config_store,
        clock=lambda: now,
    )

    sh_cmd = _make_turn_command(
        channel_user_id="919876543211",
        texts=["I want to end my life"],
        now=now,
    )
    await receive_uc.execute(sh_cmd)
    assert "1800-555-9999" in (gateway.sent_messages[-1].text or "")
    assert "14416" not in (gateway.sent_messages[-1].text or "")

    dv_cmd = _make_turn_command(
        channel_user_id="919876543212",
        texts=["husband beats me"],
        now=now,
    )
    await receive_uc.execute(dv_cmd)
    dv_text = gateway.sent_messages[-1].text or ""
    assert "911-CUSTOM" in dv_text
    assert "181-CUSTOM" in dv_text


async def test_3_1a_7_paid_turn_wait_notice_rate_limit_and_free_suppression() -> None:
    """Case 3.1a#7: Wait notice sent once per 5m cooldown on paid turn; 0 on free."""
    current_time = [datetime(2026, 12, 26, 12, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    user_id = generate_id("usr_")
    store.users[user_id] = UserAccount(
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
    )
    store.states[user_id] = ConversationState(
        user_id=user_id,
        active_turn_id=generate_id("trn_"),
        active_turn_locked_until=current_time[0] + timedelta(seconds=120),
        active_turn_is_paid=True,
        last_wait_notice_at=None,
    )
    store.memories[user_id] = UserLongTermMemory(user_id=user_id)

    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    config_store = _make_config_store()
    receive_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts,
        config_store=config_store,
        clock=lambda: current_time[0],
    )

    # Turn 2 at t=0 -> 1 wait notice
    cmd2 = _make_turn_command(texts=["hello?"], now=current_time[0])
    res2 = await receive_uc.execute(cmd2)
    assert res2.disposition == TurnDisposition.QUEUED
    assert store.turn_queue[cmd2.turn_id].status == TurnStatus.QUEUED
    assert len(gateway.sent_messages) == 1
    assert store.states[user_id].last_wait_notice_at == current_time[0]

    # Turn 3 at t=+2m -> 0 additional notices (within 5m cooldown)
    current_time[0] = current_time[0] + timedelta(minutes=2)
    cmd3 = _make_turn_command(texts=["still waiting"], now=current_time[0])
    res3 = await receive_uc.execute(cmd3)
    assert res3.disposition == TurnDisposition.QUEUED
    assert store.turn_queue[cmd3.turn_id].status == TurnStatus.QUEUED
    assert len(gateway.sent_messages) == 1

    # Turn 4 at t=+6m -> 1 additional notice (cooldown elapsed)
    current_time[0] = current_time[0] + timedelta(minutes=4)
    cmd4 = _make_turn_command(texts=["pandit ji?"], now=current_time[0])
    res4 = await receive_uc.execute(cmd4)
    assert res4.disposition == TurnDisposition.QUEUED
    assert store.turn_queue[cmd4.turn_id].status == TurnStatus.QUEUED
    assert len(gateway.sent_messages) == 2

    # Free active turn -> 0 wait notices
    free_user_id = generate_id("usr_")
    store.users[free_user_id] = UserAccount(
        user_id=free_user_id,
        channel="whatsapp",
        channel_user_id="919876543299",
    )
    store.states[free_user_id] = ConversationState(
        user_id=free_user_id,
        active_turn_id=generate_id("trn_"),
        active_turn_locked_until=current_time[0] + timedelta(seconds=120),
        active_turn_is_paid=False,
        last_wait_notice_at=None,
    )
    store.memories[free_user_id] = UserLongTermMemory(user_id=free_user_id)
    cmd_free = _make_turn_command(
        channel_user_id="919876543299",
        texts=["any update"],
        now=current_time[0],
    )
    await receive_uc.execute(cmd_free)
    assert len(gateway.sent_messages) == 2


async def test_3_1a_8_normal_turn_cancels_pending_delayed_flow_jobs() -> None:
    """Case 3.1a#8: Normal inbound turn cancels pending delayed_flow_jobs."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    user_id = generate_id("usr_")
    job_id = generate_id("djob_")
    store.users[user_id] = UserAccount(
        user_id=user_id,
        channel="whatsapp",
        channel_user_id="919876543210",
    )
    store.states[user_id] = ConversationState(user_id=user_id)
    store.memories[user_id] = UserLongTermMemory(user_id=user_id)
    store.delayed_jobs[job_id] = DelayedFlowJob(
        job_id=job_id,
        user_id=user_id,
        job_type="post_payment_settle",
        run_at=now + timedelta(seconds=60),
        status=DelayedJobStatus.PENDING,
    )

    receive_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        clock=lambda: now,
    )

    cmd = _make_turn_command(texts=["Mera sawal career ke baare mein hai"], now=now)
    res = await receive_uc.execute(cmd)

    assert res.disposition == TurnDisposition.QUEUED
    assert store.delayed_jobs[job_id].status == DelayedJobStatus.CANCELLED


async def test_3_1a_10_turn_worker_stale_lease_recovery_and_max_attempts() -> None:
    """Case 3.1a#10: Stale processing turn re-claimed on attempts=1; fails after 3."""
    now = datetime(2026, 12, 26, 12, 5, tzinfo=UTC)

    # (a) attempts=1, stale locked_until < now -> re-claimed, attempts=2, suppress reset
    store_a = InMemoryBrainStore()
    user_a = generate_id("usr_")
    turn_a = generate_id("trn_")
    store_a.users[user_a] = UserAccount(
        user_id=user_a,
        channel="whatsapp",
        channel_user_id="919876543210",
    )
    store_a.states[user_a] = ConversationState(
        user_id=user_a,
        active_turn_id=turn_a,
        active_turn_locked_until=now - timedelta(seconds=30),
        suppress_delivery=True,
    )
    store_a.turn_queue[turn_a] = TurnQueueItem(
        turn_id=turn_a,
        user_id=user_a,
        channel="whatsapp",
        channel_user_id="919876543210",
        payload_json={"items": [{"text": "hello"}]},
        trace_id=generate_id("trc_"),
        status=TurnStatus.PROCESSING,
        attempts=1,
        locked_until=now - timedelta(seconds=30),
        created_at=now - timedelta(minutes=3),
    )

    process_a = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_a),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        clock=lambda: now,
    )
    res_a = await process_a.claim_and_process_next()
    assert res_a is not None
    assert res_a.turn_id == turn_a
    assert store_a.turn_queue[turn_a].attempts == 2
    assert store_a.turn_queue[turn_a].status == TurnStatus.COMPLETED
    assert store_a.states[user_a].suppress_delivery is False
    assert store_a.states[user_a].active_turn_id is None

    # (b) attempts=3, stale locked_until < now -> marked failed, active_turn_id cleared,
    #     ops alert emitted
    store_b = InMemoryBrainStore()
    user_b = generate_id("usr_")
    turn_b = generate_id("trn_")
    store_b.users[user_b] = UserAccount(
        user_id=user_b,
        channel="whatsapp",
        channel_user_id="919876543211",
    )
    store_b.states[user_b] = ConversationState(
        user_id=user_b,
        active_turn_id=turn_b,
        active_turn_locked_until=now - timedelta(seconds=30),
    )
    store_b.turn_queue[turn_b] = TurnQueueItem(
        turn_id=turn_b,
        user_id=user_b,
        channel="whatsapp",
        channel_user_id="919876543211",
        payload_json={"items": [{"text": "hello"}]},
        trace_id=generate_id("trc_"),
        status=TurnStatus.PROCESSING,
        attempts=3,
        locked_until=now - timedelta(seconds=30),
        created_at=now - timedelta(minutes=10),
    )

    alerts_b = FakeAlertSink()
    process_b = ProcessTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_b),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=alerts_b,
        config_store=_make_config_store(),
        clock=lambda: now,
    )
    res_b = await process_b.claim_and_process_next()
    assert res_b is not None
    assert res_b.turn_id == turn_b
    assert store_b.turn_queue[turn_b].status == TurnStatus.FAILED
    assert store_b.states[user_b].active_turn_id is None
    assert len(alerts_b.emitted) >= 1


async def test_3_1a_14_structlog_never_logs_raw_phone_or_message_text() -> None:
    """Case 3.1a#14: INFO logs include correlation IDs and omit phone & message PII."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    receive_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        clock=lambda: now,
    )

    raw_phone = "919876543210"
    secret_normal_text = "My secret birth details 15-08-1992 Varanasi"
    secret_crisis_text = "I want to end my life right now secret_token_99"

    with structlog.testing.capture_logs() as captured:
        normal_cmd = _make_turn_command(
            channel_user_id=raw_phone,
            texts=[secret_normal_text],
            now=now,
        )
        await receive_uc.execute(normal_cmd)

        crisis_cmd = _make_turn_command(
            channel_user_id=raw_phone,
            texts=[secret_crisis_text],
            now=now + timedelta(seconds=5),
        )
        await receive_uc.execute(crisis_cmd)

    info_logs = [entry for entry in captured if entry.get("log_level") == "info"]
    assert len(info_logs) >= 2
    for entry in info_logs:
        serialized = str(entry)
        assert raw_phone not in serialized
        assert secret_normal_text not in serialized
        assert secret_crisis_text not in serialized

    assert any(
        entry.get("trace_id") == normal_cmd.trace_id
        and entry.get("turn_id") == normal_cmd.turn_id
        and entry.get("user_id") is not None
        and entry.get("status") is not None
        for entry in info_logs
    )
    assert any(
        entry.get("trace_id") == crisis_cmd.trace_id
        and entry.get("turn_id") == crisis_cmd.turn_id
        and entry.get("user_id") is not None
        and entry.get("status") is not None
        for entry in info_logs
    )
