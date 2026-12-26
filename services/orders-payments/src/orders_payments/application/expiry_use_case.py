"""Daily expired credit lot sweep and housekeeping pruning use cases."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta

from shared.ids import generate_id

from orders_payments.application._helpers import utc_now
from orders_payments.application.dto import (
    ExpireCreditLotsResult,
    PruneHousekeepingResult,
)
from orders_payments.domain.entities import (
    CreditLedgerEntry,
    CreditLot,
    LedgerEntryType,
)
from orders_payments.ports.repositories import OrdersUnitOfWork

_COMPLETED_JOBS_RETENTION = timedelta(days=30)


class ExpireCreditLotsUseCase:
    """Zero out expired credit_grants lots, debit wallets, and append EXPIRY ledger."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    async def execute(self, *, limit: int = 200) -> ExpireCreditLotsResult:
        now = self._clock()
        expired_lots_count = 0
        expired_credits_total = 0
        affected_users_count = 0

        async with self._uow_factory() as uow:
            due_lots = await uow.wallets.list_expired_lots_for_update(
                now=now, limit=limit
            )
            if not due_lots:
                return ExpireCreditLotsResult(
                    expired_lots_count=0,
                    expired_credits_total=0,
                    affected_users_count=0,
                )

            lots_by_user: dict[str, list[CreditLot]] = defaultdict(list)
            for lot in due_lots:
                lots_by_user[lot.user_id].append(lot)

            for user_id in sorted(lots_by_user):
                user_lots = lots_by_user[user_id]
                wallet = await uow.wallets.get_for_update(user_id)
                if wallet is None:
                    continue

                expired_for_user = 0
                lot_ids: list[str] = []
                for lot in user_lots:
                    expired_for_user += lot.remaining_credits
                    lot.remaining_credits = 0
                    await uow.wallets.update_lot(lot)
                    lot_ids.append(lot.id)
                    expired_lots_count += 1

                if expired_for_user <= 0:
                    continue

                actual_deduct = min(wallet.available_credits, expired_for_user)
                wallet.available_credits -= actual_deduct
                wallet.updated_at = now
                await uow.wallets.save(wallet)

                await uow.wallets.append_ledger(
                    CreditLedgerEntry(
                        id=generate_id("ldg_"),
                        user_id=user_id,
                        entry_type=LedgerEntryType.EXPIRY,
                        credits_delta=-actual_deduct,
                        held_delta=0,
                        balance_available_after=wallet.available_credits,
                        balance_held_after=wallet.held_credits,
                        actor="system",
                        reason=f"Expired {len(lot_ids)} credit lot(s)",
                        metadata_json={"lot_ids": lot_ids},
                        created_at=now,
                    )
                )
                expired_credits_total += actual_deduct
                affected_users_count += 1

            await uow.commit()

        return ExpireCreditLotsResult(
            expired_lots_count=expired_lots_count,
            expired_credits_total=expired_credits_total,
            affected_users_count=affected_users_count,
        )


class PruneHousekeepingUseCase:
    """Prune expired idempotency_records (7d) and completed webhook/outbox (30d)."""

    def __init__(
        self,
        uow_factory: Callable[[], OrdersUnitOfWork],
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock or utc_now

    async def execute(self) -> PruneHousekeepingResult:
        now = self._clock()
        cutoff = now - _COMPLETED_JOBS_RETENTION
        async with self._uow_factory() as uow:
            idem_pruned = await uow.housekeeping.prune_expired_idempotency(now=now)
            wh_pruned, obx_pruned = await uow.housekeeping.prune_completed_jobs(
                cutoff=cutoff
            )
            await uow.commit()
        return PruneHousekeepingResult(
            idempotency_pruned=idem_pruned,
            webhook_jobs_pruned=wh_pruned,
            outbox_pruned=obx_pruned,
        )
