"""Async SQLAlchemy UnitOfWork for db_orders."""

from __future__ import annotations

from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from orders_payments.adapters.db.repositories import (
    ServiceConfigCache,
    SqlAlchemyCallbackOutboxRepository,
    SqlAlchemyCatalogRepository,
    SqlAlchemyConfigRepository,
    SqlAlchemyCreditHoldRepository,
    SqlAlchemyDiscountRepository,
    SqlAlchemyHousekeepingRepository,
    SqlAlchemyIdempotencyRepository,
    SqlAlchemyManualClaimRepository,
    SqlAlchemyMetricsRepository,
    SqlAlchemyPaymentOrderRepository,
    SqlAlchemyServiceOrderRepository,
    SqlAlchemyWalletRepository,
    SqlAlchemyWebhookJobRepository,
)


class SqlAlchemyOrdersUnitOfWork:
    """Async UnitOfWork managing a single SQLAlchemy transaction for db_orders."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        config_cache: ServiceConfigCache | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._config_cache = config_cache
        self._session: AsyncSession | None = None
        self._wallets: SqlAlchemyWalletRepository | None = None
        self._catalog: SqlAlchemyCatalogRepository | None = None
        self._discounts: SqlAlchemyDiscountRepository | None = None
        self._service_orders: SqlAlchemyServiceOrderRepository | None = None
        self._holds: SqlAlchemyCreditHoldRepository | None = None
        self._outbox: SqlAlchemyCallbackOutboxRepository | None = None
        self._payment_orders: SqlAlchemyPaymentOrderRepository | None = None
        self._manual_claims: SqlAlchemyManualClaimRepository | None = None
        self._webhook_jobs: SqlAlchemyWebhookJobRepository | None = None
        self._idempotency: SqlAlchemyIdempotencyRepository | None = None
        self._config: SqlAlchemyConfigRepository | None = None
        self._metrics: SqlAlchemyMetricsRepository | None = None
        self._housekeeping: SqlAlchemyHousekeepingRepository | None = None

    @property
    def wallets(self) -> SqlAlchemyWalletRepository:
        if self._wallets is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._wallets

    @property
    def catalog(self) -> SqlAlchemyCatalogRepository:
        if self._catalog is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._catalog

    @property
    def discounts(self) -> SqlAlchemyDiscountRepository:
        if self._discounts is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._discounts

    @property
    def service_orders(self) -> SqlAlchemyServiceOrderRepository:
        if self._service_orders is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._service_orders

    @property
    def holds(self) -> SqlAlchemyCreditHoldRepository:
        if self._holds is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._holds

    @property
    def outbox(self) -> SqlAlchemyCallbackOutboxRepository:
        if self._outbox is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._outbox

    @property
    def payment_orders(self) -> SqlAlchemyPaymentOrderRepository:
        if self._payment_orders is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._payment_orders

    @property
    def manual_claims(self) -> SqlAlchemyManualClaimRepository:
        if self._manual_claims is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._manual_claims

    @property
    def webhook_jobs(self) -> SqlAlchemyWebhookJobRepository:
        if self._webhook_jobs is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._webhook_jobs

    @property
    def idempotency(self) -> SqlAlchemyIdempotencyRepository:
        if self._idempotency is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._idempotency

    @property
    def config(self) -> SqlAlchemyConfigRepository:
        if self._config is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._config

    @property
    def metrics(self) -> SqlAlchemyMetricsRepository:
        if self._metrics is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._metrics

    @property
    def housekeeping(self) -> SqlAlchemyHousekeepingRepository:
        if self._housekeeping is None:
            raise RuntimeError("UnitOfWork must be entered before accessing repos")
        return self._housekeeping

    async def __aenter__(self) -> SqlAlchemyOrdersUnitOfWork:
        self._session = self._session_factory()
        self._wallets = SqlAlchemyWalletRepository(self._session)
        self._catalog = SqlAlchemyCatalogRepository(self._session)
        self._discounts = SqlAlchemyDiscountRepository(self._session)
        self._service_orders = SqlAlchemyServiceOrderRepository(self._session)
        self._holds = SqlAlchemyCreditHoldRepository(self._session)
        self._outbox = SqlAlchemyCallbackOutboxRepository(self._session)
        self._payment_orders = SqlAlchemyPaymentOrderRepository(self._session)
        self._manual_claims = SqlAlchemyManualClaimRepository(self._session)
        self._webhook_jobs = SqlAlchemyWebhookJobRepository(self._session)
        self._idempotency = SqlAlchemyIdempotencyRepository(self._session)
        self._config = SqlAlchemyConfigRepository(
            self._session, cache=self._config_cache
        )
        self._metrics = SqlAlchemyMetricsRepository(self._session)
        self._housekeeping = SqlAlchemyHousekeepingRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        try:
            if exc_type is not None:
                await self._session.rollback()
        finally:
            await self._session.close()
            self._session = None
            self._wallets = None
            self._catalog = None
            self._discounts = None
            self._service_orders = None
            self._holds = None
            self._outbox = None
            self._payment_orders = None
            self._manual_claims = None
            self._webhook_jobs = None
            self._idempotency = None
            self._config = None
            self._metrics = None
            self._housekeeping = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork is not active")
        await self._session.commit()

    async def rollback(self) -> None:
        if self._session is None:
            raise RuntimeError("UnitOfWork is not active")
        await self._session.rollback()
