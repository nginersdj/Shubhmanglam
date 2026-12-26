"""Manual UPI claim submission, approval, rejection, and expiry use cases."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from shared.alerts import AlertPayload, AlertSink
from shared.ids import generate_id

from orders_payments.application._helpers import (
    ensure_service_enabled,
    grant_purchase_credits_for_order,
    require_non_empty,
    utc_now,
)
from orders_payments.application.dto import (
    ApproveManualClaimCommand,
    ApproveManualClaimResult,
    ExpireStaleClaimsAndOrdersResult,
    RejectManualClaimCommand,
    RejectManualClaimResult,
    SubmitManualClaimCommand,
    SubmitManualClaimResult,
)
from orders_payments.domain.approval_token import sign_approval_token
from orders_payments.domain.entities import (
    ManualClaimStatus,
    ManualPaymentClaim,
    PaymentMode,
    PaymentOrderStatus,
)
from orders_payments.domain.errors import (
    DuplicateClaimOrUtrError,
    InvalidInputError,
    ResourceNotFoundError,
)
from orders_payments.domain.state_machine import (
    assert_manual_claim_transition,
    assert_payment_order_transition,
)
from orders_payments.domain.upi_link import normalize_and_validate_utr
from orders_payments.ports.repositories import OrdersUnitOfWork


class SubmitManualClaimUseCase:
    """Submit a Manual UPI UTR claim with idempotency, uniqueness & signed ops links."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        approval_token_secret: str = "",
        public_admin_base_url: str = "http://localhost:8006",
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._approval_token_secret = approval_token_secret
        self._public_admin_base_url = public_admin_base_url.rstrip("/")
        self._alert_sink = alert_sink
        self._clock = clock or utc_now

    async def execute(
        self, command: SubmitManualClaimCommand
    ) -> SubmitManualClaimResult:
        user_id = require_non_empty(command.user_id, "user_id")
        utr_normalized = normalize_and_validate_utr(command.utr)
        now = self._clock()

        alert_to_emit: AlertPayload | None = None
        duplicate_error: DuplicateClaimOrUtrError | None = None

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)

            existing_utr = await uow.manual_claims.find_active_by_utr(utr_normalized)
            if existing_utr is not None:
                if (
                    existing_utr.user_id == user_id
                    and existing_utr.status == ManualClaimStatus.PENDING_VERIFICATION
                ):
                    return SubmitManualClaimResult(
                        claim_id=existing_utr.id,
                        order_id=existing_utr.order_id,
                        status=existing_utr.status.value,
                        utr_normalized=existing_utr.utr_normalized,
                        expires_at=existing_utr.expires_at,
                        idempotent_replay=True,
                    )
                if existing_utr.user_id != user_id:
                    alert_to_emit = AlertPayload(
                        service="orders-payments",
                        severity="critical",
                        category="duplicate_utr_cross_user",
                        message="UTR submitted by another user",
                        context={
                            "user_id": user_id,
                            "order_id": command.order_id,
                            "existing_claim_id": existing_utr.id,
                            "utr_normalized": utr_normalized,
                        },
                    )
                duplicate_error = DuplicateClaimOrUtrError(
                    "UTR is already associated with an active manual claim"
                )
            else:
                expiry_hours = int(
                    await uow.config.get_value("manual_claim_expiry_hours", 72)
                )
                if command.order_id is not None and command.order_id.strip():
                    order = await uow.payment_orders.get_for_update(
                        command.order_id.strip()
                    )
                    if order is None or order.user_id != user_id:
                        raise InvalidInputError("Payment order not found for this user")
                    if order.payment_mode != PaymentMode.MANUAL_UPI.value:
                        raise InvalidInputError(
                            "Manual claims are only allowed for manual_upi orders"
                        )
                    if order.status != PaymentOrderStatus.AWAITING_PAYMENT:
                        raise InvalidInputError(
                            f"Payment order is not awaiting payment "
                            f"(status={order.status.value})"
                        )
                else:
                    find_latest = (
                        uow.payment_orders.find_latest_awaiting_manual_upi_for_update
                    )
                    order = await find_latest(
                        user_id,
                        created_after=now - timedelta(hours=expiry_hours),
                    )
                    if order is None:
                        raise InvalidInputError(
                            "No awaiting manual_upi payment order found for user"
                        )

                existing_order_claim = await uow.manual_claims.find_active_by_order(
                    order.id
                )
                if existing_order_claim is not None:
                    raise InvalidInputError(
                        "An active manual claim already exists for this order"
                    )

                expires_at = now + timedelta(hours=expiry_hours)
                claim = ManualPaymentClaim(
                    id=generate_id("clm_"),
                    order_id=order.id,
                    user_id=user_id,
                    utr_normalized=utr_normalized,
                    status=ManualClaimStatus.PENDING_VERIFICATION,
                    expires_at=expires_at,
                    created_at=now,
                    updated_at=now,
                )
                await uow.manual_claims.add(claim)

                assert_payment_order_transition(
                    order.status, PaymentOrderStatus.PENDING_VERIFICATION
                )
                order.status = PaymentOrderStatus.PENDING_VERIFICATION
                order.updated_at = now
                await uow.payment_orders.save(order)
                await uow.commit()

                approve_url: str | None = None
                reject_url: str | None = None
                if self._approval_token_secret:
                    approve_tok = sign_approval_token(
                        claim_id=claim.id,
                        action="approve",
                        expires_at=expires_at,
                        secret=self._approval_token_secret,
                    )
                    reject_tok = sign_approval_token(
                        claim_id=claim.id,
                        action="reject",
                        expires_at=expires_at,
                        secret=self._approval_token_secret,
                    )
                    approve_url = (
                        f"{self._public_admin_base_url}"
                        f"/v1/admin/manual-claims/{claim.id}/approve"
                        f"?token={approve_tok}"
                    )
                    reject_url = (
                        f"{self._public_admin_base_url}"
                        f"/v1/admin/manual-claims/{claim.id}/reject"
                        f"?token={reject_tok}"
                    )

                alert_to_emit = AlertPayload(
                    service="orders-payments",
                    severity="info",
                    category="manual_claim_pending",
                    message=(
                        f"Manual UPI claim {claim.id} pending verification "
                        f"for order {order.id}"
                    ),
                    context={
                        "claim_id": claim.id,
                        "order_id": order.id,
                        "user_id": user_id,
                        "utr_normalized": utr_normalized,
                        "amount_minor": order.final_amount_minor,
                        "currency": order.currency,
                        "expires_at": expires_at.isoformat(),
                        "approve_url": approve_url,
                        "reject_url": reject_url,
                    },
                )
                result = SubmitManualClaimResult(
                    claim_id=claim.id,
                    order_id=order.id,
                    status=claim.status.value,
                    utr_normalized=claim.utr_normalized,
                    expires_at=claim.expires_at,
                    idempotent_replay=False,
                )

        if alert_to_emit is not None and self._alert_sink is not None:
            await self._alert_sink.emit(alert_to_emit)
        if duplicate_error is not None:
            raise duplicate_error

        return result


class ApproveManualClaimUseCase:
    """Approve a PENDING_VERIFICATION manual UPI claim and grant credits atomically."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        alert_sink: AlertSink | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._alert_sink = alert_sink
        self._clock = clock or utc_now

    async def execute(
        self, command: ApproveManualClaimCommand
    ) -> ApproveManualClaimResult:
        claim_id = require_non_empty(command.claim_id, "claim_id")
        operator_id = require_non_empty(command.operator_id, "operator_id")
        trace_id = command.trace_id or generate_id("trc_")
        now = self._clock()

        async with self._uow_factory() as uow:
            claim = await uow.manual_claims.get_for_update(claim_id)
            if claim is None:
                raise ResourceNotFoundError(f"Manual claim {claim_id} not found")
            if claim.status != ManualClaimStatus.PENDING_VERIFICATION:
                raise InvalidInputError(
                    f"Manual claim {claim_id} cannot be approved from "
                    f"status={claim.status.value}"
                )

            # Lock payment_orders before user_wallets (deadlock prevention).
            order = await uow.payment_orders.get_for_update(claim.order_id)
            if order is None:
                raise ResourceNotFoundError(f"Payment order {claim.order_id} not found")
            if order.status != PaymentOrderStatus.PENDING_VERIFICATION:
                raise InvalidInputError(
                    f"Payment order {order.id} cannot be approved from "
                    f"status={order.status.value}"
                )

            wallet = await grant_purchase_credits_for_order(
                uow,
                order=order,
                actor=operator_id,
                reason=f"Manual UPI claim {claim.id} approved",
                metadata_json={
                    "claim_id": claim.id,
                    "utr_normalized": claim.utr_normalized,
                },
                verification_source="manual_admin",
                verified_by=operator_id,
                provider_payment_id=None,
                trace_id=trace_id,
                now=now,
            )

            assert_manual_claim_transition(claim.status, ManualClaimStatus.APPROVED)
            claim.status = ManualClaimStatus.APPROVED
            claim.operator_id = operator_id
            claim.operator_note = command.note
            claim.decided_at = now
            claim.updated_at = now
            await uow.manual_claims.save(claim)

            await uow.commit()
            return ApproveManualClaimResult(
                claim_id=claim.id,
                order_id=order.id,
                status=claim.status.value,
                credits_granted=order.credits_to_grant,
                new_available_balance=wallet.available_credits,
            )


class RejectManualClaimUseCase:
    """Reject a PENDING_VERIFICATION manual UPI claim and free the UTR."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    async def execute(
        self, command: RejectManualClaimCommand
    ) -> RejectManualClaimResult:
        claim_id = require_non_empty(command.claim_id, "claim_id")
        operator_id = require_non_empty(command.operator_id, "operator_id")
        now = self._clock()

        async with self._uow_factory() as uow:
            claim = await uow.manual_claims.get_for_update(claim_id)
            if claim is None:
                raise ResourceNotFoundError(f"Manual claim {claim_id} not found")
            if claim.status != ManualClaimStatus.PENDING_VERIFICATION:
                raise InvalidInputError(
                    f"Manual claim {claim_id} cannot be rejected from "
                    f"status={claim.status.value}"
                )

            order = await uow.payment_orders.get_for_update(claim.order_id)
            if order is None:
                raise ResourceNotFoundError(f"Payment order {claim.order_id} not found")
            if order.status != PaymentOrderStatus.PENDING_VERIFICATION:
                raise InvalidInputError(
                    f"Payment order {order.id} cannot be rejected from "
                    f"status={order.status.value}"
                )

            assert_manual_claim_transition(claim.status, ManualClaimStatus.REJECTED)
            claim.status = ManualClaimStatus.REJECTED
            claim.operator_id = operator_id
            claim.operator_note = command.note
            claim.decided_at = now
            claim.updated_at = now
            await uow.manual_claims.save(claim)

            assert_payment_order_transition(order.status, PaymentOrderStatus.REJECTED)
            order.status = PaymentOrderStatus.REJECTED
            order.updated_at = now
            await uow.payment_orders.save(order)

            await uow.commit()
            return RejectManualClaimResult(
                claim_id=claim.id,
                order_id=order.id,
                status=claim.status.value,
            )


class ExpireStaleClaimsAndOrdersUseCase:
    """5m worker sweep expiring past-due manual claims and stale awaiting orders."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    async def execute(self, *, limit: int = 100) -> ExpireStaleClaimsAndOrdersResult:
        now = self._clock()
        expired_claims_count = 0
        expired_orders_count = 0

        async with self._uow_factory() as uow:
            expiry_hours = int(
                await uow.config.get_value("manual_claim_expiry_hours", 72)
            )
            manual_upi_cutoff = now - timedelta(hours=expiry_hours)

            due_claims = await uow.manual_claims.list_expired_pending_for_update(
                now=now, limit=limit
            )
            for claim in due_claims:
                assert_manual_claim_transition(claim.status, ManualClaimStatus.EXPIRED)
                claim.status = ManualClaimStatus.EXPIRED
                claim.decided_at = now
                claim.updated_at = now
                await uow.manual_claims.save(claim)
                expired_claims_count += 1

                order = await uow.payment_orders.get_for_update(claim.order_id)
                if (
                    order is not None
                    and order.status == PaymentOrderStatus.PENDING_VERIFICATION
                ):
                    assert_payment_order_transition(
                        order.status, PaymentOrderStatus.EXPIRED
                    )
                    order.status = PaymentOrderStatus.EXPIRED
                    order.updated_at = now
                    await uow.payment_orders.save(order)
                    expired_orders_count += 1

            stale_orders = (
                await uow.payment_orders.list_expired_awaiting_payment_for_update(
                    now=now,
                    manual_upi_cutoff=manual_upi_cutoff,
                    limit=limit,
                )
            )
            for order in stale_orders:
                assert_payment_order_transition(
                    order.status, PaymentOrderStatus.EXPIRED
                )
                order.status = PaymentOrderStatus.EXPIRED
                order.updated_at = now
                await uow.payment_orders.save(order)
                expired_orders_count += 1

            await uow.commit()

        return ExpireStaleClaimsAndOrdersResult(
            expired_claims_count=expired_claims_count,
            expired_orders_count=expired_orders_count,
        )
