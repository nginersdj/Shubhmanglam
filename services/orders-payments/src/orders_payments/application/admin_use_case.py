"""Admin refunds, service-order reversals, credit adjustments, config, and metrics."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from shared.ids import generate_id

from orders_payments.application._helpers import (
    allocate_and_debit_fifo_lots,
    lock_or_create_wallet,
    replay_idempotency,
    require_non_empty,
    save_idempotency_200,
    utc_now,
)
from orders_payments.application.dto import (
    AdjustCreditsCommand,
    AdjustCreditsResult,
    AdminMetricsResult,
    MoneyDTO,
    PatchConfigCommand,
    RefundPaymentOrderCommand,
    RefundPaymentOrderResult,
    ReverseServiceOrderCommand,
    ReverseServiceOrderResult,
)
from orders_payments.domain.entities import (
    CallbackOutboxEntry,
    CreditLedgerEntry,
    CreditLot,
    GrantSourceType,
    LedgerEntryType,
    OutboxStatus,
    PaymentOrderStatus,
    ServiceOrderStatus,
)
from orders_payments.domain.errors import (
    InvalidInputError,
    RefundIneligibleError,
    ResourceNotFoundError,
)
from orders_payments.domain.ledger_rules import compute_request_hash
from orders_payments.domain.state_machine import (
    assert_payment_order_transition,
    assert_service_order_transition,
)
from orders_payments.ports.repositories import OrdersUnitOfWork

_REFUND_WINDOW_SECONDS = 3600
_ALLOWED_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "service_enabled",
        "active_payment_mode",
        "razorpay_to_manual_fallback",
        "upi_vpa",
        "upi_payee_name",
        "payment_link_reuse_minutes",
        "manual_claim_expiry_hours",
        "hold_orphan_timeout_minutes",
        "hold_max_ceiling_minutes",
        "welcome_credits_amount",
        "free_post_confirm_edits_limit",
    }
)


class RefundPaymentOrderUseCase:
    """Strict 1h / 0-spend PaymentOrder refund policy (D-020)."""

    _OPERATION = "refund_payment_order"

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    @staticmethod
    def _deserialize(data: dict[str, Any]) -> RefundPaymentOrderResult:
        return RefundPaymentOrderResult(
            order_id=str(data["order_id"]),
            status=str(data["status"]),
            credits_revoked=int(data["credits_revoked"]),
            available_credits=int(data["available_credits"]),
            ledger_entry_id=str(data["ledger_entry_id"]),
        )

    async def execute(
        self, command: RefundPaymentOrderCommand
    ) -> RefundPaymentOrderResult:
        order_id = require_non_empty(command.order_id, "order_id")
        reason = require_non_empty(command.reason, "reason")
        operator_id = require_non_empty(command.operator_id, "operator_id")
        idempotency_key = require_non_empty(command.idempotency_key, "idempotency_key")
        now = self._clock()
        request_hash = compute_request_hash({"order_id": order_id, "reason": reason})

        async with self._uow_factory() as uow:
            replayed = await replay_idempotency(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=self._deserialize,
                now=now,
            )
            if replayed is not None:
                return replayed

            order = await uow.payment_orders.get_for_update(order_id)

            replayed = await replay_idempotency(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=self._deserialize,
                now=now,
            )
            if replayed is not None:
                return replayed

            if order is None:
                raise ResourceNotFoundError(f"PaymentOrder {order_id} not found")
            if order.status != PaymentOrderStatus.PAID:
                raise RefundIneligibleError(
                    f"PaymentOrder {order_id} is not PAID (status={order.status.value})"
                )
            if (
                order.paid_at is None
                or (now - order.paid_at).total_seconds() > _REFUND_WINDOW_SECONDS
            ):
                raise RefundIneligibleError(
                    "PaymentOrder refund window (1 hour) has expired"
                )

            wallet = await uow.wallets.get_for_update(order.user_id)
            if wallet is None:
                raise ResourceNotFoundError(
                    f"User wallet not found for user_id={order.user_id}"
                )

            purchase_lot = await uow.wallets.get_purchase_lot_for_update(
                order.user_id, order.id
            )
            if (
                purchase_lot is None
                or purchase_lot.remaining_credits != purchase_lot.initial_credits
                or wallet.available_credits < purchase_lot.initial_credits
            ):
                raise RefundIneligibleError(
                    "Credits from this PaymentOrder have already been used or held"
                )

            credits_revoked = purchase_lot.initial_credits
            purchase_lot.remaining_credits = 0
            await uow.wallets.update_lot(purchase_lot)

            wallet.available_credits -= credits_revoked
            wallet.updated_at = now
            await uow.wallets.save(wallet)

            assert_payment_order_transition(order.status, PaymentOrderStatus.REFUNDED)
            order.status = PaymentOrderStatus.REFUNDED
            order.refund_note = reason
            order.updated_at = now
            await uow.payment_orders.save(order)

            ledger_id = generate_id("ldg_")
            await uow.wallets.append_ledger(
                CreditLedgerEntry(
                    id=ledger_id,
                    user_id=order.user_id,
                    entry_type=LedgerEntryType.REFUND_REVERSAL,
                    credits_delta=-credits_revoked,
                    held_delta=0,
                    balance_available_after=wallet.available_credits,
                    balance_held_after=wallet.held_credits,
                    payment_order_id=order.id,
                    actor=operator_id,
                    reason=reason,
                    metadata_json={"purchase_lot_id": purchase_lot.id},
                    created_at=now,
                )
            )

            result = RefundPaymentOrderResult(
                order_id=order.id,
                status=order.status.value,
                credits_revoked=credits_revoked,
                available_credits=wallet.available_credits,
                ledger_entry_id=ledger_id,
            )
            await save_idempotency_200(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json={
                    "order_id": result.order_id,
                    "status": result.status,
                    "credits_revoked": result.credits_revoked,
                    "available_credits": result.available_credits,
                    "ledger_entry_id": result.ledger_entry_id,
                },
                now=now,
            )
            await uow.commit()
            return result


class ReverseServiceOrderUseCase:
    """Reverse a DELIVERED ServiceOrder, restore credits, optionally notify Brain."""

    _OPERATION = "reverse_service_order"

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    @staticmethod
    def _deserialize(data: dict[str, Any]) -> ReverseServiceOrderResult:
        return ReverseServiceOrderResult(
            service_order_id=str(data["service_order_id"]),
            status=str(data["status"]),
            credits_restored=int(data["credits_restored"]),
            available_credits=int(data["available_credits"]),
            ledger_entry_id=str(data["ledger_entry_id"]),
        )

    async def execute(
        self, command: ReverseServiceOrderCommand
    ) -> ReverseServiceOrderResult:
        service_order_id = require_non_empty(
            command.service_order_id, "service_order_id"
        )
        reason = require_non_empty(command.reason, "reason")
        operator_id = require_non_empty(command.operator_id, "operator_id")
        idempotency_key = require_non_empty(command.idempotency_key, "idempotency_key")
        trace_id = command.trace_id or generate_id("trc_")
        now = self._clock()
        request_hash = compute_request_hash(
            {
                "service_order_id": service_order_id,
                "reason": reason,
                "emit_released_signal": command.emit_released_signal,
            }
        )

        async with self._uow_factory() as uow:
            replayed = await replay_idempotency(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=self._deserialize,
                now=now,
            )
            if replayed is not None:
                return replayed

            svc_order = await uow.service_orders.get_for_update(service_order_id)

            replayed = await replay_idempotency(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=self._deserialize,
                now=now,
            )
            if replayed is not None:
                return replayed

            if svc_order is None:
                raise ResourceNotFoundError(
                    f"ServiceOrder {service_order_id} not found"
                )
            if svc_order.status != ServiceOrderStatus.DELIVERED:
                raise RefundIneligibleError(
                    f"ServiceOrder {service_order_id} is not DELIVERED "
                    f"(status={svc_order.status.value})"
                )

            wallet = await lock_or_create_wallet(uow, svc_order.user_id, now)
            credits_restored = svc_order.final_credits
            if credits_restored > 0:
                await uow.wallets.add_lot(
                    CreditLot(
                        id=generate_id("grt_"),
                        user_id=svc_order.user_id,
                        source_type=GrantSourceType.ADMIN_REFUND,
                        source_ref_id=svc_order.id,
                        initial_credits=credits_restored,
                        remaining_credits=credits_restored,
                        expires_at=None,
                        created_at=now,
                    )
                )
                wallet.available_credits += credits_restored
                wallet.updated_at = now
                await uow.wallets.save(wallet)

            assert_service_order_transition(
                svc_order.status, ServiceOrderStatus.REVERSED
            )
            svc_order.status = ServiceOrderStatus.REVERSED
            svc_order.reversal_reason = reason
            svc_order.updated_at = now
            await uow.service_orders.save(svc_order)

            ledger_id = generate_id("ldg_")
            await uow.wallets.append_ledger(
                CreditLedgerEntry(
                    id=ledger_id,
                    user_id=svc_order.user_id,
                    entry_type=LedgerEntryType.REFUND_REVERSAL,
                    credits_delta=credits_restored,
                    held_delta=0,
                    balance_available_after=wallet.available_credits,
                    balance_held_after=wallet.held_credits,
                    hold_id=svc_order.hold_id,
                    service_order_id=svc_order.id,
                    actor=operator_id,
                    reason=reason,
                    metadata_json={"action_type": svc_order.action_type},
                    created_at=now,
                )
            )

            if command.emit_released_signal:
                await uow.outbox.add(
                    CallbackOutboxEntry(
                        id=generate_id("obx_"),
                        event_id=generate_id("evt_"),
                        event_type="credits.released",
                        target_endpoint="/v1/callbacks/credits-released",
                        trace_id=trace_id,
                        turn_id=svc_order.turn_id,
                        payload_json={
                            "hold_id": svc_order.hold_id,
                            "user_id": svc_order.user_id,
                            "credits_released": credits_restored,
                            "new_available_balance": wallet.available_credits,
                            "release_reason": "admin_refund",
                            "note": reason,
                        },
                        status=OutboxStatus.PENDING,
                        attempts=0,
                        run_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )

            result = ReverseServiceOrderResult(
                service_order_id=svc_order.id,
                status=svc_order.status.value,
                credits_restored=credits_restored,
                available_credits=wallet.available_credits,
                ledger_entry_id=ledger_id,
            )
            await save_idempotency_200(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json={
                    "service_order_id": result.service_order_id,
                    "status": result.status,
                    "credits_restored": result.credits_restored,
                    "available_credits": result.available_credits,
                    "ledger_entry_id": result.ledger_entry_id,
                },
                now=now,
            )
            await uow.commit()
            return result


class AdjustCreditsUseCase:
    """Admin positive/negative credit adjustment with FIFO debit & idempotency."""

    _OPERATION = "adjust_credits"

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    @staticmethod
    def _deserialize(data: dict[str, Any]) -> AdjustCreditsResult:
        return AdjustCreditsResult(
            ledger_entry_id=str(data["ledger_entry_id"]),
            available_credits=int(data["available_credits"]),
            held_credits=int(data["held_credits"]),
        )

    async def execute(self, command: AdjustCreditsCommand) -> AdjustCreditsResult:
        user_id = require_non_empty(command.user_id, "user_id")
        reason = require_non_empty(command.reason, "reason")
        operator_id = require_non_empty(command.operator_id, "operator_id")
        idempotency_key = require_non_empty(command.idempotency_key, "idempotency_key")
        if command.credits_delta == 0:
            raise InvalidInputError("credits_delta must be non-zero")
        trace_id = command.trace_id or generate_id("trc_")
        now = self._clock()
        request_hash = compute_request_hash(
            {
                "user_id": user_id,
                "credits_delta": command.credits_delta,
                "reason": reason,
                "reference_id": command.reference_id,
                "emit_released_signal": command.emit_released_signal,
            }
        )

        async with self._uow_factory() as uow:
            replayed = await replay_idempotency(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=self._deserialize,
                now=now,
            )
            if replayed is not None:
                return replayed

            wallet = await lock_or_create_wallet(uow, user_id, now)

            replayed = await replay_idempotency(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=self._deserialize,
                now=now,
            )
            if replayed is not None:
                return replayed

            metadata: dict[str, Any] = {}
            if command.reference_id is not None and command.reference_id.strip():
                metadata["reference_id"] = command.reference_id.strip()

            if command.credits_delta > 0:
                await uow.wallets.add_lot(
                    CreditLot(
                        id=generate_id("grt_"),
                        user_id=user_id,
                        source_type=GrantSourceType.ADMIN_BONUS,
                        source_ref_id=metadata.get("reference_id"),
                        initial_credits=command.credits_delta,
                        remaining_credits=command.credits_delta,
                        expires_at=None,
                        created_at=now,
                    )
                )
                wallet.available_credits += command.credits_delta
                if command.emit_released_signal:
                    await uow.outbox.add(
                        CallbackOutboxEntry(
                            id=generate_id("obx_"),
                            event_id=generate_id("evt_"),
                            event_type="credits.released",
                            target_endpoint="/v1/callbacks/credits-released",
                            trace_id=trace_id,
                            turn_id=None,
                            payload_json={
                                "hold_id": None,
                                "user_id": user_id,
                                "credits_released": command.credits_delta,
                                "new_available_balance": wallet.available_credits,
                                "release_reason": "admin_refund",
                                "note": reason,
                            },
                            status=OutboxStatus.PENDING,
                            attempts=0,
                            run_at=now,
                            created_at=now,
                            updated_at=now,
                        )
                    )
            else:
                allocations = await allocate_and_debit_fifo_lots(
                    uow,
                    wallet,
                    abs(command.credits_delta),
                    now=now,
                    insufficient_message=(
                        "Insufficient available credits for negative adjustment"
                    ),
                )
                metadata["lot_allocations"] = [
                    {"lot_id": a.lot_id, "credits_taken": a.credits_taken}
                    for a in allocations
                ]

            wallet.updated_at = now
            await uow.wallets.save(wallet)

            ledger_id = generate_id("ldg_")
            await uow.wallets.append_ledger(
                CreditLedgerEntry(
                    id=ledger_id,
                    user_id=user_id,
                    entry_type=LedgerEntryType.ADMIN_ADJUSTMENT,
                    credits_delta=command.credits_delta,
                    held_delta=0,
                    balance_available_after=wallet.available_credits,
                    balance_held_after=wallet.held_credits,
                    actor=operator_id,
                    reason=reason,
                    metadata_json=metadata,
                    created_at=now,
                )
            )

            result = AdjustCreditsResult(
                ledger_entry_id=ledger_id,
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
            )
            await save_idempotency_200(
                uow,
                operation=self._OPERATION,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json={
                    "ledger_entry_id": result.ledger_entry_id,
                    "available_credits": result.available_credits,
                    "held_credits": result.held_credits,
                },
                now=now,
            )
            await uow.commit()
            return result


class ConfigUseCase:
    """Read and patch runtime service_config with immediate cache invalidation."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        allowed_keys: frozenset[str] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._allowed_keys = allowed_keys or _ALLOWED_CONFIG_KEYS
        self._clock = clock or utc_now

    async def get_config(self) -> dict[str, Any]:
        async with self._uow_factory() as uow:
            return await uow.config.get_all()

    async def patch_config(self, command: PatchConfigCommand) -> dict[str, Any]:
        operator_id = require_non_empty(command.operator_id, "operator_id")
        if not command.updates:
            raise InvalidInputError("At least one configuration key must be provided")
        unknown_keys = set(command.updates) - self._allowed_keys
        if unknown_keys:
            raise InvalidInputError(
                f"Unsupported configuration keys: {sorted(unknown_keys)}"
            )
        now = self._clock()
        async with self._uow_factory() as uow:
            await uow.config.upsert_many(
                command.updates,
                updated_by=operator_id,
                now=now,
            )
            await uow.commit()
            uow.config.invalidate_cache()
            return await uow.config.get_all()


class GetMetricsUseCase:
    """Aggregate operational metrics for /v1/admin/metrics."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
    ) -> None:
        self._uow_factory = uow_factory

    async def execute(self) -> AdminMetricsResult:
        async with self._uow_factory() as uow:
            snap = await uow.metrics.get_operational_metrics()
        return AdminMetricsResult(
            total_revenue=MoneyDTO(
                amount_minor=snap.total_revenue_minor,
                currency=snap.currency,
            ),
            pending_claims_count=snap.pending_claims_count,
            active_holds_count=snap.active_holds_count,
            credits_granted=snap.credits_granted,
            credits_spent=snap.credits_spent,
            credits_released=snap.credits_released,
            credits_refunded=snap.credits_refunded,
        )
