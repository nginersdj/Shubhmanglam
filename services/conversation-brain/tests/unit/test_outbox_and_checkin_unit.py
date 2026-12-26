"""Unit tests for CrisisCheckInUseCase (3.1a#6) & OutboxUseCase (3.1a#9)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    FakeOrdersClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.crisis_checkin_use_case import CrisisCheckInUseCase
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.domain.entities import (
    CrisisCheckInJob,
    HoldSettlementOutboxItem,
    UserAccount,
)
from conversation_brain.domain.errors import OrdersPermanentError, OrdersTransientError
from conversation_brain.domain.state_machine import (
    CrisisJobStatus,
    OutboxAction,
    OutboxStatus,
)
from conversation_brain.ports.clients import ReachabilityResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id


async def test_3_1a_6_crisis_checkin_reachability_and_optout_gating() -> None:
    """Case 3.1a#6: 30m check-in sends only when reachable & not opted out."""
    now = datetime(2026, 12, 26, 13, 0, tzinfo=UTC)
    store = InMemoryBrainStore()
    gateway = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    config_store = RuntimeConfigStore(
        InMemoryConfigRepository(DEFAULT_RUNTIME_CONFIG),
        defaults=DEFAULT_RUNTIME_CONFIG,
    )

    # (a) Window Open & is_opted_out=False -> sent
    u_a = generate_id("usr_")
    j_a = generate_id("job_")
    store.users[u_a] = UserAccount(
        user_id=u_a,
        channel="whatsapp",
        channel_user_id="919000000001",
        is_opted_out=False,
    )
    store.crisis_jobs[j_a] = CrisisCheckInJob(
        job_id=j_a,
        user_id=u_a,
        turn_id=generate_id("trn_"),
        channel="whatsapp",
        channel_user_id="919000000001",
        run_at=now - timedelta(seconds=10),
    )
    gateway.reachability_by_user[("whatsapp", "919000000001")] = ReachabilityResult(
        reachable=True,
        reason="Window Open",
    )

    # (b) Window Closed -> skipped_unreachable
    u_b = generate_id("usr_")
    j_b = generate_id("job_")
    store.users[u_b] = UserAccount(
        user_id=u_b,
        channel="whatsapp",
        channel_user_id="919000000002",
        is_opted_out=False,
    )
    store.crisis_jobs[j_b] = CrisisCheckInJob(
        job_id=j_b,
        user_id=u_b,
        turn_id=generate_id("trn_"),
        channel="whatsapp",
        channel_user_id="919000000002",
        run_at=now - timedelta(seconds=10),
    )
    gateway.reachability_by_user[("whatsapp", "919000000002")] = ReachabilityResult(
        reachable=False,
        reason="Window Closed",
    )

    # (c) Window Open & is_opted_out=True -> skipped_unreachable
    u_c = generate_id("usr_")
    j_c = generate_id("job_")
    store.users[u_c] = UserAccount(
        user_id=u_c,
        channel="whatsapp",
        channel_user_id="919000000003",
        is_opted_out=True,
    )
    store.crisis_jobs[j_c] = CrisisCheckInJob(
        job_id=j_c,
        user_id=u_c,
        turn_id=generate_id("trn_"),
        channel="whatsapp",
        channel_user_id="919000000003",
        run_at=now - timedelta(seconds=10),
    )
    gateway.reachability_by_user[("whatsapp", "919000000003")] = ReachabilityResult(
        reachable=True,
        reason="Window Open",
    )

    # (d) check_reachability raises network error -> skipped_unreachable without crash
    u_d = generate_id("usr_")
    j_d = generate_id("job_")
    store.users[u_d] = UserAccount(
        user_id=u_d,
        channel="whatsapp",
        channel_user_id="919000000004",
        is_opted_out=False,
    )
    store.crisis_jobs[j_d] = CrisisCheckInJob(
        job_id=j_d,
        user_id=u_d,
        turn_id=generate_id("trn_"),
        channel="whatsapp",
        channel_user_id="919000000004",
        run_at=now - timedelta(seconds=10),
    )
    gateway.reachability_errors[("whatsapp", "919000000004")] = ConnectionError(
        "gateway unreachable"
    )

    uc = CrisisCheckInUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gateway,
        alert_sink=alerts,
        config_store=config_store,
        clock=lambda: now,
    )
    batch = await uc.process_due_jobs(limit=20)

    assert batch.processed == 4
    assert batch.sent == 1
    assert batch.skipped_unreachable == 3

    assert store.crisis_jobs[j_a].status == CrisisJobStatus.SENT
    assert store.crisis_jobs[j_a].completed_at == now
    assert store.crisis_jobs[j_b].status == CrisisJobStatus.SKIPPED_UNREACHABLE
    assert store.crisis_jobs[j_c].status == CrisisJobStatus.SKIPPED_UNREACHABLE
    assert store.crisis_jobs[j_d].status == CrisisJobStatus.SKIPPED_UNREACHABLE

    assert len(gateway.sent_messages) == 1
    assert gateway.sent_messages[0].channel_user_id == "919000000001"
    assert gateway.sent_messages[0].message_type == "text"
    assert gateway.sent_messages[0].text


async def test_3_1a_9_hold_settlement_outbox_delivery_backoff_and_dead_letter() -> None:
    """Case 3.1a#9: Outbox 200, backoff on 503/net, dead-letter on 20th & 404/400."""
    current_time = [datetime(2026, 12, 26, 14, 0, tzinfo=UTC)]
    store = InMemoryBrainStore()
    orders = FakeOrdersClient()
    alerts = FakeAlertSink()

    uc = HoldSettlementOutboxUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        orders_client=orders,
        alert_sink=alerts,
        clock=lambda: current_time[0],
    )

    # (a) 200 Success for both release & commit
    obx_rel = generate_id("obx_")
    obx_com = generate_id("obx_")
    store.hold_settlement_outbox[obx_rel] = HoldSettlementOutboxItem(
        id=obx_rel,
        hold_id="hld_rel_ok",
        action=OutboxAction.RELEASE,
        idempotency_key="release:crisis:trn_1",
        reason="safety_turn",
        run_at=current_time[0],
    )
    store.hold_settlement_outbox[obx_com] = HoldSettlementOutboxItem(
        id=obx_com,
        hold_id="hld_com_ok",
        action=OutboxAction.COMMIT,
        idempotency_key="commit:trn_2",
        run_at=current_time[0],
    )
    res_a = await uc.process_due_items()
    assert res_a.delivered == 2
    assert store.hold_settlement_outbox[obx_rel].status == OutboxStatus.DELIVERED
    assert store.hold_settlement_outbox[obx_com].status == OutboxStatus.DELIVERED
    assert any(
        c.action == "release"
        and c.hold_id == "hld_rel_ok"
        and c.idempotency_key == "release:crisis:trn_1"
        and c.reason == "safety_turn"
        for c in orders.calls
    )
    assert any(
        c.action == "commit"
        and c.hold_id == "hld_com_ok"
        and c.idempotency_key == "commit:trn_2"
        for c in orders.calls
    )

    # (b) Transient 503/network error -> exponential backoff 5s, 10s, 20s, capped 300s
    obx_retry = generate_id("obx_")
    store.hold_settlement_outbox[obx_retry] = HoldSettlementOutboxItem(
        id=obx_retry,
        hold_id="hld_transient",
        action=OutboxAction.RELEASE,
        idempotency_key="release:crisis:trn_3",
        reason="safety_turn",
        run_at=current_time[0],
    )
    orders.set_outcomes(
        "hld_transient",
        [OrdersTransientError("503 unavailable") for _ in range(25)],
    )

    expected_delays = [5, 10, 20, 40, 80, 160, 300, 300]
    for idx, delay in enumerate(expected_delays, start=1):
        await uc.process_due_items()
        item = store.hold_settlement_outbox[obx_retry]
        assert item.status == OutboxStatus.PENDING
        assert item.attempts == idx
        assert item.run_at == current_time[0] + timedelta(seconds=delay)
        current_time[0] = item.run_at

    # (c) Advance through 20th consecutive transient failure -> dead_letter + critical
    for _ in range(20 - len(expected_delays)):
        await uc.process_due_items()
        item = store.hold_settlement_outbox[obx_retry]
        if item.run_at is not None and item.run_at > current_time[0]:
            current_time[0] = item.run_at

    item_final = store.hold_settlement_outbox[obx_retry]
    assert item_final.attempts == 20
    assert item_final.status == OutboxStatus.DEAD_LETTER
    assert any(a.severity == "critical" for a in alerts.emitted)

    # (d) HTTP 404 and 400 -> immediate dead_letter on attempt 1 + critical alert
    alerts_before = len(alerts.emitted)
    for code, hold_id in ((404, "hld_404"), (400, "hld_400")):
        obx_perm = generate_id("obx_")
        store.hold_settlement_outbox[obx_perm] = HoldSettlementOutboxItem(
            id=obx_perm,
            hold_id=hold_id,
            action=OutboxAction.RELEASE,
            idempotency_key=f"release:crisis:{hold_id}",
            reason="safety_turn",
            run_at=current_time[0],
        )
        orders.set_outcomes(
            hold_id,
            [OrdersPermanentError(f"HTTP {code}", status_code=code)],
        )
        await uc.process_due_items()
        perm_item = store.hold_settlement_outbox[obx_perm]
        assert perm_item.attempts == 1
        assert perm_item.status == OutboxStatus.DEAD_LETTER

    new_alerts = alerts.emitted[alerts_before:]
    assert len(new_alerts) >= 2
    assert all(a.severity == "critical" for a in new_alerts)
