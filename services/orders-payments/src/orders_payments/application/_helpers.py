"""Shared internal helpers for orders-payments application use cases."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from orders_payments.domain.entities import IdempotencyRecord, UserWallet
from orders_payments.domain.errors import (
    InsufficientCreditsError,
    InvalidInputError,
    ServiceDisabledError,
)
from orders_payments.domain.ledger_rules import LotAllocation, allocate_fifo_lots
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
    await uow.idempotency.save(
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
