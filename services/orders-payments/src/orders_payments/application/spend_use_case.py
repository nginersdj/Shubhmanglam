"""DirectSpendCreditsUseCase: idempotent direct spend for edits & profile unlocks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.ids import generate_id

from orders_payments.application._helpers import (
    ensure_service_enabled,
    lock_or_create_wallet,
    normalize_optional_profile_id,
    require_non_empty,
)
from orders_payments.application.dto import DirectSpendCommand, DirectSpendResult
from orders_payments.domain.entities import (
    ActionType,
    CreditLedgerEntry,
    IdempotencyRecord,
    LedgerEntryType,
    ServiceOrder,
    ServiceOrderStatus,
    UnlockedProfile,
    UserWallet,
)
from orders_payments.domain.errors import (
    InsufficientCreditsError,
    InvalidInputError,
)
from orders_payments.domain.ledger_rules import allocate_fifo_lots, compute_request_hash
from orders_payments.ports.repositories import OrdersUnitOfWork

_DIRECT_SPEND_ACTIONS: frozenset[ActionType] = frozenset(
    {ActionType.POST_CONFIRM_EDIT, ActionType.PROFILE_UNLOCK}
)
_OPERATION_NAME = "direct_spend"
_IDEMPOTENCY_TTL = timedelta(days=7)


def _serialize_result(res: DirectSpendResult) -> dict[str, Any]:
    return {
        "service_order_id": res.service_order_id,
        "credits_spent": res.credits_spent,
        "is_free_allowance": res.is_free_allowance,
        "available_credits": res.available_credits,
        "held_credits": res.held_credits,
    }


def _deserialize_result(payload: dict[str, Any]) -> DirectSpendResult:
    return DirectSpendResult(
        service_order_id=str(payload["service_order_id"]),
        credits_spent=int(payload["credits_spent"]),
        is_free_allowance=bool(payload["is_free_allowance"]),
        available_credits=int(payload["available_credits"]),
        held_credits=int(payload["held_credits"]),
    )


def _check_idempotency_record(
    record: IdempotencyRecord | None,
    request_hash: str,
) -> DirectSpendResult | None:
    if record is None:
        return None
    if record.request_hash != request_hash:
        raise InvalidInputError(
            "Idempotency key already used with a different request payload"
        )
    return _deserialize_result(record.response_json)


async def _save_idempotency_200(
    uow: OrdersUnitOfWork,
    *,
    idempotency_key: str,
    request_hash: str,
    result: DirectSpendResult,
    now: datetime,
) -> None:
    """Cache 200 Success responses only (D-025)."""
    await uow.idempotency.save(
        IdempotencyRecord(
            operation=_OPERATION_NAME,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            http_status=200,
            response_json=_serialize_result(result),
            created_at=now,
            expires_at=now + _IDEMPOTENCY_TTL,
        )
    )


async def _debit_fifo_lots(
    uow: OrdersUnitOfWork,
    wallet: UserWallet,
    credits_to_spend: int,
    now: datetime,
) -> None:
    if wallet.available_credits < credits_to_spend:
        raise InsufficientCreditsError(
            "Insufficient available credits for direct spend",
            details={
                "credits_required": credits_to_spend,
                "available_credits": wallet.available_credits,
            },
        )
    lots = await uow.wallets.list_active_lots_for_update(wallet.user_id, now=now)
    allocations = allocate_fifo_lots(lots, credits_to_spend, now=now)
    lot_by_id = {lot.id: lot for lot in lots}
    for alloc in allocations:
        lot = lot_by_id[alloc.lot_id]
        lot.remaining_credits -= alloc.credits_taken
        await uow.wallets.update_lot(lot)
    wallet.available_credits -= credits_to_spend


class DirectSpendCreditsUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, cmd: DirectSpendCommand) -> DirectSpendResult:
        user_id = require_non_empty(cmd.user_id, "user_id")
        idempotency_key = require_non_empty(cmd.idempotency_key, "X-Idempotency-Key")
        if cmd.action_type not in _DIRECT_SPEND_ACTIONS:
            raise InvalidInputError(
                f"action_type={cmd.action_type.value} is not valid for direct spend"
            )
        profile_id = normalize_optional_profile_id(
            cmd.profile_id,
            required=cmd.action_type == ActionType.PROFILE_UNLOCK,
            reason="profile_id is required for profile_unlock",
        )
        request_hash = compute_request_hash(
            {
                "user_id": user_id,
                "action_type": cmd.action_type.value,
                "profile_id": profile_id,
            }
        )

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)

            # Pre-lock idempotency check (handles cross-user reuse immediately)
            replayed = _check_idempotency_record(
                await uow.idempotency.get(_OPERATION_NAME, idempotency_key),
                request_hash,
            )
            if replayed is not None:
                return replayed

            now = self._clock()
            wallet = await lock_or_create_wallet(uow, user_id, now)

            # Post-lock idempotency check (serializes concurrent same-key races)
            replayed = _check_idempotency_record(
                await uow.idempotency.get(_OPERATION_NAME, idempotency_key),
                request_hash,
            )
            if replayed is not None:
                return replayed

            if cmd.action_type == ActionType.PROFILE_UNLOCK:
                assert profile_id is not None
                existing_unlock = await uow.wallets.get_unlocked_profile(
                    user_id, profile_id
                )
                if existing_unlock is not None:
                    result = DirectSpendResult(
                        service_order_id=existing_unlock.service_order_id,
                        credits_spent=0,
                        is_free_allowance=False,
                        available_credits=wallet.available_credits,
                        held_credits=wallet.held_credits,
                    )
                    await _save_idempotency_200(
                        uow,
                        idempotency_key=idempotency_key,
                        request_hash=request_hash,
                        result=result,
                        now=now,
                    )
                    await uow.commit()
                    return result

            catalog_item = await uow.catalog.get_item(cmd.action_type.value)
            if catalog_item is None or not catalog_item.is_active:
                raise InvalidInputError(
                    f"Unknown or inactive billable action: {cmd.action_type.value}"
                )

            is_free_allowance = False
            credits_to_spend = catalog_item.credits_amount
            if cmd.action_type == ActionType.POST_CONFIRM_EDIT:
                free_limit = int(
                    await uow.config.get_value("free_post_confirm_edits_limit", 1)
                )
                if wallet.free_edits_used < free_limit:
                    is_free_allowance = True
                    credits_to_spend = 0

            if credits_to_spend > 0:
                await _debit_fifo_lots(uow, wallet, credits_to_spend, now)
            if is_free_allowance:
                wallet.free_edits_used += 1

            wallet.updated_at = now
            await uow.wallets.save(wallet)

            service_order_id = generate_id("srv_")
            original_credits = 0 if is_free_allowance else catalog_item.credits_amount
            await uow.service_orders.add(
                ServiceOrder(
                    id=service_order_id,
                    user_id=user_id,
                    action_type=cmd.action_type.value,
                    profile_id=profile_id,
                    status=ServiceOrderStatus.DELIVERED,
                    original_credits=original_credits,
                    discount_credits=0,
                    final_credits=credits_to_spend,
                    applied_discounts_json=[],
                    created_at=now,
                    updated_at=now,
                )
            )
            if cmd.action_type == ActionType.PROFILE_UNLOCK:
                assert profile_id is not None
                await uow.wallets.add_unlocked_profile(
                    UnlockedProfile(
                        user_id=user_id,
                        profile_id=profile_id,
                        service_order_id=service_order_id,
                        unlocked_at=now,
                    )
                )

            await uow.wallets.append_ledger(
                CreditLedgerEntry(
                    id=generate_id("ldg_"),
                    user_id=user_id,
                    entry_type=LedgerEntryType.DIRECT_SPEND,
                    credits_delta=-credits_to_spend,
                    held_delta=0,
                    balance_available_after=wallet.available_credits,
                    balance_held_after=wallet.held_credits,
                    service_order_id=service_order_id,
                    actor=cmd.caller_service,
                    reason=(
                        f"Free allowance spend for {cmd.action_type.value}"
                        if is_free_allowance
                        else f"Direct spend for {cmd.action_type.value}"
                    ),
                    created_at=now,
                )
            )

            result = DirectSpendResult(
                service_order_id=service_order_id,
                credits_spent=credits_to_spend,
                is_free_allowance=is_free_allowance,
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
            )
            await _save_idempotency_200(
                uow,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                result=result,
                now=now,
            )
            await uow.commit()
            return result
