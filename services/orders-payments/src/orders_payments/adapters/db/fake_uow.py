"""In-memory fake UnitOfWork and repositories for unit and contract tests."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from shared.alerts import AlertPayload

from orders_payments.adapters.clients.brain_callback_client import (
    FakeBrainCallbackClient,
)
from orders_payments.adapters.db.defaults import (
    default_catalog_items,
    default_service_config,
)
from orders_payments.adapters.providers.fake_razorpay_adapter import (
    FakeRazorpayAdapter,
)
from orders_payments.application.catalog_use_case import GetPersonalizedOffersUseCase
from orders_payments.application.entitlement_use_case import CheckEntitlementUseCase
from orders_payments.application.history_use_case import GetUserBalanceHistoryUseCase
from orders_payments.application.hold_use_case import (
    CommitHoldUseCase,
    HeartbeatHoldUseCase,
    ReleaseHoldUseCase,
    ReleaseOrphanHoldsUseCase,
    ReserveHoldUseCase,
)
from orders_payments.application.payment_use_case import StartPaymentFlowUseCase
from orders_payments.application.spend_use_case import DirectSpendCreditsUseCase
from orders_payments.application.webhook_use_case import (
    IngestRazorpayWebhookUseCase,
    ProcessWebhookJobUseCase,
)
from orders_payments.bootstrap import OrdersContainer
from orders_payments.domain.entities import (
    CallbackOutboxEntry,
    CatalogItem,
    CreditHold,
    CreditHoldStatus,
    CreditLedgerEntry,
    CreditLot,
    DiscountRule,
    IdempotencyRecord,
    ItemKind,
    OutboxStatus,
    PaymentOrder,
    PaymentOrderStatus,
    ServiceOrder,
    UnlockedProfile,
    UserWallet,
    WebhookJob,
    WebhookJobStatus,
)
from orders_payments.domain.errors import HoldAlreadyActiveError
from orders_payments.settings import OrdersSettings

__all__ = [
    "FakeAlertSink",
    "FakeBrainCallbackClient",
    "FakeOrdersDatabase",
    "FakeOrdersUnitOfWork",
    "OrdersTestHarness",
    "build_test_harness",
]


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
        self.holds: dict[str, CreditHold] = {}
        self.outbox: dict[str, CallbackOutboxEntry] = {}
        self.payment_orders: dict[str, PaymentOrder] = {}
        self.webhook_jobs: dict[str, WebhookJob] = {}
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

    async def get_lot_for_update(self, lot_id: str) -> CreditLot | None:
        lot = self._db.lots.get(lot_id)
        return deepcopy(lot) if lot is not None else None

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

    async def get_for_update(self, service_order_id: str) -> ServiceOrder | None:
        return await self.get(service_order_id)

    async def save(self, order: ServiceOrder) -> None:
        self._db.service_orders[order.id] = deepcopy(order)


class FakeCreditHoldRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def add(self, hold: CreditHold) -> None:
        if hold.status == CreditHoldStatus.ACTIVE:
            for existing in self._db.holds.values():
                if (
                    existing.user_id == hold.user_id
                    and existing.status == CreditHoldStatus.ACTIVE
                ):
                    raise HoldAlreadyActiveError()
        self._db.holds[hold.id] = deepcopy(hold)

    async def get(self, hold_id: str) -> CreditHold | None:
        hold = self._db.holds.get(hold_id)
        return deepcopy(hold) if hold is not None else None

    async def get_for_update(self, hold_id: str) -> CreditHold | None:
        return await self.get(hold_id)

    async def get_active_for_user(self, user_id: str) -> CreditHold | None:
        for hold in self._db.holds.values():
            if hold.user_id == user_id and hold.status == CreditHoldStatus.ACTIVE:
                return deepcopy(hold)
        return None

    async def save(self, hold: CreditHold) -> None:
        self._db.holds[hold.id] = deepcopy(hold)

    async def list_expired_active_for_update(
        self,
        *,
        orphan_cutoff: datetime,
        now: datetime,
        limit: int = 100,
    ) -> list[CreditHold]:
        matches = [
            deepcopy(h)
            for h in self._db.holds.values()
            if h.status == CreditHoldStatus.ACTIVE
            and (h.last_heartbeat_at < orphan_cutoff or h.expires_at <= now)
        ]
        matches.sort(key=lambda h: (h.created_at, h.id))
        return matches[:limit]


class FakeCallbackOutboxRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def add(self, entry: CallbackOutboxEntry) -> None:
        self._db.outbox[entry.id] = deepcopy(entry)

    async def claim_due_batch(
        self,
        *,
        now: datetime,
        lock_until: datetime,
        limit: int = 50,
    ) -> list[CallbackOutboxEntry]:
        due = [
            entry
            for entry in self._db.outbox.values()
            if entry.status in (OutboxStatus.PENDING, OutboxStatus.FAILED_RETRY)
            and entry.run_at <= now
            and (entry.locked_until is None or entry.locked_until <= now)
        ]
        due.sort(key=lambda e: (e.run_at, e.id))
        claimed: list[CallbackOutboxEntry] = []
        for entry in due[:limit]:
            entry.locked_until = lock_until
            claimed.append(deepcopy(entry))
        return claimed

    async def save(self, entry: CallbackOutboxEntry) -> None:
        self._db.outbox[entry.id] = deepcopy(entry)


class FakePaymentOrderRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def add(self, order: PaymentOrder) -> None:
        self._db.payment_orders[order.id] = deepcopy(order)

    async def get(self, order_id: str) -> PaymentOrder | None:
        order = self._db.payment_orders.get(order_id)
        return deepcopy(order) if order is not None else None

    async def get_for_update(self, order_id: str) -> PaymentOrder | None:
        return await self.get(order_id)

    async def find_reusable_awaiting_payment(
        self,
        *,
        user_id: str,
        pack_id: str,
        payment_mode: str,
        now: datetime,
    ) -> PaymentOrder | None:
        matches = [
            deepcopy(o)
            for o in self._db.payment_orders.values()
            if o.user_id == user_id
            and o.pack_id == pack_id
            and o.payment_mode == payment_mode
            and o.status == PaymentOrderStatus.AWAITING_PAYMENT
            and o.link_expires_at is not None
            and o.link_expires_at > now
        ]
        if not matches:
            return None
        matches.sort(
            key=lambda o: (o.link_expires_at or datetime.min.replace(tzinfo=UTC), o.id),
            reverse=True,
        )
        return matches[0]

    async def find_by_provider_link_id_for_update(
        self,
        provider_link_id: str,
    ) -> PaymentOrder | None:
        for order in self._db.payment_orders.values():
            if order.provider_link_id == provider_link_id:
                return deepcopy(order)
        return None

    async def find_by_reference_code_for_update(
        self,
        reference_code: str,
    ) -> PaymentOrder | None:
        for order in self._db.payment_orders.values():
            if order.reference_code == reference_code:
                return deepcopy(order)
        return None

    async def save(self, order: PaymentOrder) -> None:
        self._db.payment_orders[order.id] = deepcopy(order)


class FakeWebhookJobRepository:
    def __init__(self, db: FakeOrdersDatabase) -> None:
        self._db = db

    async def insert_if_absent(self, job: WebhookJob) -> bool:
        for existing in self._db.webhook_jobs.values():
            if existing.provider_event_id == job.provider_event_id:
                return False
        self._db.webhook_jobs[job.id] = deepcopy(job)
        return True

    async def get_by_provider_event_id(
        self,
        provider_event_id: str,
    ) -> WebhookJob | None:
        for job in self._db.webhook_jobs.values():
            if job.provider_event_id == provider_event_id:
                return deepcopy(job)
        return None

    async def claim_due_batch(
        self,
        *,
        now: datetime,
        lock_until: datetime,
        limit: int = 50,
    ) -> list[WebhookJob]:
        due = [
            job
            for job in self._db.webhook_jobs.values()
            if job.status
            in (
                WebhookJobStatus.PENDING,
                WebhookJobStatus.FAILED_RETRY,
                WebhookJobStatus.PROCESSING,
            )
            and job.run_at <= now
            and (job.locked_until is None or job.locked_until <= now)
        ]
        due.sort(key=lambda j: (j.run_at, j.id))
        claimed: list[WebhookJob] = []
        for job in due[:limit]:
            job.status = WebhookJobStatus.PROCESSING
            job.locked_until = lock_until
            job.updated_at = now
            claimed.append(deepcopy(job))
        return claimed

    async def save(self, job: WebhookJob) -> None:
        self._db.webhook_jobs[job.id] = deepcopy(job)


class FakeAlertSink:
    """In-memory AlertSink capturing emitted operational alerts."""

    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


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
        self.holds = FakeCreditHoldRepository(db)
        self.outbox = FakeCallbackOutboxRepository(db)
        self.payment_orders = FakePaymentOrderRepository(db)
        self.webhook_jobs = FakeWebhookJobRepository(db)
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

    alert_sink = FakeAlertSink()
    payment_gateway = FakeRazorpayAdapter(
        webhook_secret=cfg.razorpay_webhook_secret or "test-razorpay-webhook-secret",
    )
    process_webhook_jobs = ProcessWebhookJobUseCase(uow_factory, alert_sink=alert_sink)
    container = OrdersContainer(
        settings=cfg,
        check_entitlement=CheckEntitlementUseCase(uow_factory),
        direct_spend=DirectSpendCreditsUseCase(uow_factory),
        get_offers=GetPersonalizedOffersUseCase(uow_factory),
        get_balance_history=GetUserBalanceHistoryUseCase(uow_factory),
        check_db_ready=check_db_ready,
        reserve_hold=ReserveHoldUseCase(uow_factory),
        heartbeat_hold=HeartbeatHoldUseCase(uow_factory),
        commit_hold=CommitHoldUseCase(uow_factory),
        release_hold=ReleaseHoldUseCase(uow_factory),
        release_orphan_holds=ReleaseOrphanHoldsUseCase(
            uow_factory, alert_sink=alert_sink
        ),
        payment_gateway=payment_gateway,
        start_payment=StartPaymentFlowUseCase(
            uow_factory, payment_gateway, alert_sink=alert_sink
        ),
        ingest_razorpay_webhook=IngestRazorpayWebhookUseCase(
            uow_factory,
            payment_gateway,
            process_webhook_job=process_webhook_jobs,
            alert_sink=alert_sink,
        ),
        process_webhook_jobs=process_webhook_jobs,
        alert_sink=alert_sink,
    )
    return OrdersTestHarness(db=db, container=container)
