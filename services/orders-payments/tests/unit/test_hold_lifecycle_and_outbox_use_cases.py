"""Unit tests for Task 1.5b hold lifecycle and callback outbox use cases."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from orders_payments.adapters.db.fake_uow import (
    FakeAlertSink,
    FakeBrainCallbackClient,
    FakeOrdersUnitOfWork,
    build_test_harness,
)
from orders_payments.application.dto import (
    CheckEntitlementCommand,
    CommitHoldCommand,
    HeartbeatHoldCommand,
    ReleaseHoldCommand,
    ReserveHoldCommand,
)
from orders_payments.application.hold_use_case import (
    CommitHoldUseCase,
    HeartbeatHoldUseCase,
    ReleaseHoldUseCase,
    ReserveHoldUseCase,
)
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.domain.entities import (
    ActionType,
    CallbackOutboxEntry,
    CreditHold,
    CreditHoldStatus,
    CreditLot,
    GrantSourceType,
    LedgerEntryType,
    OrdersStatus,
    OutboxStatus,
    ServiceOrder,
    ServiceOrderStatus,
    UserWallet,
)
from orders_payments.domain.errors import HoldExpiredOrNotFoundError
from orders_payments.ports.clients import CallbackDeliveryError


async def test_1_5b_03_heartbeat_active_ceiling_terminal_and_unknown_holds() -> None:
    """1.5b#03 (AT-PAY-04): Heartbeat ACTIVE hold & reject expired/terminal."""
    now = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)
    harness = build_test_harness()
    uow_factory = lambda: FakeOrdersUnitOfWork(harness.db)  # noqa: E731
    heartbeat_uc = HeartbeatHoldUseCase(uow_factory, clock=lambda: now)

    # (a) ACTIVE hold created 2m ago (expires in 13m) with ServiceOrder(HELD)
    user_a = "usr_01960000-0000-7000-8000-000000000301"
    srv_a = ServiceOrder(
        id="srv_hb_active",
        user_id=user_a,
        hold_id="hld_hb_active",
        action_type=ActionType.DEEP_QUESTION.value,
        status=ServiceOrderStatus.HELD,
        original_credits=1,
        discount_credits=0,
        final_credits=1,
        created_at=now - timedelta(minutes=2),
        updated_at=now - timedelta(minutes=2),
    )
    hold_a = CreditHold(
        id="hld_hb_active",
        user_id=user_a,
        service_order_id=srv_a.id,
        action_type=ActionType.DEEP_QUESTION.value,
        credits_held=1,
        lot_allocations_json=[{"lot_id": "grt_a", "credits": 1}],
        status=CreditHoldStatus.ACTIVE,
        last_heartbeat_at=now - timedelta(minutes=2),
        expires_at=now + timedelta(minutes=13),
        created_at=now - timedelta(minutes=2),
        updated_at=now - timedelta(minutes=2),
    )
    harness.db.service_orders[srv_a.id] = srv_a
    harness.db.holds[hold_a.id] = hold_a

    res1 = await heartbeat_uc.execute(HeartbeatHoldCommand(hold_id=hold_a.id))
    assert res1.hold_id == hold_a.id
    assert res1.status == CreditHoldStatus.ACTIVE.value
    assert res1.last_heartbeat_at == now
    assert res1.expires_at == hold_a.expires_at
    assert res1.remaining_ceiling_sec > 0
    assert harness.db.service_orders[srv_a.id].status == ServiceOrderStatus.PREPARING

    # Subsequent heartbeat keeps ServiceOrder in PREPARING
    res2 = await heartbeat_uc.execute(HeartbeatHoldCommand(hold_id=hold_a.id))
    assert res2.status == CreditHoldStatus.ACTIVE.value
    assert harness.db.service_orders[srv_a.id].status == ServiceOrderStatus.PREPARING

    # (b) ACTIVE hold created 16m ago (expires_at 1m ago), heartbeated 30s ago -> 404
    hold_b = CreditHold(
        id="hld_hb_ceiling_exceeded",
        user_id="usr_01960000-0000-7000-8000-000000000302",
        service_order_id="srv_hb_ceiling",
        action_type=ActionType.DEEP_QUESTION.value,
        credits_held=1,
        lot_allocations_json=[{"lot_id": "grt_b", "credits": 1}],
        status=CreditHoldStatus.ACTIVE,
        last_heartbeat_at=now - timedelta(seconds=30),
        expires_at=now - timedelta(minutes=1),
        created_at=now - timedelta(minutes=16),
        updated_at=now - timedelta(seconds=30),
    )
    harness.db.holds[hold_b.id] = hold_b

    with pytest.raises(HoldExpiredOrNotFoundError) as exc_b:
        await heartbeat_uc.execute(HeartbeatHoldCommand(hold_id=hold_b.id))
    assert exc_b.value.http_status == 404
    assert exc_b.value.domain_status == OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND

    # (c) Already COMMITTED / RELEASED / EXPIRED_RELEASED holds -> 404
    for terminal_status in (
        CreditHoldStatus.COMMITTED,
        CreditHoldStatus.RELEASED,
        CreditHoldStatus.EXPIRED_RELEASED,
    ):
        hid = f"hld_terminal_{terminal_status.value.lower()}"
        harness.db.holds[hid] = CreditHold(
            id=hid,
            user_id="usr_01960000-0000-7000-8000-000000000303",
            service_order_id=f"srv_{hid}",
            action_type=ActionType.DEEP_QUESTION.value,
            credits_held=1,
            lot_allocations_json=[{"lot_id": "grt_c", "credits": 1}],
            status=terminal_status,
            last_heartbeat_at=now - timedelta(minutes=1),
            expires_at=now + timedelta(minutes=10),
            created_at=now - timedelta(minutes=5),
            updated_at=now - timedelta(minutes=1),
            closed_at=now - timedelta(minutes=1),
        )
        with pytest.raises(HoldExpiredOrNotFoundError) as exc_term:
            await heartbeat_uc.execute(HeartbeatHoldCommand(hold_id=hid))
        assert exc_term.value.http_status == 404
        assert exc_term.value.domain_status == OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND

    # (d) Unknown hold_id -> 404
    with pytest.raises(HoldExpiredOrNotFoundError) as exc_unk:
        await heartbeat_uc.execute(HeartbeatHoldCommand(hold_id="hld_does_not_exist"))
    assert exc_unk.value.http_status == 404
    assert exc_unk.value.domain_status == OrdersStatus.HOLD_EXPIRED_OR_NOT_FOUND


async def test_1_5b_05_release_profile_unlock_hold_does_not_unlock_profile() -> None:
    """1.5b#05: Release profile_unlock_and_reading restores credits, no unlock."""
    now = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)
    harness = build_test_harness()
    uow_factory = lambda: FakeOrdersUnitOfWork(harness.db)  # noqa: E731
    user_id = "usr_01960000-0000-7000-8000-000000000501"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=2,
        held_credits=0,
        welcome_granted=True,
    )
    harness.db.lots["grt_dad_1"] = CreditLot(
        id="grt_dad_1",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=2,
        remaining_credits=2,
        expires_at=None,
        created_at=now - timedelta(days=1),
    )

    reserve_uc = ReserveHoldUseCase(uow_factory, clock=lambda: now)
    release_uc = ReleaseHoldUseCase(uow_factory, clock=lambda: now)

    reserved = await reserve_uc.execute(
        ReserveHoldCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK_AND_READING,
            profile_id="prof_dad",
            idempotency_key="res-dad-1",
            trace_id="trc_15b_05",
        )
    )
    assert reserved.credits_held == 2
    assert reserved.available_credits == 0
    assert reserved.held_credits == 2

    released = await release_uc.execute(
        ReleaseHoldCommand(
            hold_id=reserved.hold_id,
            idempotency_key="rel-dad-1",
            reason="pre_send_error",
            trace_id="trc_15b_05",
        )
    )
    assert released.status == CreditHoldStatus.RELEASED.value
    assert released.credits_released == 2
    assert released.available_credits == 2
    assert released.held_credits == 0

    assert harness.db.holds[reserved.hold_id].status == CreditHoldStatus.RELEASED
    assert (
        harness.db.service_orders[reserved.service_order_id].status
        == ServiceOrderStatus.RELEASED
    )
    assert harness.db.lots["grt_dad_1"].remaining_credits == 2
    assert (user_id, "prof_dad") not in harness.db.unlocked_profiles

    ent = await harness.container.check_entitlement.execute(
        CheckEntitlementCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK_AND_READING,
            profile_id="prof_dad",
        )
    )
    assert ent.profile_already_unlocked is False
    assert ent.credits_required == 2
    assert ent.eligible is True


async def test_1_5b_06_fifo_lot_allocation_release_and_commit() -> None:
    """1.5b#06: Skip expired lot, allocate FIFO; release restores; commit burns."""
    now = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)
    harness = build_test_harness()
    uow_factory = lambda: FakeOrdersUnitOfWork(harness.db)  # noqa: E731
    user_id = "usr_01960000-0000-7000-8000-000000000601"
    harness.db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=3,
        held_credits=0,
        welcome_granted=True,
    )
    harness.db.lots["grt_x_expired"] = CreditLot(
        id="grt_x_expired",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=5,
        remaining_credits=5,
        expires_at=now - timedelta(days=1),
        created_at=now - timedelta(days=10),
    )
    harness.db.lots["grt_a_expiring"] = CreditLot(
        id="grt_a_expiring",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=now + timedelta(days=1),
        created_at=now - timedelta(days=3),
    )
    harness.db.lots["grt_b_nonexp"] = CreditLot(
        id="grt_b_nonexp",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=2,
        remaining_credits=2,
        expires_at=None,
        created_at=now - timedelta(days=5),
    )

    reserve_uc = ReserveHoldUseCase(uow_factory, clock=lambda: now)
    release_uc = ReleaseHoldUseCase(uow_factory, clock=lambda: now)
    commit_uc = CommitHoldUseCase(uow_factory, clock=lambda: now)

    # (a) Reserve 2-credit hold -> consumes 1 from Lot A, 1 from Lot B, skips Lot X
    res_a = await reserve_uc.execute(
        ReserveHoldCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK_AND_READING,
            profile_id="prof_fifo_a",
            idempotency_key="fifo-res-a",
            trace_id="trc_fifo_a",
        )
    )
    assert harness.db.lots["grt_x_expired"].remaining_credits == 5
    assert harness.db.lots["grt_a_expiring"].remaining_credits == 0
    assert harness.db.lots["grt_b_nonexp"].remaining_credits == 1
    allocs = harness.db.holds[res_a.hold_id].lot_allocations_json
    assert allocs == [
        {"lot_id": "grt_a_expiring", "credits": 1},
        {"lot_id": "grt_b_nonexp", "credits": 1},
    ]

    # Release restores Lot A -> 1 and Lot B -> 2
    rel_a = await release_uc.execute(
        ReleaseHoldCommand(
            hold_id=res_a.hold_id,
            idempotency_key="fifo-rel-a",
            trace_id="trc_fifo_a",
        )
    )
    assert rel_a.available_credits == 3
    assert rel_a.held_credits == 0
    assert harness.db.lots["grt_a_expiring"].remaining_credits == 1
    assert harness.db.lots["grt_b_nonexp"].remaining_credits == 2

    # (b) Reserve 2-credit hold then Commit -> Lot A=0, Lot B=1, COMMIT ledger
    res_b = await reserve_uc.execute(
        ReserveHoldCommand(
            user_id=user_id,
            action_type=ActionType.PROFILE_UNLOCK_AND_READING,
            profile_id="prof_fifo_b",
            idempotency_key="fifo-res-b",
            trace_id="trc_fifo_b",
        )
    )
    com_b = await commit_uc.execute(
        CommitHoldCommand(
            hold_id=res_b.hold_id,
            idempotency_key="fifo-com-b",
            trace_id="trc_fifo_b",
        )
    )
    assert com_b.available_credits == 1
    assert com_b.held_credits == 0
    assert harness.db.lots["grt_a_expiring"].remaining_credits == 0
    assert harness.db.lots["grt_b_nonexp"].remaining_credits == 1

    commit_entries = [
        e
        for e in harness.db.ledger
        if e.hold_id == res_b.hold_id and e.entry_type == LedgerEntryType.COMMIT
    ]
    assert len(commit_entries) == 1
    assert commit_entries[0].credits_delta == 0
    assert commit_entries[0].held_delta == -2


async def test_1_5b_09_outbox_dispatch_success_backoff_and_permanent_4xx() -> None:
    """1.5b#09: Outbox sends SignalEnvelope, backs off on transient, stops on 4xx."""
    t0 = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)
    current_time = t0
    harness = build_test_harness()
    uow_factory = lambda: FakeOrdersUnitOfWork(harness.db)  # noqa: E731

    # (a) 200 OK -> sends exact SignalEnvelope and marks DELIVERED
    entry_ok = CallbackOutboxEntry(
        id="obx_ok",
        event_id="evt_ok_1",
        event_type="credits.released",
        target_endpoint="/v1/callbacks/credits-released",
        trace_id="trc_obx_ok",
        turn_id="trn_obx_ok",
        payload_json={
            "hold_id": "hld_ok",
            "user_id": "usr_ok",
            "credits_released": 1,
            "new_available_balance": 3,
            "release_reason": "caller_release",
            "note": "window_closed",
        },
        status=OutboxStatus.PENDING,
        attempts=0,
        run_at=t0,
        created_at=t0,
        updated_at=t0,
    )
    harness.db.outbox[entry_ok.id] = entry_ok
    client_ok = FakeBrainCallbackClient(outcomes=[None])
    alerts_ok = FakeAlertSink()
    dispatch_ok = DispatchOutboxBatchUseCase(
        uow_factory, client_ok, alert_sink=alerts_ok, clock=lambda: current_time
    )

    r_ok = await dispatch_ok.execute()
    assert r_ok.delivered_count == 1
    assert harness.db.outbox[entry_ok.id].status == OutboxStatus.DELIVERED
    assert len(client_ok.sent_credits_released) == 1
    env = client_ok.sent_credits_released[0]
    assert env.schema_version == "1.0"
    assert env.event_id == "evt_ok_1"
    assert env.event_type == "credits.released"
    assert env.trace_id == "trc_obx_ok"
    assert env.turn_id == "trn_obx_ok"
    assert env.payload == entry_ok.payload_json
    assert alerts_ok.alerts == []

    # (b) Transient 503/429/timeout across 8 attempts -> backoff capped at 30m
    # Alert emitted on 3rd failure.
    harness.db.outbox.clear()
    entry_retry = CallbackOutboxEntry(
        id="obx_retry",
        event_id="evt_retry_1",
        event_type="credits.released",
        target_endpoint="/v1/callbacks/credits-released",
        trace_id="trc_obx_retry",
        turn_id=None,
        payload_json={
            "hold_id": "hld_retry",
            "user_id": "usr_retry",
            "credits_released": 1,
            "new_available_balance": 2,
            "release_reason": "timeout_auto_release",
            "note": None,
        },
        status=OutboxStatus.PENDING,
        attempts=0,
        run_at=t0,
        created_at=t0,
        updated_at=t0,
    )
    harness.db.outbox[entry_retry.id] = entry_retry
    transient_errors: list[Exception | None] = [
        CallbackDeliveryError("503 unavailable", status_code=503, is_transient=True),
        CallbackDeliveryError("429 rate limited", status_code=429, is_transient=True),
        CallbackDeliveryError("timeout", status_code=None, is_transient=True),
        CallbackDeliveryError("503", status_code=503, is_transient=True),
        CallbackDeliveryError("503", status_code=503, is_transient=True),
        CallbackDeliveryError("503", status_code=503, is_transient=True),
        CallbackDeliveryError("503", status_code=503, is_transient=True),
        CallbackDeliveryError("503", status_code=503, is_transient=True),
    ]
    client_retry = FakeBrainCallbackClient(outcomes=transient_errors)
    alerts_retry = FakeAlertSink()
    dispatch_retry = DispatchOutboxBatchUseCase(
        uow_factory, client_retry, alert_sink=alerts_retry, clock=lambda: current_time
    )

    expected_backoffs = [5, 15, 45, 120, 300, 900, 1800, 1800]
    for attempt_idx, expected_sec in enumerate(expected_backoffs, start=1):
        res = await dispatch_retry.execute()
        assert res.retried_count == 1
        row = harness.db.outbox[entry_retry.id]
        assert row.status == OutboxStatus.FAILED_RETRY
        assert row.attempts == attempt_idx
        assert row.run_at == current_time + timedelta(seconds=expected_sec)
        if attempt_idx < 3:
            assert alerts_retry.alerts == []
        elif attempt_idx == 3:
            assert any(
                a.category == "outbox_callback_retry_failed"
                for a in alerts_retry.alerts
            )
        # Advance clock to row.run_at so next attempt is due
        current_time = row.run_at

    # (c) Permanent 400 and 404 -> FAILED_PERMANENT immediately + critical alert
    for status_code in (400, 404):
        harness.db.outbox.clear()
        eid = f"obx_perm_{status_code}"
        harness.db.outbox[eid] = CallbackOutboxEntry(
            id=eid,
            event_id=f"evt_perm_{status_code}",
            event_type="credits.released",
            target_endpoint="/v1/callbacks/credits-released",
            trace_id="trc_perm",
            turn_id=None,
            payload_json={
                "hold_id": "hld_perm",
                "user_id": "usr_perm",
                "credits_released": 1,
                "new_available_balance": 1,
                "release_reason": "caller_release",
                "note": None,
            },
            status=OutboxStatus.PENDING,
            attempts=0,
            run_at=current_time,
            created_at=current_time,
            updated_at=current_time,
        )
        client_perm = FakeBrainCallbackClient(
            outcomes=[
                CallbackDeliveryError(
                    f"HTTP {status_code}",
                    status_code=status_code,
                    is_transient=False,
                )
            ]
        )
        alerts_perm = FakeAlertSink()
        dispatch_perm = DispatchOutboxBatchUseCase(
            uow_factory, client_perm, alert_sink=alerts_perm, clock=lambda: current_time
        )
        r_perm = await dispatch_perm.execute()
        assert r_perm.failed_permanent_count == 1
        assert harness.db.outbox[eid].status == OutboxStatus.FAILED_PERMANENT
        assert harness.db.outbox[eid].attempts == 1
        assert any(
            a.category == "outbox_callback_retry_failed" and a.severity == "critical"
            for a in alerts_perm.alerts
        )
