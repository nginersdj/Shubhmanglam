"""Unit tests for C2.4: InboundEvent intake, outbound_notifications & worker_main.

Covers approved cases:
- C2.4#1: "ntf_" ID prefix in libs/shared
- C2.4#2: InboundEvent deserialization & zero FastAPI/HTTP imports in domain/application
- C2.4#4: PaymentConfirmedUseCase atomic enqueue (0 inline gateway sends)
- C2.4#5: CreditsReleasedUseCase atomic enqueue + D-056/D-057 dedup
- C2.4#6: OutboundNotificationUseCase opt-out / unreachable / Accepted / Uncertain
- C2.4#7: OutboundNotificationUseCase exponential backoff & 10th-attempt dead_letter
- C2.4#8: Pre-commit DB failure rollback & post-commit idempotent retry
- C2.4#9: BrainSettings defaults & SQLAlchemy pool config
- C2.4#10: BrainWorkerRunner adaptive zero-delay drain & backoff (0.1s -> 1.0s)
- C2.4#11: BrainWorkerRunner reading bulkhead (reading_concurrency)
- C2.4#12: BrainWorkerRunner graceful shutdown drain & lease release on timeout
- C2.4#13: conversation_brain.worker_main entrypoint & signal handlers
- C2.4#19: No raw phone PII in OutboundNotificationUseCase logs or last_error
"""

from __future__ import annotations

import ast
import asyncio
import importlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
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
from conversation_brain.application.payment_confirmed_use_case import (
    PaymentConfirmedCommand,
    PaymentConfirmedUseCase,
)
from conversation_brain.domain.entities import (
    ConversationState,
    UserAccount,
    UserLongTermMemory,
)
from conversation_brain.domain.state_machine import ConsentStatus, FlowStage
from conversation_brain.ports.clients import ReachabilityResult, SendMessageResult
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from conversation_brain.worker.runner import BrainWorkerRunner
from shared.config_store import RuntimeConfigStore
from shared.ids import ALLOWED_PREFIXES, generate_id

FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)
SERVICE_SRC = Path(__file__).resolve().parents[2] / "src" / "conversation_brain"


def _require_attr(module_path: str, attr_name: str) -> Any:
    try:
        mod = importlib.import_module(module_path)
    except ModuleNotFoundError as exc:
        pytest.fail(f"Missing module {module_path}: {exc}")
    if not hasattr(mod, attr_name):
        pytest.fail(f"Missing {attr_name} in {module_path}")
    return getattr(mod, attr_name)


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
        pending_payment_question="Meri shaadi kab hogi?",
    )
    store.memories[uid] = UserLongTermMemory(user_id=uid)
    return uid


def _get_store_notifications(store: Any) -> list[Any]:
    repo_map = getattr(store, "outbound_notifications", None)
    assert repo_map is not None, "InMemoryBrainStore must expose outbound_notifications"
    if isinstance(repo_map, dict):
        return list(repo_map.values())
    return list(repo_map)


# ---------------------------------------------------------------------------
# C2.4#1: ntf_ ID prefix
# ---------------------------------------------------------------------------


def test_c2_4_1_ntf_prefix_registered_and_generates_uuidv7() -> None:
    """Case C2.4#1: 'ntf_' is in ALLOWED_PREFIXES and generates RFC 9562 UUIDv7."""
    assert "ntf_" in ALLOWED_PREFIXES
    generated = generate_id("ntf_")
    assert generated.startswith("ntf_")
    parsed = uuid.UUID(generated[len("ntf_") :])
    assert parsed.version == 7
    assert str(parsed)[19].lower() in {"8", "9", "a", "b"}


# ---------------------------------------------------------------------------
# C2.4#2: InboundEvent DTO & hexagonal import cleanliness
# ---------------------------------------------------------------------------


def test_c2_4_2_inbound_event_dto_and_zero_http_imports() -> None:
    """Case C2.4#2: InboundEvent exists in application.dto; no FastAPI/HTTP imports."""
    inbound_event_cls = _require_attr(
        "conversation_brain.application.dto", "InboundEvent"
    )
    assert hasattr(inbound_event_cls, "__dataclass_fields__")

    forbidden_roots = {"fastapi", "starlette", "httpx", "uvicorn"}
    for layer in ("domain", "application"):
        layer_dir = SERVICE_SRC / layer
        for py_file in layer_dir.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        assert root not in forbidden_roots, (
                            f"Forbidden HTTP import {alias.name!r} in {py_file}"
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".")[0]
                    assert root not in forbidden_roots, (
                        f"Forbidden HTTP import from {node.module!r} in {py_file}"
                    )

    router_src = (SERVICE_SRC / "api" / "router.py").read_text(encoding="utf-8")
    assert "InboundEvent" in router_src, (
        "api/router.py must deserialize endpoints into InboundEvent"
    )


# ---------------------------------------------------------------------------
# C2.4#4: PaymentConfirmedUseCase atomic enqueue
# ---------------------------------------------------------------------------


async def test_c2_4_4_payment_confirmed_enqueues_atomically_no_inline_send() -> None:
    """Case C2.4#4: Atomic processed_events + notification + delayed_job; 0 inline."""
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
        event_id="evt_c24_pay_1",
        order_id="ord_c24_1",
        user_id=uid,
        pack_id="pack_3_questions",
        credits_granted=3,
        new_available_balance=3,
        verification_source="automatic_gateway",
        amount_minor=9900,
        currency="INR",
        trace_id="trc_c24_p1",
    )

    await uc.execute(cmd)
    assert len(gw.sent_messages) == 0, "Callback must NOT send inline via gateway"
    notifs = _get_store_notifications(store)
    assert len(notifs) == 1
    assert notifs[0].notification_type == "payment_confirmed"
    assert notifs[0].idempotency_key == "msg:payconfirm:ord_c24_1:a1"
    assert notifs[0].status == "pending"
    jobs = [j for j in store.delayed_jobs.values() if j.user_id == uid]
    assert len(jobs) == 1
    assert jobs[0].job_type == "post_payment_settle"
    assert jobs[0].run_at == FIXED_NOW + timedelta(seconds=90)

    # Duplicate event_id creates no second notification or job
    await uc.execute(cmd)
    assert len(gw.sent_messages) == 0
    assert len(_get_store_notifications(store)) == 1
    assert len(store.delayed_jobs) == 1


# ---------------------------------------------------------------------------
# C2.4#5: CreditsReleasedUseCase atomic enqueue + D-056/D-057 dedup
# ---------------------------------------------------------------------------


async def test_c2_4_5_credits_released_atomic_enqueue_and_d056_d057_dedup() -> None:
    """Case C2.4#5: Dedup caller_release/timeout_auto_release; 0 inline sends."""
    store = InMemoryBrainStore()
    uid = _seed_user(store)
    store.notified_released_holds.add("hld_caller_dup")
    store.notified_released_holds.add("hld_timeout_dup")
    gw = FakeMessagingGatewayClient()
    uc = CreditsReleasedUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
    )

    # (a) caller_release already in notified_released_holds -> skip
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_c24_cr_a",
            user_id=uid,
            hold_id="hld_caller_dup",
            credits_released=1,
            new_available_balance=3,
            release_reason="caller_release",
            trace_id="trc_cr_a",
        )
    )
    assert len(_get_store_notifications(store)) == 0
    assert len(gw.sent_messages) == 0

    # (b) caller_release not yet notified -> enqueue
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_c24_cr_b",
            user_id=uid,
            hold_id="hld_caller_new",
            credits_released=1,
            new_available_balance=4,
            release_reason="caller_release",
            trace_id="trc_cr_b",
        )
    )
    notifs = _get_store_notifications(store)
    assert len(notifs) == 1
    assert notifs[0].notification_type == "credits_released"
    assert notifs[0].idempotency_key == "msg:credrel:evt_c24_cr_b:a1"
    assert len(gw.sent_messages) == 0

    # (c) timeout_auto_release not yet notified -> enqueue AND record hold_id
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_c24_cr_c",
            user_id=uid,
            hold_id="hld_timeout_new",
            credits_released=1,
            new_available_balance=5,
            release_reason="timeout_auto_release",
            trace_id="trc_cr_c",
        )
    )
    assert len(_get_store_notifications(store)) == 2
    assert "hld_timeout_new" in store.notified_released_holds
    assert len(gw.sent_messages) == 0

    # (d) timeout_auto_release already in notified_released_holds -> skip
    await uc.execute(
        CreditsReleasedCommand(
            event_id="evt_c24_cr_d",
            user_id=uid,
            hold_id="hld_timeout_dup",
            credits_released=1,
            new_available_balance=6,
            release_reason="timeout_auto_release",
            trace_id="trc_cr_d",
        )
    )
    assert len(_get_store_notifications(store)) == 2
    assert len(gw.sent_messages) == 0


# ---------------------------------------------------------------------------
# C2.4#6: OutboundNotificationUseCase delivery outcomes
# ---------------------------------------------------------------------------


async def test_c2_4_6_outbound_notification_optout_unreachable_accepted_uncertain() -> (
    None
):
    """Case C2.4#6: opt-out/unreachable skip; Accepted delivers; Uncertain alerts."""
    notif_cls = _require_attr(
        "conversation_brain.domain.entities", "OutboundNotification"
    )
    use_case_cls = _require_attr(
        "conversation_brain.application.outbound_notification_use_case",
        "OutboundNotificationUseCase",
    )

    store = InMemoryBrainStore()
    u_optout = _seed_user(store, is_opted_out=True, channel_user_id="919100000001")
    u_closed = _seed_user(store, channel_user_id="919100000002")
    u_ok = _seed_user(store, channel_user_id="919100000003")
    u_uncertain = _seed_user(store, channel_user_id="919100000004")

    gw = FakeMessagingGatewayClient()
    gw.reachability_by_user[("whatsapp", "919100000002")] = ReachabilityResult(
        reachable=False,
        reason="Window Closed",
    )
    gw.send_outcomes = {
        "msg:payconfirm:ord_uncertain:a1": SendMessageResult(
            status="Uncertain",
            message_id="msg_unc_1",
            failure_reason="timeout",
        )
    }
    alerts = FakeAlertSink()

    rows = [
        notif_cls(
            id=generate_id("ntf_"),
            user_id=u_optout,
            channel="whatsapp",
            channel_user_id="919100000001",
            notification_type="payment_confirmed",
            idempotency_key="msg:payconfirm:ord_optout:a1",
            payload_json={"credits_granted": 3, "new_available_balance": 3},
            run_at=FIXED_NOW - timedelta(seconds=1),
        ),
        notif_cls(
            id=generate_id("ntf_"),
            user_id=u_closed,
            channel="whatsapp",
            channel_user_id="919100000002",
            notification_type="payment_confirmed",
            idempotency_key="msg:payconfirm:ord_closed:a1",
            payload_json={"credits_granted": 3, "new_available_balance": 3},
            run_at=FIXED_NOW - timedelta(seconds=1),
        ),
        notif_cls(
            id=generate_id("ntf_"),
            user_id=u_ok,
            channel="whatsapp",
            channel_user_id="919100000003",
            notification_type="payment_confirmed",
            idempotency_key="msg:payconfirm:ord_ok:a1",
            payload_json={"credits_granted": 3, "new_available_balance": 3},
            run_at=FIXED_NOW - timedelta(seconds=1),
        ),
        notif_cls(
            id=generate_id("ntf_"),
            user_id=u_uncertain,
            channel="whatsapp",
            channel_user_id="919100000004",
            notification_type="payment_confirmed",
            idempotency_key="msg:payconfirm:ord_uncertain:a1",
            payload_json={"credits_granted": 3, "new_available_balance": 3},
            run_at=FIXED_NOW - timedelta(seconds=1),
        ),
    ]
    for row in rows:
        store.outbound_notifications[row.id] = row

    uc = use_case_cls(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: FIXED_NOW,
    )
    await uc.run_due()

    assert rows[0].status == "skipped_unreachable"
    assert rows[0].completed_at is not None
    assert rows[1].status == "skipped_unreachable"
    assert rows[1].completed_at is not None
    assert rows[2].status == "delivered"
    assert rows[3].status == "delivered"
    assert len(gw.sent_messages) == 2
    sent_keys = {m.idempotency_key for m in gw.sent_messages}
    assert sent_keys == {
        "msg:payconfirm:ord_ok:a1",
        "msg:payconfirm:ord_uncertain:a1",
    }
    assert len(alerts.emitted) >= 1

    # Running again must NOT retry Uncertain
    await uc.run_due()
    assert len(gw.sent_messages) == 2


# ---------------------------------------------------------------------------
# C2.4#7: OutboundNotificationUseCase backoff & dead_letter at 10 attempts
# ---------------------------------------------------------------------------


async def test_c2_4_7_outbound_notification_backoff_and_dead_letter() -> None:
    """Case C2.4#7: Exponential backoff 5s->10s->...->300s; dead_letter at 10."""
    notif_cls = _require_attr(
        "conversation_brain.domain.entities", "OutboundNotification"
    )
    use_case_cls = _require_attr(
        "conversation_brain.application.outbound_notification_use_case",
        "OutboundNotificationUseCase",
    )

    store = InMemoryBrainStore()
    raw_phone = "919876543210"
    uid = _seed_user(store, channel_user_id=raw_phone)
    gw = FakeMessagingGatewayClient()
    gw.reachability_errors[("whatsapp", raw_phone)] = RuntimeError(
        f"gw 503 for {raw_phone}"
    )
    alerts = FakeAlertSink()

    row = notif_cls(
        id=generate_id("ntf_"),
        user_id=uid,
        channel="whatsapp",
        channel_user_id=raw_phone,
        notification_type="payment_confirmed",
        idempotency_key="msg:payconfirm:ord_retry:a1",
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        run_at=FIXED_NOW,
    )
    store.outbound_notifications[row.id] = row

    now = [FIXED_NOW]
    uc = use_case_cls(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: now[0],
    )

    expected_delays = [5, 10, 20, 40, 80, 160, 300, 300, 300]
    for attempt_idx in range(1, 11):
        await uc.run_due()
        assert row.attempts == attempt_idx
        if attempt_idx < 10:
            assert row.status == "pending"
            assert row.locked_until is None
            delay = int((row.run_at - now[0]).total_seconds())
            assert delay == expected_delays[attempt_idx - 1]
            now[0] = row.run_at
        else:
            assert row.status == "dead_letter"
            assert row.last_error is not None
            assert raw_phone not in row.last_error
            assert len(alerts.emitted) >= 1


# ---------------------------------------------------------------------------
# C2.4#8: Pre-commit DB failure rollback & post-commit idempotency
# ---------------------------------------------------------------------------


async def test_c2_4_8_callback_pre_commit_failure_and_post_commit_retry() -> None:
    """Case C2.4#8: Pre-commit failure persists nothing; post-commit retry dedups."""
    store = InMemoryBrainStore()
    uid = _seed_user(store)
    gw = FakeMessagingGatewayClient()

    class _FailingCommitUoW(InMemoryBrainUnitOfWork):
        async def commit(self) -> None:
            await self.rollback()
            raise RuntimeError("db commit failed")

    cmd = PaymentConfirmedCommand(
        event_id="evt_c24_fail_1",
        order_id="ord_c24_fail_1",
        user_id=uid,
        pack_id="pack_3_questions",
        credits_granted=3,
        new_available_balance=3,
        verification_source="automatic_gateway",
        amount_minor=9900,
        currency="INR",
        trace_id="trc_fail_1",
    )

    failing_uc = PaymentConfirmedUseCase(
        uow_factory=lambda: _FailingCommitUoW(store),
        gateway_client=gw,
        config_store=_make_config_store(),
        clock=lambda: FIXED_NOW,
    )
    with pytest.raises(RuntimeError, match="db commit failed"):
        await failing_uc.execute(cmd)

    assert "evt_c24_fail_1" not in store.processed_events
    assert len(_get_store_notifications(store)) == 0
    assert len(gw.sent_messages) == 0

    # Retry succeeds and commits cleanly
    healthy_uc = PaymentConfirmedUseCase(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        config_store=_make_config_store(),
        clock=lambda: FIXED_NOW,
    )
    await healthy_uc.execute(cmd)
    assert "evt_c24_fail_1" in store.processed_events
    assert len(_get_store_notifications(store)) == 1

    # Post-commit retry sees processed_events and creates no duplicate
    await healthy_uc.execute(cmd)
    assert len(_get_store_notifications(store)) == 1
    assert len(gw.sent_messages) == 0


# ---------------------------------------------------------------------------
# C2.4#9: BrainSettings defaults & engine pool configuration
# ---------------------------------------------------------------------------


def test_c2_4_9_settings_defaults_and_db_pool_config() -> None:
    """Case C2.4#9: BrainSettings defaults match D-082; engine sets pool options."""
    s = BrainSettings()
    assert s.enable_workers is False
    assert getattr(s, "turn_worker_concurrency", None) == 20
    assert getattr(s, "reading_concurrency", None) == 5
    assert getattr(s, "db_pool_size", None) == 20
    assert getattr(s, "db_max_overflow", None) == 10
    assert getattr(s, "worker_shutdown_drain_sec", None) == 30

    bootstrap_src = (SERVICE_SRC / "bootstrap.py").read_text(encoding="utf-8")
    assert "pool_size=" in bootstrap_src
    assert "max_overflow=" in bootstrap_src
    assert "pool_pre_ping=True" in bootstrap_src


# ---------------------------------------------------------------------------
# C2.4#10: Adaptive zero-delay drain & backoff (0.1s -> 1.0s)
# ---------------------------------------------------------------------------


async def test_c2_4_10_worker_runner_adaptive_zero_delay_drain() -> None:
    """Case C2.4#10: Immediate claim when busy; backoff 0.1s->1.0s when empty."""
    claimed = 0
    sleep_calls: list[float] = []

    class _FakeProcessTurn:
        async def claim_and_process_next(self) -> Any:
            nonlocal claimed
            if claimed < 3:
                claimed += 1
                return object()
            return None

    class _Noop:
        async def run_due_items(self) -> Any:
            return None

        async def run_due_jobs(self) -> Any:
            return None

    runner = BrainWorkerRunner(
        process_turn_use_case=_FakeProcessTurn(),  # type: ignore[arg-type]
        outbox_use_case=_Noop(),  # type: ignore[arg-type]
        crisis_checkin_use_case=_Noop(),  # type: ignore[arg-type]
        turn_poll_interval_sec=0.1,
    )
    assert (
        hasattr(runner, "_turn_loop_idle_backoff")
        or hasattr(runner, "_idle_backoff_sec")
        or "turn_worker_concurrency" in BrainWorkerRunner.__init__.__code__.co_varnames
    ), "BrainWorkerRunner must implement concurrent adaptive turn loop"

    real_wait_for = asyncio.wait_for

    async def _recording_wait_for(aw: Any, timeout: float | None = None) -> Any:
        if timeout is not None and timeout <= 1.0:
            sleep_calls.append(timeout)
        return await real_wait_for(aw, timeout=0.001)

    with patch(
        "conversation_brain.worker.runner.asyncio.wait_for",
        side_effect=_recording_wait_for,
    ):
        runner.start()
        await asyncio.sleep(0.05)
        await runner.stop()

    assert claimed == 3
    assert sleep_calls, "Expected adaptive idle sleeps after queue emptied"
    assert sleep_calls[0] == pytest.approx(0.1)
    assert max(sleep_calls) <= 1.0


# ---------------------------------------------------------------------------
# C2.4#11: Reading bulkhead (reading_concurrency)
# ---------------------------------------------------------------------------


async def test_c2_4_11_worker_runner_reading_bulkhead_prevents_starvation() -> None:
    """Case C2.4#11 / C2.4-fix1#5: Heavy readings capped; fast turns not starved."""
    reading_concurrency = 2
    turn_worker_concurrency = 8

    active_readings = 0
    peak_readings = 0
    readings_entered = asyncio.Event()
    release_readings = asyncio.Event()
    fast_turns_done = 0
    all_fast_done = asyncio.Event()
    completed_turns: list[str] = []

    queued: list[tuple[str, str]] = [
        *[("reading", f"trn_read_{i}") for i in range(6)],
        *[("fast", f"trn_fast_{i}") for i in range(2)],
    ]

    class _Item:
        def __init__(self, kind: str, turn_id: str) -> None:
            self.kind = kind
            self.turn_id = turn_id

    runner_ref: list[BrainWorkerRunner] = []

    class _FakeProcessTurn:
        async def claim_next_due(self) -> Any:
            if queued:
                kind, turn_id = queued.pop(0)
                return _Item(kind, turn_id)
            return None

        async def process_claimed(self, item: _Item) -> None:
            nonlocal active_readings, peak_readings, fast_turns_done
            if item.kind == "reading":
                async with runner_ref[0].reading_bulkhead:
                    active_readings += 1
                    peak_readings = max(peak_readings, active_readings)
                    if active_readings == reading_concurrency:
                        readings_entered.set()
                    try:
                        await asyncio.wait_for(release_readings.wait(), timeout=2.0)
                    finally:
                        active_readings -= 1
            else:
                fast_turns_done += 1
                if fast_turns_done == 2:
                    all_fast_done.set()
            completed_turns.append(item.turn_id)

        async def release_lease(self, turn_id: str) -> None:
            return None

    class _Noop:
        async def run_due_items(self) -> Any:
            return None

        async def run_due_jobs(self) -> Any:
            return None

    runner = BrainWorkerRunner(
        process_turn_use_case=_FakeProcessTurn(),  # type: ignore[arg-type]
        outbox_use_case=_Noop(),  # type: ignore[arg-type]
        crisis_checkin_use_case=_Noop(),  # type: ignore[arg-type]
        turn_worker_concurrency=turn_worker_concurrency,
        reading_concurrency=reading_concurrency,
        turn_poll_interval_sec=0.01,
        shutdown_drain_sec=2.0,
    )
    runner_ref.append(runner)

    runner.start()
    try:
        await asyncio.wait_for(readings_entered.wait(), timeout=2.0)
        # Both fast non-reading turns must complete while heavy readings stay blocked.
        await asyncio.wait_for(all_fast_done.wait(), timeout=2.0)
        assert not release_readings.is_set()
        assert peak_readings == reading_concurrency
        assert active_readings == reading_concurrency
        assert fast_turns_done == 2

        release_readings.set()
        deadline = asyncio.get_running_loop().time() + 2.0
        while len(completed_turns) < 8 and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
    finally:
        await runner.stop()

    assert peak_readings <= reading_concurrency
    assert len(completed_turns) == 8


# ---------------------------------------------------------------------------
# C2.4#12: Graceful shutdown drain & lease release on timeout
# ---------------------------------------------------------------------------


async def test_c2_4_12_worker_runner_graceful_shutdown_drain_and_lease_release() -> (
    None
):
    """Case C2.4#12: Shutdown stops claiming, drains fast turns, releases slow lease."""
    assert "shutdown_drain_sec" in BrainWorkerRunner.__init__.__code__.co_varnames, (
        "BrainWorkerRunner must accept shutdown_drain_sec parameter"
    )
    released_turn_ids: list[str] = []
    started = asyncio.Event()

    class _SlowTurn:
        turn_id = "trn_slow_1"

    class _FakeProcessTurn:
        async def claim_next_due(self) -> Any:
            if not started.is_set():
                started.set()
                return _SlowTurn()
            return None

        async def process_claimed(self, item: Any) -> None:
            await asyncio.sleep(5.0)

        async def release_lease(self, turn_id: str) -> None:
            released_turn_ids.append(turn_id)

    class _Noop:
        async def run_due_items(self) -> Any:
            return None

        async def run_due_jobs(self) -> Any:
            return None

    runner = BrainWorkerRunner(
        process_turn_use_case=_FakeProcessTurn(),  # type: ignore[arg-type]
        outbox_use_case=_Noop(),  # type: ignore[arg-type]
        crisis_checkin_use_case=_Noop(),  # type: ignore[arg-type]
        turn_worker_concurrency=2,
        shutdown_drain_sec=0.05,
    )
    runner.start()
    await asyncio.wait_for(started.wait(), timeout=1.0)
    await runner.stop()
    assert released_turn_ids == ["trn_slow_1"]


# ---------------------------------------------------------------------------
# C2.4#13: conversation_brain.worker_main entrypoint
# ---------------------------------------------------------------------------


async def test_c2_4_13_worker_main_entrypoint_and_signal_handlers() -> None:
    """Case C2.4#13: worker_main registers SIGTERM/SIGINT & runs no Uvicorn/Alembic."""
    mod = _require_attr("conversation_brain.worker_main", "run_worker")
    assert callable(mod)

    src = (SERVICE_SRC / "worker_main.py").read_text(encoding="utf-8")
    assert "SIGTERM" in src
    assert "SIGINT" in src
    assert "uvicorn" not in src.lower()
    assert "alembic" not in src.lower()

    fake_container = AsyncMock()
    fake_container.worker_runner = AsyncMock()
    fake_container.worker_runner.start = lambda: None
    fake_container.worker_runner.stop = AsyncMock()
    fake_container.shutdown = AsyncMock()

    with patch(
        "conversation_brain.worker_main.build_container",
        return_value=fake_container,
    ):
        stop_ev = asyncio.Event()
        stop_ev.set()
        await mod(stop_event=stop_ev)
        fake_container.worker_runner.stop.assert_awaited()


# ---------------------------------------------------------------------------
# C2.4#19: No raw phone PII in OutboundNotificationUseCase logs/last_error
# ---------------------------------------------------------------------------


async def test_c2_4_19_outbound_notification_no_phone_pii_in_logs() -> None:
    """Case C2.4#19: Logs and last_error never leak raw phone number."""
    notif_cls = _require_attr(
        "conversation_brain.domain.entities", "OutboundNotification"
    )
    use_case_cls = _require_attr(
        "conversation_brain.application.outbound_notification_use_case",
        "OutboundNotificationUseCase",
    )

    raw_phone = "919876543210"
    store = InMemoryBrainStore()
    uid = _seed_user(store, channel_user_id=raw_phone)
    gw = FakeMessagingGatewayClient()
    alerts = FakeAlertSink()
    row = notif_cls(
        id=generate_id("ntf_"),
        user_id=uid,
        channel="whatsapp",
        channel_user_id=raw_phone,
        notification_type="payment_confirmed",
        idempotency_key="msg:payconfirm:ord_pii:a1",
        payload_json={"credits_granted": 3, "new_available_balance": 3},
        attempts=9,
        run_at=FIXED_NOW - timedelta(seconds=1),
    )
    store.outbound_notifications[row.id] = row
    gw.reachability_errors[("whatsapp", raw_phone)] = RuntimeError(
        f"timeout talking to {raw_phone}"
    )

    uc = use_case_cls(
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=gw,
        alert_sink=alerts,
        clock=lambda: FIXED_NOW,
    )
    with structlog.testing.capture_logs() as cap_logs:
        await uc.run_due()

    assert row.status == "dead_letter"
    assert row.last_error is not None
    assert raw_phone not in row.last_error
    for entry in cap_logs:
        assert raw_phone not in str(entry)
