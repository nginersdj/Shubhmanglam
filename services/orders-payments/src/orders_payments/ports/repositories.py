"""Repository and UnitOfWork Protocols for orders-payments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Any, Protocol

from orders_payments.domain.entities import (
    CallbackOutboxEntry,
    CatalogItem,
    CreditHold,
    CreditLedgerEntry,
    CreditLot,
    DiscountRule,
    IdempotencyRecord,
    ItemKind,
    ManualPaymentClaim,
    PaymentOrder,
    ServiceOrder,
    UnlockedProfile,
    UserWallet,
    WebhookJob,
)


@dataclass(frozen=True, slots=True)
class OperationalMetricsSnapshot:
    total_revenue_minor: int
    currency: str
    pending_claims_count: int
    active_holds_count: int
    credits_granted: int
    credits_spent: int
    credits_released: int
    credits_refunded: int


class WalletRepository(Protocol):
    async def get(self, user_id: str) -> UserWallet | None: ...

    async def get_for_update(self, user_id: str) -> UserWallet | None: ...

    async def insert_if_absent(self, wallet: UserWallet) -> bool: ...

    async def save(self, wallet: UserWallet) -> None: ...

    async def list_active_lots_for_update(
        self,
        user_id: str,
        *,
        now: datetime,
    ) -> list[CreditLot]: ...

    async def get_purchase_lot_for_update(
        self,
        user_id: str,
        order_id: str,
    ) -> CreditLot | None: ...

    async def list_expired_lots_for_update(
        self,
        *,
        now: datetime,
        limit: int = 200,
    ) -> list[CreditLot]: ...

    async def add_lot(self, lot: CreditLot) -> None: ...

    async def get_lot_for_update(self, lot_id: str) -> CreditLot | None: ...

    async def update_lot(self, lot: CreditLot) -> None: ...

    async def append_ledger(self, entry: CreditLedgerEntry) -> None: ...

    async def list_ledger(
        self,
        user_id: str,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> list[CreditLedgerEntry]: ...

    async def get_unlocked_profile(
        self,
        user_id: str,
        profile_id: str,
    ) -> UnlockedProfile | None: ...

    async def add_unlocked_profile(self, unlock: UnlockedProfile) -> None: ...

    async def anonymize_user_records(
        self,
        user_id: str,
        anon_id: str,
        *,
        now: datetime,
    ) -> dict[str, int]: ...


class CatalogRepository(Protocol):
    async def get_item(self, item_id: str) -> CatalogItem | None: ...

    async def list_active_items(
        self,
        kind: ItemKind | None = None,
    ) -> list[CatalogItem]: ...


class DiscountRepository(Protocol):
    async def list_active_rules(self) -> list[DiscountRule]: ...


class ServiceOrderRepository(Protocol):
    async def add(self, order: ServiceOrder) -> None: ...

    async def get(self, service_order_id: str) -> ServiceOrder | None: ...

    async def get_for_update(self, service_order_id: str) -> ServiceOrder | None: ...

    async def save(self, order: ServiceOrder) -> None: ...


class CreditHoldRepository(Protocol):
    async def add(self, hold: CreditHold) -> None: ...

    async def get(self, hold_id: str) -> CreditHold | None: ...

    async def get_for_update(self, hold_id: str) -> CreditHold | None: ...

    async def get_active_for_user(self, user_id: str) -> CreditHold | None: ...

    async def save(self, hold: CreditHold) -> None: ...

    async def list_expired_active_for_update(
        self,
        *,
        orphan_cutoff: datetime,
        now: datetime,
        limit: int = 100,
    ) -> list[CreditHold]: ...


class CallbackOutboxRepository(Protocol):
    async def add(self, entry: CallbackOutboxEntry) -> None: ...

    async def claim_due_batch(
        self,
        *,
        now: datetime,
        lock_until: datetime,
        limit: int = 50,
    ) -> list[CallbackOutboxEntry]: ...

    async def save(self, entry: CallbackOutboxEntry) -> None: ...


class PaymentOrderRepository(Protocol):
    async def add(self, order: PaymentOrder) -> None: ...

    async def get(self, order_id: str) -> PaymentOrder | None: ...

    async def get_for_update(self, order_id: str) -> PaymentOrder | None: ...

    async def find_reusable_awaiting_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        payment_mode: str,
        now: datetime,
    ) -> PaymentOrder | None: ...

    async def find_latest_awaiting_manual_upi_for_update(
        self,
        user_id: str,
        *,
        created_after: datetime | None = None,
    ) -> PaymentOrder | None: ...

    async def list_expired_awaiting_payment_for_update(
        self,
        *,
        now: datetime,
        manual_upi_cutoff: datetime,
        limit: int = 100,
    ) -> list[PaymentOrder]: ...

    async def find_by_provider_link_id_for_update(
        self,
        provider_link_id: str,
    ) -> PaymentOrder | None: ...

    async def find_by_reference_code_for_update(
        self,
        reference_code: str,
    ) -> PaymentOrder | None: ...

    async def save(self, order: PaymentOrder) -> None: ...


class ManualClaimRepository(Protocol):
    async def add(self, claim: ManualPaymentClaim) -> None: ...

    async def get(self, claim_id: str) -> ManualPaymentClaim | None: ...

    async def get_for_update(self, claim_id: str) -> ManualPaymentClaim | None: ...

    async def find_active_by_utr(
        self,
        utr_normalized: str,
    ) -> ManualPaymentClaim | None: ...

    async def find_active_by_order(
        self,
        order_id: str,
    ) -> ManualPaymentClaim | None: ...

    async def find_pending_for_user(
        self,
        user_id: str,
    ) -> ManualPaymentClaim | None: ...

    async def list_expired_pending_for_update(
        self,
        *,
        now: datetime,
        limit: int = 100,
    ) -> list[ManualPaymentClaim]: ...

    async def save(self, claim: ManualPaymentClaim) -> None: ...


class WebhookJobRepository(Protocol):
    async def insert_if_absent(self, job: WebhookJob) -> bool: ...

    async def get_by_provider_event_id(
        self,
        provider_event_id: str,
    ) -> WebhookJob | None: ...

    async def claim_due_batch(
        self,
        *,
        now: datetime,
        lock_until: datetime,
        limit: int = 50,
    ) -> list[WebhookJob]: ...

    async def save(self, job: WebhookJob) -> None: ...


class IdempotencyRepository(Protocol):
    async def get(
        self,
        operation: str,
        idempotency_key: str,
        *,
        now: datetime | None = None,
    ) -> IdempotencyRecord | None: ...

    async def save(self, record: IdempotencyRecord) -> bool:
        """Persist record, replacing any expired row.

        Returns True if inserted/replaced, or False if a live row already exists.
        """
        ...


class ConfigRepository(Protocol):
    async def get_all(self) -> dict[str, Any]: ...

    async def get_value(self, key: str, default: Any = None) -> Any: ...

    async def upsert_many(
        self,
        updates: dict[str, Any],
        *,
        updated_by: str,
        now: datetime,
    ) -> None: ...

    def invalidate_cache(self) -> None: ...


class MetricsRepository(Protocol):
    async def get_operational_metrics(self) -> OperationalMetricsSnapshot: ...


class HousekeepingRepository(Protocol):
    async def prune_expired_idempotency(self, *, now: datetime) -> int: ...

    async def prune_completed_jobs(self, *, cutoff: datetime) -> tuple[int, int]: ...


class OrdersUnitOfWork(Protocol):
    @property
    def wallets(self) -> WalletRepository: ...

    @property
    def catalog(self) -> CatalogRepository: ...

    @property
    def discounts(self) -> DiscountRepository: ...

    @property
    def service_orders(self) -> ServiceOrderRepository: ...

    @property
    def holds(self) -> CreditHoldRepository: ...

    @property
    def outbox(self) -> CallbackOutboxRepository: ...

    @property
    def payment_orders(self) -> PaymentOrderRepository: ...

    @property
    def manual_claims(self) -> ManualClaimRepository: ...

    @property
    def webhook_jobs(self) -> WebhookJobRepository: ...

    @property
    def idempotency(self) -> IdempotencyRepository: ...

    @property
    def config(self) -> ConfigRepository: ...

    @property
    def metrics(self) -> MetricsRepository: ...

    @property
    def housekeeping(self) -> HousekeepingRepository: ...

    async def __aenter__(self) -> OrdersUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
