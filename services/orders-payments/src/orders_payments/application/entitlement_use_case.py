"""CheckEntitlementUseCase: lazy wallet + welcome grant + entitlement pipeline."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from shared.ids import generate_id

from orders_payments.application._helpers import (
    ensure_service_enabled,
    lock_or_create_wallet,
    normalize_optional_profile_id,
    require_non_empty,
)
from orders_payments.application.dto import (
    CheckEntitlementCommand,
    CheckEntitlementResult,
)
from orders_payments.domain.entities import (
    ActionType,
    CreditLedgerEntry,
    CreditLot,
    GrantSourceType,
    LedgerEntryType,
    UserWallet,
)
from orders_payments.domain.entitlement_pipeline import (
    EntitlementContext,
    EntitlementPipeline,
)
from orders_payments.domain.errors import InvalidInputError
from orders_payments.ports.repositories import OrdersUnitOfWork

_PROFILE_REQUIRED_ACTIONS: frozenset[ActionType] = frozenset(
    {ActionType.PROFILE_UNLOCK, ActionType.PROFILE_UNLOCK_AND_READING}
)


async def _grant_welcome_credits_if_needed(
    uow: OrdersUnitOfWork,
    wallet: UserWallet,
    now: datetime,
) -> bool:
    if wallet.welcome_granted:
        return False

    welcome_amount = int(await uow.config.get_value("welcome_credits_amount", 1))
    wallet.welcome_granted = True
    wallet.updated_at = now
    welcome_just_granted = False
    if welcome_amount > 0:
        wallet.available_credits += welcome_amount
        await uow.wallets.add_lot(
            CreditLot(
                id=generate_id("grt_"),
                user_id=wallet.user_id,
                source_type=GrantSourceType.WELCOME,
                initial_credits=welcome_amount,
                remaining_credits=welcome_amount,
                expires_at=None,
                created_at=now,
            )
        )
        await uow.wallets.append_ledger(
            CreditLedgerEntry(
                id=generate_id("ldg_"),
                user_id=wallet.user_id,
                entry_type=LedgerEntryType.WELCOME_GRANT,
                credits_delta=welcome_amount,
                held_delta=0,
                balance_available_after=wallet.available_credits,
                balance_held_after=wallet.held_credits,
                actor="system",
                reason="Welcome credits granted on first access",
                created_at=now,
            )
        )
        welcome_just_granted = True
    await uow.wallets.save(wallet)
    return welcome_just_granted


class CheckEntitlementUseCase:
    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        pipeline: EntitlementPipeline | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow_factory = uow_factory
        self._pipeline = pipeline or EntitlementPipeline()
        self._clock = clock

    async def execute(
        self,
        cmd: CheckEntitlementCommand,
    ) -> CheckEntitlementResult:
        user_id = require_non_empty(cmd.user_id, "user_id")
        profile_id = normalize_optional_profile_id(
            cmd.profile_id,
            required=cmd.action_type in _PROFILE_REQUIRED_ACTIONS,
            reason=f"profile_id is required for action_type={cmd.action_type.value}",
        )

        async with self._uow_factory() as uow:
            await ensure_service_enabled(uow)

            now = self._clock()
            wallet = await lock_or_create_wallet(uow, user_id, now)
            welcome_just_granted = await _grant_welcome_credits_if_needed(
                uow, wallet, now
            )

            resolved_action_type = cmd.action_type
            profile_already_unlocked = False
            if cmd.action_type in _PROFILE_REQUIRED_ACTIONS:
                assert profile_id is not None
                if await uow.wallets.get_unlocked_profile(user_id, profile_id):
                    profile_already_unlocked = True
                    if cmd.action_type == ActionType.PROFILE_UNLOCK_AND_READING:
                        resolved_action_type = ActionType.DEEP_QUESTION

            catalog_item = await uow.catalog.get_item(resolved_action_type.value)
            if catalog_item is None or not catalog_item.is_active:
                raise InvalidInputError(
                    f"Unknown or inactive billable action: {resolved_action_type.value}"
                )

            credits_required = catalog_item.credits_amount
            is_free_allowance = False

            if (
                cmd.action_type == ActionType.PROFILE_UNLOCK
                and profile_already_unlocked
            ):
                credits_required = 0
            elif cmd.action_type == ActionType.POST_CONFIRM_EDIT:
                free_limit = int(
                    await uow.config.get_value("free_post_confirm_edits_limit", 1)
                )
                if wallet.free_edits_used < free_limit:
                    is_free_allowance = True
                    credits_required = 0

            decision = self._pipeline.evaluate(
                EntitlementContext(
                    user_id=user_id,
                    action_type=resolved_action_type,
                    credits_required=credits_required,
                    available_credits=wallet.available_credits,
                    held_credits=wallet.held_credits,
                    is_free_allowance=is_free_allowance,
                )
            )

            await uow.commit()

            return CheckEntitlementResult(
                eligible=decision.eligible,
                credits_required=decision.credits_required,
                available_credits=wallet.available_credits,
                held_credits=wallet.held_credits,
                shortfall_credits=decision.shortfall_credits,
                resolved_action_type=resolved_action_type,
                is_free_allowance=is_free_allowance,
                welcome_just_granted=welcome_just_granted,
                profile_already_unlocked=profile_already_unlocked,
            )
