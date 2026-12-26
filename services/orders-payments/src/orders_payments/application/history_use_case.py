"""GetUserBalanceHistoryUseCase: virtual 0-balance wallet + cursor pagination."""

from __future__ import annotations

from collections.abc import Callable

from orders_payments.application.dto import (
    BalanceHistoryResult,
    LedgerEntryDTO,
    WalletSummaryDTO,
)
from orders_payments.domain.errors import InvalidInputError
from orders_payments.ports.repositories import OrdersUnitOfWork


class GetUserBalanceHistoryUseCase:
    def __init__(self, uow_factory: Callable[[], OrdersUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def execute(
        self,
        *,
        user_id: str,
        limit: int = 20,
        cursor: str | None = None,
    ) -> BalanceHistoryResult:
        clean_user_id = user_id.strip()
        if not clean_user_id:
            raise InvalidInputError("user_id must be non-empty")
        if limit < 1 or limit > 100:
            raise InvalidInputError("limit must be between 1 and 100")

        async with self._uow_factory() as uow:
            wallet = await uow.wallets.get(clean_user_id)
            if wallet is None:
                return BalanceHistoryResult(
                    wallet=WalletSummaryDTO(
                        user_id=clean_user_id,
                        available_credits=0,
                        held_credits=0,
                        welcome_granted=False,
                    ),
                    items=[],
                    next_cursor=None,
                    has_more=False,
                )

            rows = await uow.wallets.list_ledger(
                clean_user_id,
                limit=limit + 1,
                cursor=cursor,
            )
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            next_cursor = page_rows[-1].id if has_more and page_rows else None

            items = [
                LedgerEntryDTO(
                    id=entry.id,
                    entry_type=entry.entry_type.value,
                    credits_delta=entry.credits_delta,
                    held_delta=entry.held_delta,
                    balance_available_after=entry.balance_available_after,
                    balance_held_after=entry.balance_held_after,
                    hold_id=entry.hold_id,
                    payment_order_id=entry.payment_order_id,
                    service_order_id=entry.service_order_id,
                    actor=entry.actor,
                    reason=entry.reason,
                    created_at=entry.created_at,
                )
                for entry in page_rows
            ]

            return BalanceHistoryResult(
                wallet=WalletSummaryDTO(
                    user_id=wallet.user_id,
                    available_credits=wallet.available_credits,
                    held_credits=wallet.held_credits,
                    welcome_granted=wallet.welcome_granted,
                ),
                items=items,
                next_cursor=next_cursor,
                has_more=has_more,
            )
