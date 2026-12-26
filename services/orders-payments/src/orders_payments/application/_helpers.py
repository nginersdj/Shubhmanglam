"""Shared internal helpers for orders-payments application use cases."""

from __future__ import annotations

from datetime import datetime

from orders_payments.domain.entities import UserWallet
from orders_payments.domain.errors import InvalidInputError, ServiceDisabledError
from orders_payments.ports.repositories import OrdersUnitOfWork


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
