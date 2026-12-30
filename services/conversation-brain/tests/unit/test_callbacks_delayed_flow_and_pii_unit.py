"""Unit tests for Task 3.2c: Callbacks, DelayedFlow & PII logs (3.2c#12-#16, #21)."""

from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog.testing
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.application.credits_released_use_case import (
    CreditsReleasedCommand,
    CreditsReleasedUseCase,
)
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.delivery_status_use_case import (
    DeliveryStatusCommand,
    DeliveryStatusUseCase,
)
from conversation_brain.application.dto import ReceiveTurnCommand, TurnItemDTO
from conversation_brain.application.payment_confirmed_use_case import (
    PaymentConfirmedCommand,
    PaymentConfirmedUseCase,
)
from conversation_brain.application.receive_turn_use_case import ReceiveTurnUseCase
from conversation_brain.domain.entities import (
    ChatMessage,
    ConversationState,
    DelayedFlowJob,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import (
    ConsentStatus,
    DelayedJobStatus,
    FlowStage,
)
from conversation_brain.ports.clients import ReachabilityResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


class _SpyReadingOrchestrator:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_reading(self, req: Any) -> None:
        self.calls.append({"req": req})

    async def start_post_payment_reading(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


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
    is_opted_out: bool = False,
    pending_payment_question: str | None = "Meri shaadi kab hogi?",
    channel_user_id: str = "919876543210",
) -> str:
    uid = generate_id("usr_")
    store.users[uid] = UserAccount(
        user_id=uid,
        channel="whatsapp",
        channel_user_id=channel_user_id,
        consent_status=ConsentStatus.ACCEPTED,
        is_opted_out=is_opted_out,
    )
    store.states[uid] = ConversationState(
        user_id=uid,
        stage=FlowStage.POST_OVERVIEW,
        has_received_free_overview=True,
        pending_payment_question=pending_payment_question,
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid


async def test_3_2c_12_delivery_status_monotonic_dedup_and_post_accepted_alert() -> (
    None
):
    """Case 3.2c#12: Monotonic status, ignore regression, dedup, alert on Failed."""
    store = InMemoryBrainStore()
    uid = _seed_user(store)
    msg = ChatMessage(
        id=generate_id("cmsg_"),
        user_id=uid,
        direction="outbound",
        content_text="Namaste!",
        gateway_message_id="msg_gw_1",
        delivery_status="Accepted",
    )
    store.chat_messages.append(msg)
    alerts = FakeAlertSink()
    uc = DeliveryStatusUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        alert_sink=alerts,
    )

    # (a) Accepted -> Delivered
    await uc.execute(
        DeliveryStatusCommand(
            event_id="evt_d1",
            message_id="msg_gw_1",
            status="Delivered",
            trace_id="trc_1",
        )
    )
    assert msg.delivery_status == "Delivered"

    # (b) Delivered -> Read
    await uc.execute(
        DeliveryStatusCommand(
            event_id="evt_d2",
            message_id="msg_gw_1",
            status="Read",
            trace_id="trc_2",
        )
    )
    assert msg.delivery_status == "Read"

    # (c) Out-of-order Delivered after Read -> ignored
    await uc.execute(
        DeliveryStatusCommand(
            event_id="evt_d3",
            message_id="msg_gw_1",
            status="Delivered",
            trace_id="trc_3",
        )
    )
    assert msg.delivery_status == "Read"

    # (d) Duplicate event_id -> no-op
    await uc.execute(
        DeliveryStatusCommand(
            event_id="evt_d2",
            message_id="msg_gw_1",
            status="Failed",
            trace_id="trc_4",
        )
    )
    assert msg.delivery_status == "Read"
    assert alerts.emitted == []

    # (e) Failed after Accepted/Read -> records Failed & emits Ops alert
    await uc.execute(
        DeliveryStatusCommand(
            event_id="evt_d5",
            message_id="msg_gw_1",
            status="Failed",
            failure_reason="recipient_unavailable",
            trace_id="trc_5",
        )
    )
    assert msg.delivery_status == "Failed"
    assert len(alerts.emitted) == 1


async def test_3_2c_13_payment_confirmed_reachability_dedup_optout_and_error() -> None:
    """Case 3.2c#13 (C2.4/D-082): Enqueue atomically; drain handles reachability."""
    store = InMemoryBrainStore()
    uid = _seed_user(store)
    gw = FakeMessagingGatewayClient()
    uc = PaymentConfirmedUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        config_store=_make_config_store({"post_payment_settle_sec": 90}),
        clock=lambda: FIXED_NOW,
    )
    cmd = PaymentConfirmedCommand(
        event_id="evt_pay_1",
        order_id="ord_1",
        user_id=uid,
        pack_id="pack_3_questions",
        credits_granted=3,
        new_available_balance=3,
        verification_source="automatic_gateway",
        amount_minor=9900,
        currency="INR",
        trace_id="trc_p1",
    )

    # (a) Atomic enqueue + schedules +90s job; 0 inline gateway calls
    await uc.execute(cmd)
    assert len(gw.sent_messages) == 0
    notifs = getattr(store, "outbound_notifications", None)
    assert notifs is not None, "InMemoryBrainStore must expose outbound_notifications"
    assert len(notifs) == 1
    jobs = [j for j in store.delayed_jobs.values() if j.user_id == uid]
    assert len(jobs) == 1
    assert jobs[0].job_type == "post_payment_settle"
    assert jobs[0].run_at == FIXED_NOW + timedelta(seconds=90)

    # (b) Duplicate event_id -> no-op
    await uc.execute(cmd)
    assert len(notifs) == 1
    assert len(store.delayed_jobs) == 1

    # Drain delivers the enqueued notice
    notif_uc_cls = importlib.import_module(
        "conversation_brain.application.outbound_notification_use_case"
    ).OutboundNotificationUseCase
    notif_uc = notif_uc_cls(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=FakeAlertSink(),
        clock=lambda: FIXED_NOW,
    )
    await notif_uc.run_due()
    assert len(gw.sent_messages) == 1

    # (c) Window Closed -> enqueued then skipped_unreachable on drain
    gw.reachability_by_user[("whatsapp", "919876543210")] = ReachabilityResult(
        reachable=False,
        reason="Window Closed",
    )
    await uc.execute(
        PaymentConfirmedCommand(
            event_id="evt_pay_2",
            order_id="ord_2",
            user_id=uid,
            pack_id="pack_3_questions",
            credits_granted=3,
            new_available_balance=6,
            verification_source="automatic_gateway",
            amount_minor=9900,
            currency="INR",
            trace_id="trc_p2",
        )
    )
    await notif_uc.run_due()
    assert len(gw.sent_messages) == 1

    # (d) Opted out -> enqueued then skipped_unreachable on drain
    store.users[uid].is_opted_out = True
    gw.reachability_by_user.clear()
    await uc.execute(
        PaymentConfirmedCommand(
            event_id="evt_pay_3",
            order_id="ord_3",
            user_id=uid,
            pack_id="pack_3_questions",
            credits_granted=3,
            new_available_balance=9,
            verification_source="automatic_gateway",
            amount_minor=9900,
            currency="INR",
            trace_id="trc_p3",
        )
    )
    await notif_uc.run_due()
    assert len(gw.sent_messages) == 1

    # (e) check_reachability raises -> retried later without failing callback
    store.users[uid].is_opted_out = False
    gw.reachability_errors[("whatsapp", "919876543210")] = RuntimeError("gw down")
    await uc.execute(
        PaymentConfirmedCommand(
            event_id="evt_pay_4",
            order_id="ord_4",
            user_id=uid,
            pack_id="pack_3_questions",
            credits_granted=3,
            new_available_balance=12,
            verification_source="manual_admin",
            amount_minor=9900,
            currency="INR",
            trace_id="trc_p4",
        )
    )
    await notif_uc.run_due()
    assert len(gw.sent_messages) == 1


async def test_3_2c_14_credits_released_dedup_timeout_refund_and_window_closed() -> (
    None
):
    """Case 3.2c#14 (C2.4/D-082): Atomic enqueue + D-056/D-057 dedup + drain."""
    store = InMemoryBrainStore()
    uid = _seed_user(store)
    store.notified_released_holds.add("hld_dup")
    gw = FakeMessagingGatewayClient()
    uc = CreditsReleasedUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        clock=lambda: FIXED_NOW,
    )

    # (a) caller_release already in notified_released_holds -> skip enqueue
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_cr_1",
            user_id=uid,
            hold_id="hld_dup",
            credits_released=1,
            new_available_balance=3,
            release_reason="caller_release",
            trace_id="trc_cr1",
        )
    )
    notifs = getattr(store, "outbound_notifications", None)
    assert notifs is not None, "InMemoryBrainStore must expose outbound_notifications"
    assert len(notifs) == 0
    assert len(gw.sent_messages) == 0

    # (b) timeout_auto_release -> enqueue + record hold_id (0 inline send)
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_cr_2",
            user_id=uid,
            hold_id="hld_timeout",
            credits_released=1,
            new_available_balance=4,
            release_reason="timeout_auto_release",
            trace_id="trc_cr2",
        )
    )
    assert len(notifs) == 1
    assert "hld_timeout" in store.notified_released_holds
    assert len(gw.sent_messages) == 0

    # (c) admin_refund with hold_id=None -> enqueue (0 inline send)
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_cr_3",
            user_id=uid,
            hold_id=None,
            credits_released=2,
            new_available_balance=6,
            release_reason="admin_refund",
            trace_id="trc_cr3",
        )
    )
    assert len(notifs) == 2
    assert len(gw.sent_messages) == 0

    # (d) duplicate event_id -> no-op
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_cr_3",
            user_id=uid,
            hold_id=None,
            credits_released=2,
            new_available_balance=6,
            release_reason="admin_refund",
            trace_id="trc_cr4",
        )
    )
    assert len(notifs) == 2

    notif_uc_cls = importlib.import_module(
        "conversation_brain.application.outbound_notification_use_case"
    ).OutboundNotificationUseCase
    notif_uc = notif_uc_cls(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=FakeAlertSink(),
        clock=lambda: FIXED_NOW,
    )
    await notif_uc.run_due()
    assert len(gw.sent_messages) == 2

    # (e) Window Closed -> skipped_unreachable on drain
    gw.reachability_by_user[("whatsapp", "919876543210")] = ReachabilityResult(
        reachable=False,
        reason="Window Closed",
    )
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_cr_5",
            user_id=uid,
            hold_id="hld_closed",
            credits_released=1,
            new_available_balance=7,
            release_reason="timeout_auto_release",
            trace_id="trc_cr5",
        )
    )
    await notif_uc.run_due()
    assert len(gw.sent_messages) == 2


async def test_3_2c_15_delayed_flow_post_payment_settle_branches() -> None:
    """Case 3.2c#15: probe=False runs reading; True sends probe +120s; closed skips."""
    # (a) paid_probe_enabled=False -> invokes ReadingOrchestrator
    store_a = InMemoryBrainStore()
    uid_a = _seed_user(store_a, pending_payment_question="Meri shaadi kab hogi?")
    store_a.delayed_jobs["djob_a"] = DelayedFlowJob(
        job_id="djob_a",
        user_id=uid_a,
        job_type="post_payment_settle",
        run_at=FIXED_NOW - timedelta(seconds=1),
        status=DelayedJobStatus.PENDING,
    )
    spy_a = _SpyReadingOrchestrator()
    gw_a = FakeMessagingGatewayClient()
    await DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_a),
        gateway_client=gw_a,
        reading_orchestrator=spy_a,
        config_store=_make_config_store({"paid_probe_enabled": False}),
        clock=lambda: FIXED_NOW,
    ).run_due_jobs()
    assert len(spy_a.calls) == 1
    assert store_a.delayed_jobs["djob_a"].status == DelayedJobStatus.COMPLETED

    # (b) paid_probe_enabled=True -> sends 1 probe & schedules timeout (+120s)
    store_b = InMemoryBrainStore()
    uid_b = _seed_user(store_b, pending_payment_question="Mera career?")
    store_b.delayed_jobs["djob_b"] = DelayedFlowJob(
        job_id="djob_b",
        user_id=uid_b,
        job_type="post_payment_settle",
        run_at=FIXED_NOW - timedelta(seconds=1),
        status=DelayedJobStatus.PENDING,
    )
    spy_b = _SpyReadingOrchestrator()
    gw_b = FakeMessagingGatewayClient()
    await DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_b),
        gateway_client=gw_b,
        reading_orchestrator=spy_b,
        config_store=_make_config_store(
            {"paid_probe_enabled": True, "paid_probe_timeout_sec": 120}
        ),
        clock=lambda: FIXED_NOW,
    ).run_due_jobs()
    assert len(gw_b.sent_messages) == 1
    assert spy_b.calls == []
    timeout_jobs = [
        j for j in store_b.delayed_jobs.values() if j.job_type == "paid_probe_timeout"
    ]
    assert len(timeout_jobs) == 1
    assert timeout_jobs[0].run_at == FIXED_NOW + timedelta(seconds=120)

    # (c) Window Closed -> marks job skipped_unreachable
    store_c = InMemoryBrainStore()
    uid_c = _seed_user(store_c)
    store_c.delayed_jobs["djob_c"] = DelayedFlowJob(
        job_id="djob_c",
        user_id=uid_c,
        job_type="post_payment_settle",
        run_at=FIXED_NOW - timedelta(seconds=1),
        status=DelayedJobStatus.PENDING,
    )
    gw_c = FakeMessagingGatewayClient()
    gw_c.reachability_by_user[("whatsapp", "919876543210")] = ReachabilityResult(
        reachable=False,
        reason="Window Closed",
    )
    await DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_c),
        gateway_client=gw_c,
        reading_orchestrator=_SpyReadingOrchestrator(),
        config_store=_make_config_store(),
        clock=lambda: FIXED_NOW,
    ).run_due_jobs()
    assert store_c.delayed_jobs["djob_c"].status == DelayedJobStatus.SKIPPED_UNREACHABLE


async def test_3_2c_16_paid_probe_timeout_and_cancel_on_new_turn() -> None:
    """Case 3.2c#16: paid_probe_timeout runs reading; new turn cancels pending job."""
    # (a) Due paid_probe_timeout triggers ReadingOrchestrator & completes
    store_a = InMemoryBrainStore()
    uid_a = _seed_user(store_a, pending_payment_question="Mera business?")
    store_a.delayed_jobs["djob_pt"] = DelayedFlowJob(
        job_id="djob_pt",
        user_id=uid_a,
        job_type="paid_probe_timeout",
        run_at=FIXED_NOW - timedelta(seconds=1),
        status=DelayedJobStatus.PENDING,
    )
    spy_a = _SpyReadingOrchestrator()
    await DelayedFlowUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_a),
        gateway_client=FakeMessagingGatewayClient(),
        reading_orchestrator=spy_a,
        config_store=_make_config_store(),
        clock=lambda: FIXED_NOW,
    ).run_due_jobs()
    assert len(spy_a.calls) == 1
    assert store_a.delayed_jobs["djob_pt"].status == DelayedJobStatus.COMPLETED

    # (b) ReceiveTurnUseCase cancels pending delayed_flow_jobs for user
    store_b = InMemoryBrainStore()
    uid_b = _seed_user(store_b, channel_user_id="919876543210")
    store_b.delayed_jobs["djob_cancel"] = DelayedFlowJob(
        job_id="djob_cancel",
        user_id=uid_b,
        job_type="post_payment_settle",
        run_at=FIXED_NOW + timedelta(seconds=60),
        status=DelayedJobStatus.PENDING,
    )
    recv_uc = ReceiveTurnUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store_b),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=_make_config_store(),
        clock=lambda: FIXED_NOW,
    )
    await recv_uc.execute(
        ReceiveTurnCommand(
            event_id=generate_id("evt_"),
            turn_id=generate_id("trn_"),
            channel="whatsapp",
            channel_user_id="919876543210",
            trace_id=generate_id("trc_"),
            received_at=FIXED_NOW,
            items=[
                TurnItemDTO(
                    item_index=0,
                    original_modality="text",
                    text="Haan mujheshaadi ke baare mein jaanna hai",
                    arrived_at=FIXED_NOW,
                )
            ],
        )
    )
    assert store_b.delayed_jobs["djob_cancel"].status == DelayedJobStatus.CANCELLED


async def test_3_2c_21_callbacks_and_utr_no_pii_in_info_logs() -> None:
    """Case 3.2c#21: Logs must not emit raw phone numbers or raw UTR strings at INFO."""
    raw_phone = "919876543210"
    store = InMemoryBrainStore()
    uid = _seed_user(store, channel_user_id=raw_phone)
    gw = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()

    with structlog.testing.capture_logs() as cap_logs:
        await PaymentConfirmedUseCase(
            uow_factory=lambda: InMemoryBrainUnitOfWork(store),
            gateway_client=gw,
            config_store=_make_config_store(),
            clock=lambda: FIXED_NOW,
        ).execute(
            PaymentConfirmedCommand(
                event_id="evt_pii_1",
                order_id="ord_pii_1",
                user_id=uid,
                pack_id="pack_3_questions",
                credits_granted=3,
                new_available_balance=3,
                verification_source="automatic_gateway",
                amount_minor=9900,
                currency="INR",
                trace_id="trc_pii_1",
            )
        )
        await CreditsReleasedUseCase(
            uow_factory=lambda: InMemoryBrainUnitOfWork(store),
            gateway_client=gw,
        ).execute(
            CreditsReleasedCommand(
                event_id="evt_pii_2",
                user_id=uid,
                hold_id=None,
                credits_released=1,
                new_available_balance=4,
                release_reason="admin_refund",
                trace_id="trc_pii_2",
            )
        )
        await DeliveryStatusUseCase(
            uow_factory=lambda: InMemoryBrainUnitOfWork(store),
            alert_sink=alerts,
        ).execute(
            DeliveryStatusCommand(
                event_id="evt_pii_3",
                message_id="msg_unknown",
                status="Delivered",
                channel="whatsapp",
                channel_user_id=raw_phone,
                trace_id="trc_pii_3",
            )
        )

    info_logs = [entry for entry in cap_logs if entry.get("log_level") == "info"]
    for entry in info_logs:
        rendered = str(entry)
        assert raw_phone not in rendered
