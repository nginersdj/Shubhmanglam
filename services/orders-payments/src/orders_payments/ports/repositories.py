"""Repository and UnitOfWork Protocols for orders-payments."""

from __future__ import annotations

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
    ServiceOrder,
    UnlockedProfile,
    UserWallet,
)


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


class IdempotencyRepository(Protocol):
    async def get(
        self,
        operation: str,
        idempotency_key: str,
    ) -> IdempotencyRecord | None: ...

    async def save(self, record: IdempotencyRecord) -> None: ...


class ConfigRepository(Protocol):
    async def get_all(self) -> dict[str, Any]: ...

    async def get_value(self, key: str, default: Any = None) -> Any: ...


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
    def idempotency(self) -> IdempotencyRepository: ...

    @property
    def config(self) -> ConfigRepository: ...

    async def __aenter__(self) -> OrdersUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...
