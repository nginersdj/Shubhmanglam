"""DirectSpendCreditsUseCase: idempotent direct spend for edits & profile unlocks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from shared.ids import generate_id

from orders_payments.application._helpers import (
    allocate_and_debit_fifo_lots,
    ensure_service_enabled,
    lock_or_create_wallet,
    normalize_optional_profile_id,
    replay_idempotency,
    require_non_empty,
    save_idempotency_200,
    utc_now,
)
from orders_payments.application.dto import DirectSpendCommand, DirectSpendResult
from orders_payments.domain.entities import (
    ActionType,
    CreditLedgerEntry,
    LedgerEntryType,
    ServiceOrder,
    ServiceOrderStatus,
    UnlockedProfile,
)
from orders_payments.domain.errors import InvalidInputError
from orders_payments.domain.ledger_rules import compute_request_hash
from orders_payments.ports.repositories import OrdersUnitOfWork

_DIRECT_SPEND_ACTIONS: frozenset[ActionType] = frozenset(
    {ActionType.POST_CONFIRM_EDIT, ActionType.PROFILE_UNLOCK}
)
_OPERATION_NAME = "direct_spend"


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


class DirectSpendCreditsUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] = utc_now,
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
            now = self._clock()

            # Pre-lock idempotency check (handles cross-user reuse immediately)
            replayed = await replay_idempotency(
                uow,
                operation=_OPERATION_NAME,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_result,
                now=now,
            )
            if replayed is not None:
                return replayed

            wallet = await lock_or_create_wallet(uow, user_id, now)

            # Post-lock idempotency check (serializes concurrent same-key races)
            replayed = await replay_idempotency(
                uow,
                operation=_OPERATION_NAME,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                deserializer=_deserialize_result,
                now=now,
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
                    await save_idempotency_200(
                        uow,
                        operation=_OPERATION_NAME,
                        idempotency_key=idempotency_key,
                        request_hash=request_hash,
                        response_json=_serialize_result(result),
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
                await allocate_and_debit_fifo_lots(
                    uow,
                    wallet,
                    credits_to_spend,
                    now=now,
                    insufficient_message=(
                        "Insufficient available credits for direct spend"
                    ),
                )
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
            await save_idempotency_200(
                uow,
                operation=_OPERATION_NAME,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json=_serialize_result(result),
                now=now,
            )
            await uow.commit()
            return result
