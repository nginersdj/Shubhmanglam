"""In-memory fake UnitOfWork and repositories for unit and contract tests."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from orders_payments.adapters.db.defaults import (
    default_catalog_items,
    default_service_config,
)
from orders_payments.application.catalog_use_case import GetPersonalizedOffersUseCase
from orders_payments.application.entitlement_use_case import CheckEntitlementUseCase
from orders_payments.application.history_use_case import GetUserBalanceHistoryUseCase
from orders_payments.application.spend_use_case import DirectSpendCreditsUseCase
from orders_payments.bootstrap import OrdersContainer
from orders_payments.domain.entities import (
    CatalogItem,
    CreditLedgerEntry,
    CreditLot,
    DiscountRule,
    IdempotencyRecord,
    ItemKind,
    ServiceOrder,
    UnlockedProfile,
    UserWallet,
)
from orders_payments.settings import OrdersSettings


class FakeOrdersDatabase:
    """In-memory backing state for FakeOrdersUnitOfWork."""

    def __init__(self) -> None:
        self.wallets: dict[str, UserWallet] = {}
        self.lots: dict[str, CreditLot] = {}
        self.ledger: list[CreditLedgerEntry] = []
        self.unlocked_profiles: dict[tuple[str, str], UnlockedProfile] = {}
        self.catalog: dict[str, CatalogItem] = {
            item.id: item for item in default_catalog_items()
        }
        self.discounts: dict[str, DiscountRule] = {}
        self.service_orders: dict[str, ServiceOrder] = {}
        self.idempotency: dict[tuple[str, str], IdempotencyRecord] = {}
        self.config: dict[str, Any] = default_service_config()
        self.db_ready: bool = True


class FakeWalletRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def get(self, user_id: str) -> UserWallet | None:
        wallet = self._db.wallets.get(user_id)
        return deepcopy(wallet) if wallet is not None else None

    async def get_for_update(self, user_id: str) -> UserWallet | None:
        return await self.get(user_id)

    async def insert_if_absent(self, wallet: UserWallet) -> bool:
        if wallet.user_id in self._db.wallets:
            return False
        self._db.wallets[wallet.user_id] = deepcopy(wallet)
        return True

    async def save(self, wallet: UserWallet) -> None:
        self._db.wallets[wallet.user_id] = deepcopy(wallet)

    async def list_active_lots_for_update(
        self,
        user_id: str,
        *,
        now: datetime,
    ) -> list[CreditLot]:
        lots = [
            deepcopy(lot)
            for lot in self._db.lots.values()
            if lot.user_id == user_id
            and lot.remaining_credits > 0
            and (lot.expires_at is None or lot.expires_at > now)
        ]
        lots.sort(
            key=lambda lot: (
                lot.expires_at is None,
                lot.expires_at or datetime.max.replace(tzinfo=UTC),
                lot.created_at,
                lot.id,
            )
        )
        return lots

    async def add_lot(self, lot: CreditLot) -> None:
        self._db.lots[lot.id] = deepcopy(lot)

    async def update_lot(self, lot: CreditLot) -> None:
        self._db.lots[lot.id] = deepcopy(lot)

    async def append_ledger(self, entry: CreditLedgerEntry) -> None:
        self._db.ledger.append(deepcopy(entry))

    async def list_ledger(
        self,
        user_id: str,
        *,
        limit: int,
        cursor: str | None = None,
    ) -> list[CreditLedgerEntry]:
        entries = [e for e in self._db.ledger if e.user_id == user_id]
        entries.sort(key=lambda e: e.id, reverse=True)
        if cursor is not None:
            entries = [e for e in entries if e.id < cursor]
        return [deepcopy(e) for e in entries[:limit]]

    async def get_unlocked_profile(
        self,
        user_id: str,
        profile_id: str,
    ) -> UnlockedProfile | None:
        unlock = self._db.unlocked_profiles.get((user_id, profile_id))
        return deepcopy(unlock) if unlock is not None else None

    async def add_unlocked_profile(self, unlock: UnlockedProfile) -> None:
        self._db.unlocked_profiles[(unlock.user_id, unlock.profile_id)] = deepcopy(
            unlock
        )


class FakeCatalogRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def get_item(self, item_id: str) -> CatalogItem | None:
        item = self._db.catalog.get(item_id)
        return deepcopy(item) if item is not None else None

    async def list_active_items(
        self,
        kind: ItemKind | None = None,
    ) -> list[CatalogItem]:
        items = [
            deepcopy(item)
            for item in self._db.catalog.values()
            if item.is_active and (kind is None or item.item_kind == kind)
        ]
        items.sort(key=lambda item: (item.display_order, item.id))
        return items


class FakeDiscountRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def list_active_rules(self) -> list[DiscountRule]:
        return [deepcopy(r) for r in self._db.discounts.values() if r.is_active]


class FakeServiceOrderRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def add(self, order: ServiceOrder) -> None:
        self._db.service_orders[order.id] = deepcopy(order)

    async def get(self, service_order_id: str) -> ServiceOrder | None:
        order = self._db.service_orders.get(service_order_id)
        return deepcopy(order) if order is not None else None


class FakeIdempotencyRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def get(
        self,
        operation: str,
        idempotency_key: str,
    ) -> IdempotencyRecord | None:
        rec = self._db.idempotency.get((operation, idempotency_key))
        return deepcopy(rec) if rec is not None else None

    async def save(self, record: IdempotencyRecord) -> None:
        self._db.idempotency[(record.operation, record.idempotency_key)] = deepcopy(
            record
        )


class FakeConfigRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def get_all(self) -> dict[str, Any]:
        return deepcopy(self._db.config)

    async def get_value(self, key: str, default: Any = None) -> Any:
        return deepcopy(self._db.config.get(key, default))


class FakeOrdersUnitOfWork:
    """Transactional in-memory UnitOfWork with rollback semantics."""

    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db
        self._snapshot: FakeOrdersDatabase | None = None
        self._committed = False
        self.wallets = FakeWalletRepository(db)
        self.catalog = FakeCatalogRepository(db)
        self.discounts = FakeDiscountRepository(db)
        self.service_orders = FakeServiceOrderRepository(db)
        self.idempotency = FakeIdempotencyRepository(db)
        self.config = FakeConfigRepository(db)

    async def __aenter__(self) -> FakeOrdersUnitOfWork:
        self._snapshot = deepcopy(self._db)
        self._committed = False
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None or not self._committed:
            await self.rollback()

    async def commit(self) -> None:
        self._committed = True

    async def rollback(self) -> None:
        if self._snapshot is not None:
            self._db.__dict__.update(self._snapshot.__dict__)


@dataclass(slots=True)
class OrdersTestHarness:
    db: FakeOrdersDatabase
    container: OrdersContainer


def build_test_harness(
    *,
    settings: OrdersSettings | None = None,
) -> OrdersTestHarness:
    db = FakeOrdersDatabase()
    cfg = settings or OrdersSettings(
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
        approval_token_secret="test-approval-secret",
        anonymization_salt="test-anon-salt",
        razorpay_mode="fake",
    )

    def uow_factory() -> FakeOrdersUnitOfWork:
        return FakeOrdersUnitOfWork(db)

    async def check_db_ready() -> bool:
        return db.db_ready

    container = OrdersContainer(
        settings=cfg,
        check_entitlement=CheckEntitlementUseCase(uow_factory),
        direct_spend=DirectSpendCreditsUseCase(uow_factory),
        get_offers=GetPersonalizedOffersUseCase(uow_factory),
        get_balance_history=GetUserBalanceHistoryUseCase(uow_factory),
        check_db_ready=check_db_ready,
    )
    return OrdersTestHarness(db=db, container=container)
