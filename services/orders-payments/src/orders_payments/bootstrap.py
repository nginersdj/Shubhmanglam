"""Composition root for orders-payments."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from orders_payments.adapters.db.uow import SqlAlchemyOrdersUnitOfWork
from orders_payments.application.catalog_use_case import GetPersonalizedOffersUseCase
from orders_payments.application.entitlement_use_case import CheckEntitlementUseCase
from orders_payments.application.history_use_case import GetUserBalanceHistoryUseCase
from orders_payments.application.spend_use_case import DirectSpendCreditsUseCase
from orders_payments.domain.discount_engine import DiscountEngine
from orders_payments.domain.entitlement_pipeline import EntitlementPipeline
from orders_payments.settings import OrdersSettings


@dataclass(slots=True)
class OrdersContainer:
    settings: OrdersSettings
    check_entitlement: CheckEntitlementUseCase
    direct_spend: DirectSpendCreditsUseCase
    get_offers: GetPersonalizedOffersUseCase
    get_balance_history: GetUserBalanceHistoryUseCase
    check_db_ready: Callable[[], Awaitable[bool]]
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None


def build_container(settings: OrdersSettings | None = None) -> OrdersContainer:
    cfg = settings or OrdersSettings()
    engine = create_async_engine(cfg.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    def uow_factory() -> SqlAlchemyOrdersUnitOfWork:
        return SqlAlchemyOrdersUnitOfWork(session_factory)

    async def check_db_ready() -> bool:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    pipeline = EntitlementPipeline()
    discount_engine = DiscountEngine()

    return OrdersContainer(
        settings=cfg,
        check_entitlement=CheckEntitlementUseCase(uow_factory, pipeline=pipeline),
        direct_spend=DirectSpendCreditsUseCase(uow_factory),
        get_offers=GetPersonalizedOffersUseCase(
            uow_factory, discount_engine=discount_engine
        ),
        get_balance_history=GetUserBalanceHistoryUseCase(uow_factory),
        check_db_ready=check_db_ready,
        engine=engine,
        session_factory=session_factory,
    )
