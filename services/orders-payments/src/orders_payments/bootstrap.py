"""Composition root for orders-payments."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shared.alerts import AlertSink, build_alert_sink
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from orders_payments.adapters.clients.brain_callback_client import (
    HttpConversationBrainCallbackClient,
)
from orders_payments.adapters.db.uow import SqlAlchemyOrdersUnitOfWork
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
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.application.spend_use_case import DirectSpendCreditsUseCase
from orders_payments.domain.discount_engine import DiscountEngine
from orders_payments.domain.entitlement_pipeline import EntitlementPipeline
from orders_payments.settings import OrdersSettings
from orders_payments.worker.runner import OrdersWorkerRunner


@dataclass(slots=True)
class OrdersContainer:
    settings: OrdersSettings
    check_entitlement: CheckEntitlementUseCase
    direct_spend: DirectSpendCreditsUseCase
    get_offers: GetPersonalizedOffersUseCase
    get_balance_history: GetUserBalanceHistoryUseCase
    check_db_ready: Callable[[], Awaitable[bool]]
    reserve_hold: ReserveHoldUseCase
    heartbeat_hold: HeartbeatHoldUseCase
    commit_hold: CommitHoldUseCase
    release_hold: ReleaseHoldUseCase
    release_orphan_holds: ReleaseOrphanHoldsUseCase
    dispatch_outbox: DispatchOutboxBatchUseCase | None = None
    callback_client: HttpConversationBrainCallbackClient | None = None
    worker_runner: OrdersWorkerRunner | None = None
    alert_sink: AlertSink | None = None
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None


def build_container(
    settings: OrdersSettings | None = None,
    *,
    enable_background_workers: bool = False,
) -> OrdersContainer:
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
    alert_sink = build_alert_sink(cfg.alert_webhook_url)
    callback_client = HttpConversationBrainCallbackClient(
        base_url=cfg.conversation_brain_base_url,
        internal_api_key=cfg.internal_api_key,
    )
    release_orphan_holds = ReleaseOrphanHoldsUseCase(
        uow_factory,
        alert_sink=alert_sink,
    )
    dispatch_outbox = DispatchOutboxBatchUseCase(
        uow_factory,
        callback_client,
        alert_sink=alert_sink,
    )
    worker_runner = (
        OrdersWorkerRunner(
            release_orphan_holds=release_orphan_holds,
            dispatch_outbox=dispatch_outbox,
        )
        if enable_background_workers
        else None
    )

    return OrdersContainer(
        settings=cfg,
        check_entitlement=CheckEntitlementUseCase(uow_factory, pipeline=pipeline),
        direct_spend=DirectSpendCreditsUseCase(uow_factory),
        get_offers=GetPersonalizedOffersUseCase(
            uow_factory, discount_engine=discount_engine
        ),
        get_balance_history=GetUserBalanceHistoryUseCase(uow_factory),
        check_db_ready=check_db_ready,
        reserve_hold=ReserveHoldUseCase(uow_factory),
        heartbeat_hold=HeartbeatHoldUseCase(uow_factory),
        commit_hold=CommitHoldUseCase(uow_factory),
        release_hold=ReleaseHoldUseCase(uow_factory),
        release_orphan_holds=release_orphan_holds,
        dispatch_outbox=dispatch_outbox,
        callback_client=callback_client,
        worker_runner=worker_runner,
        alert_sink=alert_sink,
        engine=engine,
        session_factory=session_factory,
    )
