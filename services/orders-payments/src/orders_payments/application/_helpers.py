"""Shared internal helpers for orders-payments application use cases."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.ids import generate_id

from orders_payments.domain.entities import (
    CallbackOutboxEntry,
    CreditLedgerEntry,
    CreditLot,
    GrantSourceType,
    IdempotencyRecord,
    LedgerEntryType,
    OutboxStatus,
    PaymentOrder,
    PaymentOrderStatus,
    UserWallet,
)
from orders_payments.domain.errors import (
    InsufficientCreditsError,
    InvalidInputError,
    ServiceDisabledError,
)
from orders_payments.domain.ledger_rules import LotAllocation, allocate_fifo_lots
from orders_payments.domain.state_machine import assert_payment_order_transition
from orders_payments.ports.repositories import OrdersUnitOfWork

IDEMPOTENCY_TTL = timedelta(days=7)


def utc_now() -> datetime:
    return datetime.now(UTC)


def require_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise InvalidInputError(f"{field_name} must be non-empty")
    return cleaned


def normalize_optional_profile_id(
    profile_id: str | None,
    *,
    required: bool,
    reason: str,
) -> str | None:
    if required:
        if not profile_id or not profile_id.strip():
            raise InvalidInputError(reason)
        return profile_id.strip()
    if profile_id is not None and profile_id.strip():
        return profile_id.strip()
    return None


async def ensure_service_enabled(uow: OrdersUnitOfWork) -> None:
    service_enabled = bool(await uow.config.get_value("service_enabled", True))
    if not service_enabled:
        raise ServiceDisabledError()


async def lock_or_create_wallet(
    uow: OrdersUnitOfWork,
    user_id: str,
    now: datetime,
) -> UserWallet:
    await uow.wallets.insert_if_absent(
        UserWallet(
            user_id=user_id,
            available_credits=0,
            held_credits=0,
            welcome_granted=False,
            free_edits_used=0,
            paid_orders_count=0,
            created_at=now,
            updated_at=now,
        )
    )
    wallet = await uow.wallets.get_for_update(user_id)
    if wallet is None:
        raise RuntimeError(f"Failed to lock wallet for user_id={user_id}")
    return wallet


def check_idempotency[T](
    record: IdempotencyRecord | None,
    request_hash: str,
    deserializer: Callable[[dict[str, Any]], T],
) -> T | None:
    if record is None:
        return None
    if record.request_hash != request_hash:
        raise InvalidInputError(
            "Idempotency key already used with a different request payload"
        )
    return deserializer(record.response_json)


async def replay_idempotency[T](
    uow: OrdersUnitOfWork,
    *,
    operation: str,
    idempotency_key: str,
    request_hash: str,
    deserializer: Callable[[dict[str, Any]], T],
    now: datetime,
) -> T | None:
    """Look up an active idempotency record and replay or reject on hash mismatch."""
    record = await uow.idempotency.get(operation, idempotency_key, now=now)
    return check_idempotency(record, request_hash, deserializer)


async def save_idempotency_200(
    uow: OrdersUnitOfWork,
    *,
    operation: str,
    idempotency_key: str,
    request_hash: str,
    response_json: dict[str, Any],
    now: datetime,
) -> None:
    """Cache 200 Success responses only (D-025)."""
    saved = await uow.idempotency.save(
        IdempotencyRecord(
            operation=operation,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            http_status=200,
            response_json=response_json,
            created_at=now,
            expires_at=now + IDEMPOTENCY_TTL,
        )
    )
    if not saved:
        raise InvalidInputError(
            "Idempotency key already used with a different request payload"
        )


async def allocate_and_debit_fifo_lots(
    uow: OrdersUnitOfWork,
    wallet: UserWallet,
    credits_needed: int,
    *,
    now: datetime,
    insufficient_message: str,
) -> list[LotAllocation]:
    """Validate available balance, allocate FIFO lots, and decrement lots + wallet."""
    if wallet.available_credits < credits_needed:
        raise InsufficientCreditsError(
            insufficient_message,
            details={
                "credits_required": credits_needed,
                "available_credits": wallet.available_credits,
            },
        )
    lots = await uow.wallets.list_active_lots_for_update(wallet.user_id, now=now)
    allocations = allocate_fifo_lots(lots, credits_needed, now=now)
    lot_by_id = {lot.id: lot for lot in lots}
    for alloc in allocations:
        lot = lot_by_id[alloc.lot_id]
        lot.remaining_credits -= alloc.credits_taken
        await uow.wallets.update_lot(lot)
    wallet.available_credits -= credits_needed
    return allocations


async def grant_purchase_credits_for_order(
    uow: OrdersUnitOfWork,
    *,
    order: PaymentOrder,
    actor: str,
    reason: str,
    metadata_json: dict[str, Any],
    verification_source: str,
    verified_by: str,
    provider_payment_id: str | None,
    trace_id: str,
    now: datetime,
) -> UserWallet:
    """Grant purchase lot, update wallet/order, log ledger & enqueue outbox event."""
    wallet = await lock_or_create_wallet(uow, order.user_id, now)
    lot = CreditLot(
        id=generate_id("grt_"),
        user_id=order.user_id,
        source_type=GrantSourceType.PURCHASE,
        source_ref_id=order.id,
        initial_credits=order.credits_to_grant,
        remaining_credits=order.credits_to_grant,
        expires_at=None,
        created_at=now,
    )
    await uow.wallets.add_lot(lot)

    wallet.available_credits += order.credits_to_grant
    wallet.paid_orders_count += 1
    wallet.updated_at = now
    await uow.wallets.save(wallet)

    await uow.wallets.append_ledger(
        CreditLedgerEntry(
            id=generate_id("ldg_"),
            user_id=order.user_id,
            entry_type=LedgerEntryType.PURCHASE_GRANT,
            credits_delta=order.credits_to_grant,
            held_delta=0,
            balance_available_after=wallet.available_credits,
            balance_held_after=wallet.held_credits,
            payment_order_id=order.id,
            actor=actor,
            reason=reason,
            metadata_json=dict(metadata_json),
            created_at=now,
        )
    )

    assert_payment_order_transition(order.status, PaymentOrderStatus.PAID)
    order.status = PaymentOrderStatus.PAID
    order.paid_at = now
    if provider_payment_id is not None:
        order.provider_payment_id = provider_payment_id
    order.verification_source = verification_source
    order.verified_by = verified_by
    order.updated_at = now
    await uow.payment_orders.save(order)

    await uow.outbox.add(
        CallbackOutboxEntry(
            id=generate_id("obx_"),
            event_id=generate_id("evt_"),
            event_type="payment.confirmed",
            target_endpoint="/v1/callbacks/payment-confirmed",
            trace_id=trace_id,
            turn_id=None,
            payload_json={
                "order_id": order.id,
                "user_id": order.user_id,
                "pack_id": order.pack_id,
                "credits_granted": order.credits_to_grant,
                "new_available_balance": wallet.available_credits,
                "verification_source": verification_source,
                "amount": {
                    "amount_minor": order.final_amount_minor,
                    "currency": order.currency,
                },
            },
            status=OutboxStatus.PENDING,
            attempts=0,
            run_at=now,
            created_at=now,
            updated_at=now,
        )
    )
    return wallet
