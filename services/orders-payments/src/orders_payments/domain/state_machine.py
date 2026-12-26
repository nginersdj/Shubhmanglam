"""Explicit state machine transition guards for orders-payments."""

from __future__ import annotations

from orders_payments.domain.entities import (
    CreditHoldStatus,
    ManualClaimStatus,
    PaymentOrderStatus,
    ServiceOrderStatus,
)
from orders_payments.domain.errors import InvalidStateTransitionError

_CREDIT_HOLD_TRANSITIONS: dict[CreditHoldStatus, frozenset[CreditHoldStatus]] = {
    CreditHoldStatus.ACTIVE: frozenset(
        {
            CreditHoldStatus.ACTIVE,
            CreditHoldStatus.COMMITTED,
            CreditHoldStatus.RELEASED,
            CreditHoldStatus.EXPIRED_RELEASED,
        }
    ),
    CreditHoldStatus.COMMITTED: frozenset(),
    CreditHoldStatus.RELEASED: frozenset(),
    CreditHoldStatus.EXPIRED_RELEASED: frozenset(),
}

_SERVICE_ORDER_TRANSITIONS: dict[ServiceOrderStatus, frozenset[ServiceOrderStatus]] = {
    ServiceOrderStatus.HELD: frozenset(
        {
            ServiceOrderStatus.PREPARING,
            ServiceOrderStatus.DELIVERED,
            ServiceOrderStatus.RELEASED,
        }
    ),
    ServiceOrderStatus.PREPARING: frozenset(
        {
            ServiceOrderStatus.DELIVERED,
            ServiceOrderStatus.RELEASED,
        }
    ),
    ServiceOrderStatus.DELIVERED: frozenset({ServiceOrderStatus.REVERSED}),
    ServiceOrderStatus.RELEASED: frozenset(),
    ServiceOrderStatus.REVERSED: frozenset(),
}

# Note: EXPIRED -> PAID is explicitly forbidden per D-021.
_PAYMENT_ORDER_TRANSITIONS: dict[PaymentOrderStatus, frozenset[PaymentOrderStatus]] = {
    PaymentOrderStatus.CREATED: frozenset(
        {
            PaymentOrderStatus.AWAITING_PAYMENT,
            PaymentOrderStatus.EXPIRED,
        }
    ),
    PaymentOrderStatus.AWAITING_PAYMENT: frozenset(
        {
            PaymentOrderStatus.PAID,
            PaymentOrderStatus.PENDING_VERIFICATION,
            PaymentOrderStatus.EXPIRED,
        }
    ),
    PaymentOrderStatus.PENDING_VERIFICATION: frozenset(
        {
            PaymentOrderStatus.PAID,
            PaymentOrderStatus.REJECTED,
            PaymentOrderStatus.EXPIRED,
        }
    ),
    PaymentOrderStatus.PAID: frozenset({PaymentOrderStatus.REFUNDED}),
    PaymentOrderStatus.REJECTED: frozenset(),
    PaymentOrderStatus.EXPIRED: frozenset(),
    PaymentOrderStatus.REFUNDED: frozenset(),
}

_MANUAL_CLAIM_TRANSITIONS: dict[ManualClaimStatus, frozenset[ManualClaimStatus]] = {
    ManualClaimStatus.PENDING_VERIFICATION: frozenset(
        {
            ManualClaimStatus.APPROVED,
            ManualClaimStatus.REJECTED,
            ManualClaimStatus.EXPIRED,
        }
    ),
    ManualClaimStatus.APPROVED: frozenset(),
    ManualClaimStatus.REJECTED: frozenset(),
    ManualClaimStatus.EXPIRED: frozenset(),
}


def assert_credit_hold_transition(
    current: CreditHoldStatus,
    target: CreditHoldStatus,
) -> None:
    if target not in _CREDIT_HOLD_TRANSITIONS[current]:
        raise InvalidStateTransitionError("CreditHold", current.value, target.value)


def assert_service_order_transition(
    current: ServiceOrderStatus,
    target: ServiceOrderStatus,
) -> None:
    if target not in _SERVICE_ORDER_TRANSITIONS[current]:
        raise InvalidStateTransitionError("ServiceOrder", current.value, target.value)


def assert_payment_order_transition(
    current: PaymentOrderStatus,
    target: PaymentOrderStatus,
) -> None:
    if target not in _PAYMENT_ORDER_TRANSITIONS[current]:
        raise InvalidStateTransitionError("PaymentOrder", current.value, target.value)


def assert_manual_claim_transition(
    current: ManualClaimStatus,
    target: ManualClaimStatus,
) -> None:
    if target not in _MANUAL_CLAIM_TRANSITIONS[current]:
        raise InvalidStateTransitionError(
            "ManualPaymentClaim", current.value, target.value
        )
