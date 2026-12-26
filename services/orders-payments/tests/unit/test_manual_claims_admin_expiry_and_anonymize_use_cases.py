"""Unit tests for Task 1.6b manual claims, admin, expiry, anonymizer & worker."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from orders_payments.adapters.clients.brain_callback_client import (
    FakeBrainCallbackClient,
)
from orders_payments.adapters.db.fake_uow import (
    FakeAlertSink,
    FakeOrdersDatabase,
    FakeOrdersUnitOfWork,
)
from orders_payments.application.admin_use_case import (
    AdjustCreditsUseCase,
    RefundPaymentOrderUseCase,
    ReverseServiceOrderUseCase,
)
from orders_payments.application.anonymize_use_case import (
    AnonymizeUserFinancialsUseCase,
)
from orders_payments.application.dto import (
    AdjustCreditsCommand,
    AnonymizeUserCommand,
    ApproveManualClaimCommand,
    RefundPaymentOrderCommand,
    RejectManualClaimCommand,
    ReverseServiceOrderCommand,
    SubmitManualClaimCommand,
)
from orders_payments.application.expiry_use_case import ExpireCreditLotsUseCase
from orders_payments.application.hold_use_case import ReleaseOrphanHoldsUseCase
from orders_payments.application.manual_claim_use_case import (
    ApproveManualClaimUseCase,
    ExpireStaleClaimsAndOrdersUseCase,
    RejectManualClaimUseCase,
    SubmitManualClaimUseCase,
)
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.application.webhook_use_case import ProcessWebhookJobUseCase
from orders_payments.domain.approval_token import (
    sign_approval_token,
    verify_approval_token,
)
from orders_payments.domain.entities import (
    CreditHold,
    CreditHoldStatus,
    CreditLot,
    GrantSourceType,
    ManualClaimStatus,
    ManualPaymentClaim,
    PaymentMode,
    PaymentOrder,
    PaymentOrderStatus,
    ServiceOrder,
    ServiceOrderStatus,
    UserWallet,
)
from orders_payments.domain.errors import (
    DuplicateClaimOrUtrError,
    InsufficientCreditsError,
    InvalidInputError,
)
from orders_payments.domain.upi_link import normalize_and_validate_utr
from orders_payments.worker.runner import OrdersWorkerRunner
from shared.errors import DomainError


def test_1_6b_02_utr_normalizer_and_approval_token_sign_verify() -> None:
    """1.6b#02: Pure UTR normalizer/validator and action-bound HMAC approval token."""
    # (a) UTR normalization & regex validation ^[A-Z0-9]{12,22}$
    assert normalize_and_validate_utr(" utr-1234 567890 ") == "UTR1234567890"
    assert (
        normalize_and_validate_utr("AB12345678901234567890") == "AB12345678901234567890"
    )

    for bad_utr in (
        "SHORT123456",  # 11 chars
        "TOOLONG1234567890123456",  # 23 chars
        "UTR12345678!",  # illegal char
    ):
        with pytest.raises(InvalidInputError):
            normalize_and_validate_utr(bad_utr)

    # (b) Action-bound HMAC-SHA256 approval tokens
    secret = "unit-approval-token-secret"
    now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    future = now + timedelta(hours=72)

    approve_tok = sign_approval_token(
        claim_id="clm_1",
        action="approve",
        expires_at=future,
        secret=secret,
    )
    reject_tok = sign_approval_token(
        claim_id="clm_1",
        action="reject",
        expires_at=future,
        secret=secret,
    )
    assert approve_tok != reject_tok

    # Valid verification
    verified_approve = verify_approval_token(
        token=approve_tok,
        expected_claim_id="clm_1",
        expected_action="approve",
        secret=secret,
        now=now,
    )
    assert verified_approve.claim_id == "clm_1"
    assert verified_approve.action == "approve"
    assert verified_approve.exp == int(future.timestamp())

    verified_reject = verify_approval_token(
        token=reject_tok,
        expected_claim_id="clm_1",
        expected_action="reject",
        secret=secret,
        now=now,
    )
    assert verified_reject.claim_id == "clm_1"
    assert verified_reject.action == "reject"

    # Mismatched action rejected
    with pytest.raises(DomainError) as exc_action:
        verify_approval_token(
            token=approve_tok,
            expected_claim_id="clm_1",
            expected_action="reject",
            secret=secret,
            now=now,
        )
    assert exc_action.value.http_status == 401

    # Mismatched claim_id rejected
    with pytest.raises(DomainError) as exc_claim:
        verify_approval_token(
            token=approve_tok,
            expected_claim_id="clm_other",
            expected_action="approve",
            secret=secret,
            now=now,
        )
    assert exc_claim.value.http_status == 401

    # Tampered signature / payload rejected
    tampered = approve_tok[:-1] + ("A" if approve_tok[-1] != "A" else "B")
    with pytest.raises(DomainError) as exc_tampered:
        verify_approval_token(
            token=tampered,
            expected_claim_id="clm_1",
            expected_action="approve",
            secret=secret,
            now=now,
        )
    assert exc_tampered.value.http_status == 401

    # Expired token rejected
    with pytest.raises(DomainError) as exc_expired:
        verify_approval_token(
            token=approve_tok,
            expected_claim_id="clm_1",
            expected_action="approve",
            secret=secret,
            now=future + timedelta(seconds=1),
        )
    assert exc_expired.value.http_status == 401


async def test_1_6b_10a_refund_exact_one_hour_boundary() -> None:
    """1.6b#10(a): RefundPaymentOrderUseCase exact 3600s vs 3601s boundary."""
    paid_at = datetime(2026, 12, 26, 10, 0, 0, tzinfo=UTC)

    def _seed_paid_order(db: FakeOrdersDatabase, order_id: str, user_id: str) -> None:
        db.wallets[user_id] = UserWallet(
            user_id=user_id,
            available_credits=3,
            held_credits=0,
            welcome_granted=True,
            paid_orders_count=1,
            created_at=paid_at,
            updated_at=paid_at,
        )
        db.payment_orders[order_id] = PaymentOrder(
            id=order_id,
            reference_code=f"SM-{order_id[-6:].upper()}",
            user_id=user_id,
            pack_id="pack_3_questions",
            credits_to_grant=3,
            original_amount_minor=9900,
            discount_amount_minor=0,
            final_amount_minor=9900,
            payment_mode=PaymentMode.RAZORPAY.value,
            status=PaymentOrderStatus.PAID,
            created_at=paid_at - timedelta(minutes=2),
            updated_at=paid_at,
            paid_at=paid_at,
        )
        db.lots[f"grt_{order_id}"] = CreditLot(
            id=f"grt_{order_id}",
            user_id=user_id,
            source_type=GrantSourceType.PURCHASE,
            source_ref_id=order_id,
            initial_credits=3,
            remaining_credits=3,
            created_at=paid_at,
        )

    # Exactly 3600s -> succeeds
    db_ok = FakeOrdersDatabase()
    _seed_paid_order(db_ok, "ord_3600", "usr_boundary_1")
    uc_ok = RefundPaymentOrderUseCase(
        lambda: FakeOrdersUnitOfWork(db_ok),
        clock=lambda: paid_at + timedelta(seconds=3600),
    )
    res = await uc_ok.execute(
        RefundPaymentOrderCommand(
            order_id="ord_3600",
            reason="Exact 1h boundary",
            operator_id="ops_dev",
            idempotency_key="idem-refund-3600",
            trace_id="trc_16b_10a",
        )
    )
    assert res.status == PaymentOrderStatus.REFUNDED.value
    assert res.credits_revoked == 3
    assert res.available_credits == 0

    # 3601s -> rejected with 409
    db_late = FakeOrdersDatabase()
    _seed_paid_order(db_late, "ord_3601", "usr_boundary_2")
    uc_late = RefundPaymentOrderUseCase(
        lambda: FakeOrdersUnitOfWork(db_late),
        clock=lambda: paid_at + timedelta(seconds=3601),
    )
    with pytest.raises(DomainError) as exc_info:
        await uc_late.execute(
            RefundPaymentOrderCommand(
                order_id="ord_3601",
                reason="1 second past 1h",
                operator_id="ops_dev",
                idempotency_key="idem-refund-3601",
                trace_id="trc_16b_10a",
            )
        )
    assert exc_info.value.http_status == 409
    assert db_late.payment_orders["ord_3601"].status == PaymentOrderStatus.PAID


async def test_1_6b_10b_manual_claim_submit_approve_reject_edge_cases() -> None:
    """1.6b#10(b): Submit/Approve/Reject manual claim use cases with fakes."""
    now = datetime(2026, 12, 26, 11, 0, tzinfo=UTC)
    db = FakeOrdersDatabase()
    alerts = FakeAlertSink()

    for uid, oid in (("usr_a", "ord_a1"), ("usr_b", "ord_b1")):
        db.wallets[uid] = UserWallet(
            user_id=uid,
            available_credits=1,
            held_credits=0,
            welcome_granted=True,
            created_at=now,
            updated_at=now,
        )
        db.payment_orders[oid] = PaymentOrder(
            id=oid,
            reference_code=f"SM-{oid.upper()}",
            user_id=uid,
            pack_id="pack_3_questions",
            credits_to_grant=3,
            original_amount_minor=9900,
            discount_amount_minor=0,
            final_amount_minor=9900,
            payment_mode=PaymentMode.MANUAL_UPI.value,
            status=PaymentOrderStatus.AWAITING_PAYMENT,
            created_at=now - timedelta(minutes=5),
            updated_at=now - timedelta(minutes=5),
        )

    submit_uc = SubmitManualClaimUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        approval_token_secret="unit-secret-10b",
        public_admin_base_url="https://admin.example.test",
        alert_sink=alerts,
        clock=lambda: now,
    )
    approve_uc = ApproveManualClaimUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        alert_sink=alerts,
        clock=lambda: now,
    )
    reject_uc = RejectManualClaimUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        clock=lambda: now,
    )

    # Submit resolves latest manual_upi order
    sub1 = await submit_uc.execute(
        SubmitManualClaimCommand(
            user_id="usr_a",
            utr="utr-1234 567890",
            order_id=None,
            trace_id="trc_10b",
        )
    )
    assert sub1.order_id == "ord_a1"
    assert sub1.utr_normalized == "UTR1234567890"
    assert sub1.idempotent_replay is False
    assert any(a.category == "manual_claim_pending" for a in alerts.alerts)

    # Same-user replay
    sub_replay = await submit_uc.execute(
        SubmitManualClaimCommand(
            user_id="usr_a",
            utr="UTR1234567890",
            order_id="ord_a1",
            trace_id="trc_10b",
        )
    )
    assert sub_replay.claim_id == sub1.claim_id
    assert sub_replay.idempotent_replay is True

    # Cross-user duplicate raises DuplicateClaimOrUtrError + alert
    with pytest.raises(DuplicateClaimOrUtrError):
        await submit_uc.execute(
            SubmitManualClaimCommand(
                user_id="usr_b",
                utr="UTR1234567890",
                order_id="ord_b1",
                trace_id="trc_10b",
            )
        )
    assert any(a.category == "duplicate_utr_cross_user" for a in alerts.alerts)

    # Approve grants credits and enqueues payment.confirmed
    appr = await approve_uc.execute(
        ApproveManualClaimCommand(
            claim_id=sub1.claim_id,
            operator_id="signed_link_operator",
            trace_id="trc_10b",
        )
    )
    assert appr.status == ManualClaimStatus.APPROVED.value
    assert appr.credits_granted == 3
    assert appr.new_available_balance == 4
    assert any(e.event_type == "payment.confirmed" for e in db.outbox.values())

    # Second approve rejected
    with pytest.raises(InvalidInputError):
        await approve_uc.execute(
            ApproveManualClaimCommand(
                claim_id=sub1.claim_id,
                operator_id="ops_dev",
                trace_id="trc_10b",
            )
        )

    # User B submits valid distinct UTR and gets rejected
    sub_b = await submit_uc.execute(
        SubmitManualClaimCommand(
            user_id="usr_b",
            utr="UTR999888777666",
            order_id="ord_b1",
            trace_id="trc_10b",
        )
    )
    rej = await reject_uc.execute(
        RejectManualClaimCommand(
            claim_id=sub_b.claim_id,
            operator_id="ops_riya",
            note="Not found",
            trace_id="trc_10b",
        )
    )
    assert rej.status == ManualClaimStatus.REJECTED.value
    assert db.payment_orders["ord_b1"].status == PaymentOrderStatus.REJECTED


async def test_1_6b_10c_reverse_service_order_and_adjust_credits_fifo() -> None:
    """1.6b#10(c): ReverseServiceOrderUseCase & AdjustCreditsUseCase FIFO edge cases."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    db = FakeOrdersDatabase()
    user_id = "usr_10c"
    db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=3,
        held_credits=0,
        welcome_granted=True,
        created_at=now,
        updated_at=now,
    )
    db.lots["grt_a"] = CreditLot(
        id="grt_a",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=now + timedelta(days=1),
        created_at=now - timedelta(days=1),
    )
    db.lots["grt_b"] = CreditLot(
        id="grt_b",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=2,
        remaining_credits=2,
        expires_at=None,
        created_at=now - timedelta(days=2),
    )
    db.service_orders["srv_deliv"] = ServiceOrder(
        id="srv_deliv",
        user_id=user_id,
        hold_id=None,
        action_type="post_confirm_edit",
        status=ServiceOrderStatus.DELIVERED,
        original_credits=1,
        discount_credits=0,
        final_credits=1,
        created_at=now,
        updated_at=now,
    )
    db.service_orders["srv_held"] = ServiceOrder(
        id="srv_held",
        user_id=user_id,
        hold_id="hld_1",
        action_type="deep_question",
        status=ServiceOrderStatus.HELD,
        original_credits=1,
        discount_credits=0,
        final_credits=1,
        created_at=now,
        updated_at=now,
    )

    rev_uc = ReverseServiceOrderUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        clock=lambda: now,
    )
    adj_uc = AdjustCreditsUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        clock=lambda: now,
    )

    # Reverse DELIVERED direct-spend order -> hold_id=None in credits.released
    rev = await rev_uc.execute(
        ReverseServiceOrderCommand(
            service_order_id="srv_deliv",
            reason="Support reversal",
            operator_id="ops_dev",
            idempotency_key="idem-rev-10c",
            emit_released_signal=True,
            trace_id="trc_10c",
        )
    )
    assert rev.status == ServiceOrderStatus.REVERSED.value
    assert rev.credits_restored == 1
    assert rev.available_credits == 4
    released_events = [
        e for e in db.outbox.values() if e.event_type == "credits.released"
    ]
    assert len(released_events) == 1
    assert released_events[0].payload_json["hold_id"] is None
    assert released_events[0].payload_json["release_reason"] == "admin_refund"

    # Non-DELIVERED returns 409
    with pytest.raises(DomainError) as exc_held:
        await rev_uc.execute(
            ReverseServiceOrderCommand(
                service_order_id="srv_held",
                reason="Invalid reversal",
                operator_id="ops_dev",
                idempotency_key="idem-rev-held",
                trace_id="trc_10c",
            )
        )
    assert exc_held.value.http_status == 409

    # Negative adjustment FIFO: drains grt_a (1->0) then grt_b (2->1)
    adj_neg = await adj_uc.execute(
        AdjustCreditsCommand(
            user_id=user_id,
            credits_delta=-2,
            reason="Clawback",
            operator_id="ops_dev",
            idempotency_key="idem-adj-neg",
            trace_id="trc_10c",
        )
    )
    assert adj_neg.available_credits == 2
    assert db.lots["grt_a"].remaining_credits == 0
    assert db.lots["grt_b"].remaining_credits == 1

    # Over-deduct raises InsufficientCreditsError
    with pytest.raises(InsufficientCreditsError):
        await adj_uc.execute(
            AdjustCreditsCommand(
                user_id=user_id,
                credits_delta=-99,
                reason="Too much",
                operator_id="ops_dev",
                idempotency_key="idem-adj-over",
                trace_id="trc_10c",
            )
        )


async def test_1_6b_10d_expiry_use_cases_including_zero_due_noop() -> None:
    """1.6b#10(d): ExpireStaleClaimsAndOrdersUseCase & ExpireCreditLotsUseCase."""
    now = datetime(2026, 12, 26, 13, 0, tzinfo=UTC)
    db = FakeOrdersDatabase()

    exp_claims_uc = ExpireStaleClaimsAndOrdersUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        clock=lambda: now,
    )
    exp_lots_uc = ExpireCreditLotsUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        clock=lambda: now,
    )

    # 0-due no-op
    noop_claims = await exp_claims_uc.execute()
    assert noop_claims.expired_claims_count == 0
    assert noop_claims.expired_orders_count == 0
    noop_lots = await exp_lots_uc.execute()
    assert noop_lots.expired_lots_count == 0
    assert noop_lots.expired_credits_total == 0

    # Seed expired claim, expired order, and expired lot
    user_id = "usr_10d"
    db.wallets[user_id] = UserWallet(
        user_id=user_id,
        available_credits=3,
        held_credits=0,
        welcome_granted=True,
        created_at=now - timedelta(days=5),
        updated_at=now - timedelta(days=5),
    )
    db.lots["grt_exp"] = CreditLot(
        id="grt_exp",
        user_id=user_id,
        source_type=GrantSourceType.ADMIN_BONUS,
        initial_credits=2,
        remaining_credits=2,
        expires_at=now - timedelta(minutes=1),
        created_at=now - timedelta(days=5),
    )
    db.lots["grt_keep"] = CreditLot(
        id="grt_keep",
        user_id=user_id,
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=None,
        created_at=now - timedelta(days=5),
    )
    db.payment_orders["ord_claim_exp"] = PaymentOrder(
        id="ord_claim_exp",
        reference_code="SM-EXP1",
        user_id=user_id,
        pack_id="pack_1_question",
        credits_to_grant=1,
        original_amount_minor=4900,
        discount_amount_minor=0,
        final_amount_minor=4900,
        payment_mode=PaymentMode.MANUAL_UPI.value,
        status=PaymentOrderStatus.PENDING_VERIFICATION,
        created_at=now - timedelta(hours=73),
        updated_at=now - timedelta(hours=73),
    )
    db.manual_claims["clm_exp"] = ManualPaymentClaim(
        id="clm_exp",
        order_id="ord_claim_exp",
        user_id=user_id,
        utr_normalized="UTR111222333444",
        status=ManualClaimStatus.PENDING_VERIFICATION,
        expires_at=now - timedelta(minutes=5),
        created_at=now - timedelta(hours=73),
        updated_at=now - timedelta(hours=73),
    )
    db.payment_orders["ord_rzp_stale"] = PaymentOrder(
        id="ord_rzp_stale",
        reference_code="SM-EXP2",
        user_id=user_id,
        pack_id="pack_1_question",
        credits_to_grant=1,
        original_amount_minor=4900,
        discount_amount_minor=0,
        final_amount_minor=4900,
        payment_mode=PaymentMode.RAZORPAY.value,
        status=PaymentOrderStatus.AWAITING_PAYMENT,
        link_expires_at=now - timedelta(minutes=1),
        created_at=now - timedelta(hours=2),
        updated_at=now - timedelta(hours=2),
    )

    res_claims = await exp_claims_uc.execute()
    assert res_claims.expired_claims_count == 1
    assert res_claims.expired_orders_count >= 1
    assert db.manual_claims["clm_exp"].status == ManualClaimStatus.EXPIRED
    assert db.payment_orders["ord_claim_exp"].status == PaymentOrderStatus.EXPIRED
    assert db.payment_orders["ord_rzp_stale"].status == PaymentOrderStatus.EXPIRED

    res_lots = await exp_lots_uc.execute()
    assert res_lots.expired_lots_count == 1
    assert res_lots.expired_credits_total == 2
    assert db.lots["grt_exp"].remaining_credits == 0
    assert db.lots["grt_keep"].remaining_credits == 1
    assert db.wallets[user_id].available_credits == 1


async def test_1_6b_10e_anonymize_deterministic_hash_and_guards() -> None:
    """1.6b#10(e): AnonymizeUserFinancialsUseCase deterministic hash & guards."""
    now = datetime(2026, 12, 26, 14, 0, tzinfo=UTC)
    salt = "unit-anon-salt-10e"
    db = FakeOrdersDatabase()

    # Clean user
    uid = "usr_anon_unit"
    db.wallets[uid] = UserWallet(
        user_id=uid,
        available_credits=2,
        held_credits=0,
        welcome_granted=True,
        created_at=now,
        updated_at=now,
    )
    # User with active hold
    uid_hold = "usr_active_hold_unit"
    db.wallets[uid_hold] = UserWallet(
        user_id=uid_hold,
        available_credits=0,
        held_credits=1,
        welcome_granted=True,
        created_at=now,
        updated_at=now,
    )
    db.holds["hld_active_unit"] = CreditHold(
        id="hld_active_unit",
        user_id=uid_hold,
        service_order_id="srv_active_unit",
        action_type="deep_question",
        credits_held=1,
        lot_allocations_json=[],
        status=CreditHoldStatus.ACTIVE,
        last_heartbeat_at=now,
        expires_at=now + timedelta(minutes=15),
        created_at=now,
        updated_at=now,
    )

    uc = AnonymizeUserFinancialsUseCase(
        lambda: FakeOrdersUnitOfWork(db),
        anonymization_salt=salt,
        clock=lambda: now,
    )

    expected_anon = "anon_" + hashlib.sha256(f"{salt}:{uid}".encode()).hexdigest()[:16]
    res = await uc.execute(AnonymizeUserCommand(user_id=uid, force=False))
    assert res.anonymized_user_id == expected_anon
    assert uid not in db.wallets
    assert expected_anon in db.wallets
    assert db.wallets[expected_anon].is_anonymized is True

    # Guard rejects active hold when force=False
    with pytest.raises(DomainError):
        await uc.execute(AnonymizeUserCommand(user_id=uid_hold, force=False))
    assert uid_hold in db.wallets

    # force=True proceeds
    res_forced = await uc.execute(AnonymizeUserCommand(user_id=uid_hold, force=True))
    assert res_forced.anonymized_user_id.startswith("anon_")
    assert uid_hold not in db.wallets


async def test_1_6b_10f_worker_runner_lifecycle_and_task_registration() -> None:
    """1.6b#10(f): OrdersWorkerRunner registers 1.6b expiry tasks and stops cleanly."""
    db = FakeOrdersDatabase()
    alerts = FakeAlertSink()
    uow_factory = lambda: FakeOrdersUnitOfWork(db)  # noqa: E731

    runner = OrdersWorkerRunner(
        release_orphan_holds=ReleaseOrphanHoldsUseCase(uow_factory, alert_sink=alerts),
        dispatch_outbox=DispatchOutboxBatchUseCase(
            uow_factory, FakeBrainCallbackClient(), alert_sink=alerts
        ),
        process_webhook_jobs=ProcessWebhookJobUseCase(uow_factory, alert_sink=alerts),
        expire_stale_claims_and_orders=ExpireStaleClaimsAndOrdersUseCase(uow_factory),
        expire_credit_lots=ExpireCreditLotsUseCase(uow_factory),
        orphan_sweep_interval_sec=3600.0,
        outbox_poll_interval_sec=3600.0,
        webhook_retry_interval_sec=3600.0,
        claim_expiry_interval_sec=3600.0,
        lot_expiry_interval_sec=3600.0,
    )
    runner.start()
    try:
        await asyncio.sleep(0.02)
        task_names = {t.get_name() for t in runner._tasks}
        assert len(task_names) >= 5
        assert any("claim" in name for name in task_names)
        assert any("lot" in name or "credit" in name for name in task_names)
    finally:
        await runner.stop()
    assert runner._tasks == []
