"""Unit tests for entitlement pipeline, FIFO rules, and state machines."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from orders_payments.domain.entities import (
    ActionType,
    CreditHoldStatus,
    CreditLot,
    GrantSourceType,
    ManualClaimStatus,
    PaymentOrderStatus,
    ServiceOrderStatus,
)
from orders_payments.domain.entitlement_pipeline import (
    DailyPassStubStep,
    EntitlementContext,
    EntitlementDecision,
    EntitlementPipeline,
    WalletBalanceStep,
)
from orders_payments.domain.ledger_rules import allocate_fifo_lots
from orders_payments.domain.state_machine import (
    assert_credit_hold_transition,
    assert_manual_claim_transition,
    assert_payment_order_transition,
    assert_service_order_transition,
)
from shared.errors import DomainError


class _ActiveDailyPassStep:
    """Test double simulating a future active daily pass entitlement step."""

    def evaluate(self, ctx: EntitlementContext) -> EntitlementDecision | None:
        return EntitlementDecision(
            eligible=True,
            credits_required=0,
            shortfall_credits=0,
        )


def test_1_5a_02_entitlement_pipeline_default_and_active_pass_short_circuit() -> None:
    """1.5a#02: DailyPassStubStep passes through; active pass step short-circuits."""
    ctx = EntitlementContext(
        user_id="usr_01960000-0000-7000-8000-000000000001",
        action_type=ActionType.DEEP_QUESTION,
        credits_required=1,
        available_credits=0,
        held_credits=0,
    )

    # (a) Default v1 pipeline: DailyPassStubStep -> WalletBalanceStep
    default_pipeline = EntitlementPipeline([DailyPassStubStep(), WalletBalanceStep()])
    default_decision = default_pipeline.evaluate(ctx)
    assert default_decision.eligible is False
    assert default_decision.credits_required == 1
    assert default_decision.shortfall_credits == 1

    # (b) Active pass step short-circuits with eligible=True, credits_required=0
    pass_pipeline = EntitlementPipeline([_ActiveDailyPassStep(), WalletBalanceStep()])
    pass_decision = pass_pipeline.evaluate(ctx)
    assert pass_decision.eligible is True
    assert pass_decision.credits_required == 0
    assert pass_decision.shortfall_credits == 0


def test_1_5a_08_fifo_lot_allocation_skips_expired_and_orders_nulls_last() -> None:
    """1.5a#08: FIFO allocator skips expired lots and consumes oldest-expiring first."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    lot_expired = CreditLot(
        id="grt_expired",
        user_id="usr_1",
        source_type=GrantSourceType.PURCHASE,
        initial_credits=5,
        remaining_credits=5,
        expires_at=now - timedelta(days=1),
        created_at=now - timedelta(days=10),
    )
    lot_c_no_expiry = CreditLot(
        id="grt_c_none",
        user_id="usr_1",
        source_type=GrantSourceType.WELCOME,
        initial_credits=2,
        remaining_credits=2,
        expires_at=None,
        created_at=now - timedelta(days=20),
    )
    lot_b_10d = CreditLot(
        id="grt_b_10d",
        user_id="usr_1",
        source_type=GrantSourceType.PURCHASE,
        initial_credits=2,
        remaining_credits=2,
        expires_at=now + timedelta(days=10),
        created_at=now - timedelta(days=2),
    )
    lot_a_tomorrow = CreditLot(
        id="grt_a_tomorrow",
        user_id="usr_1",
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=now + timedelta(days=1),
        created_at=now - timedelta(days=1),
    )

    # Pass unsorted to ensure allocator enforces (expires_at ASC NULLS LAST, created_at)
    allocations = allocate_fifo_lots(
        [lot_c_no_expiry, lot_expired, lot_b_10d, lot_a_tomorrow],
        credits_needed=2,
        now=now,
    )

    assert [(a.lot_id, a.credits_taken) for a in allocations] == [
        ("grt_a_tomorrow", 1),
        ("grt_b_10d", 1),
    ]

    # Tie-breaker check: same expires_at -> earlier created_at first
    lot_tie_older = CreditLot(
        id="grt_tie_older",
        user_id="usr_1",
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=now + timedelta(days=5),
        created_at=now - timedelta(hours=5),
    )
    lot_tie_newer = CreditLot(
        id="grt_tie_newer",
        user_id="usr_1",
        source_type=GrantSourceType.PURCHASE,
        initial_credits=1,
        remaining_credits=1,
        expires_at=now + timedelta(days=5),
        created_at=now - timedelta(hours=1),
    )
    tie_allocations = allocate_fifo_lots(
        [lot_tie_newer, lot_tie_older],
        credits_needed=1,
        now=now,
    )
    assert [(a.lot_id, a.credits_taken) for a in tie_allocations] == [
        ("grt_tie_older", 1),
    ]


def test_1_5a_16_state_machine_valid_and_disallowed_transitions() -> None:
    """1.5a#16: CreditHold, ServiceOrder, PaymentOrder, and ManualClaim transitions."""
    # CreditHold valid
    assert_credit_hold_transition(CreditHoldStatus.ACTIVE, CreditHoldStatus.ACTIVE)
    assert_credit_hold_transition(CreditHoldStatus.ACTIVE, CreditHoldStatus.COMMITTED)
    assert_credit_hold_transition(CreditHoldStatus.ACTIVE, CreditHoldStatus.RELEASED)
    assert_credit_hold_transition(
        CreditHoldStatus.ACTIVE, CreditHoldStatus.EXPIRED_RELEASED
    )
    # CreditHold invalid
    for h_src, h_dst in [
        (CreditHoldStatus.COMMITTED, CreditHoldStatus.RELEASED),
        (CreditHoldStatus.RELEASED, CreditHoldStatus.COMMITTED),
        (CreditHoldStatus.EXPIRED_RELEASED, CreditHoldStatus.ACTIVE),
    ]:
        with pytest.raises(DomainError):
            assert_credit_hold_transition(h_src, h_dst)

    # ServiceOrder valid
    assert_service_order_transition(
        ServiceOrderStatus.HELD, ServiceOrderStatus.PREPARING
    )
    assert_service_order_transition(
        ServiceOrderStatus.HELD, ServiceOrderStatus.DELIVERED
    )
    assert_service_order_transition(
        ServiceOrderStatus.PREPARING, ServiceOrderStatus.DELIVERED
    )
    assert_service_order_transition(
        ServiceOrderStatus.HELD, ServiceOrderStatus.RELEASED
    )
    assert_service_order_transition(
        ServiceOrderStatus.PREPARING, ServiceOrderStatus.RELEASED
    )
    assert_service_order_transition(
        ServiceOrderStatus.DELIVERED, ServiceOrderStatus.REVERSED
    )
    # ServiceOrder invalid
    for s_src, s_dst in [
        (ServiceOrderStatus.RELEASED, ServiceOrderStatus.DELIVERED),
        (ServiceOrderStatus.REVERSED, ServiceOrderStatus.DELIVERED),
        (ServiceOrderStatus.DELIVERED, ServiceOrderStatus.RELEASED),
    ]:
        with pytest.raises(DomainError):
            assert_service_order_transition(s_src, s_dst)

    # PaymentOrder valid
    assert_payment_order_transition(
        PaymentOrderStatus.CREATED, PaymentOrderStatus.AWAITING_PAYMENT
    )
    assert_payment_order_transition(
        PaymentOrderStatus.CREATED, PaymentOrderStatus.EXPIRED
    )
    assert_payment_order_transition(
        PaymentOrderStatus.AWAITING_PAYMENT, PaymentOrderStatus.PAID
    )
    assert_payment_order_transition(
        PaymentOrderStatus.AWAITING_PAYMENT, PaymentOrderStatus.PENDING_VERIFICATION
    )
    assert_payment_order_transition(
        PaymentOrderStatus.AWAITING_PAYMENT, PaymentOrderStatus.EXPIRED
    )
    assert_payment_order_transition(
        PaymentOrderStatus.PENDING_VERIFICATION, PaymentOrderStatus.PAID
    )
    assert_payment_order_transition(
        PaymentOrderStatus.PENDING_VERIFICATION, PaymentOrderStatus.REJECTED
    )
    assert_payment_order_transition(
        PaymentOrderStatus.PENDING_VERIFICATION, PaymentOrderStatus.EXPIRED
    )
    assert_payment_order_transition(
        PaymentOrderStatus.PAID, PaymentOrderStatus.REFUNDED
    )
    # PaymentOrder invalid (including EXPIRED -> PAID per D-021)
    for p_src, p_dst in [
        (PaymentOrderStatus.EXPIRED, PaymentOrderStatus.PAID),
        (PaymentOrderStatus.REJECTED, PaymentOrderStatus.PAID),
        (PaymentOrderStatus.REFUNDED, PaymentOrderStatus.PAID),
        (PaymentOrderStatus.PAID, PaymentOrderStatus.EXPIRED),
    ]:
        with pytest.raises(DomainError):
            assert_payment_order_transition(p_src, p_dst)

    # ManualPaymentClaim valid
    assert_manual_claim_transition(
        ManualClaimStatus.PENDING_VERIFICATION, ManualClaimStatus.APPROVED
    )
    assert_manual_claim_transition(
        ManualClaimStatus.PENDING_VERIFICATION, ManualClaimStatus.REJECTED
    )
    assert_manual_claim_transition(
        ManualClaimStatus.PENDING_VERIFICATION, ManualClaimStatus.EXPIRED
    )
    # ManualPaymentClaim invalid
    for c_src, c_dst in [
        (ManualClaimStatus.APPROVED, ManualClaimStatus.REJECTED),
        (ManualClaimStatus.EXPIRED, ManualClaimStatus.APPROVED),
        (ManualClaimStatus.REJECTED, ManualClaimStatus.APPROVED),
    ]:
        with pytest.raises(DomainError):
            assert_manual_claim_transition(c_src, c_dst)
