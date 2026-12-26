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
from orders_payments.adapters.db.defaults import default_service_config
from orders_payments.adapters.db.repositories import ServiceConfigCache
from orders_payments.adapters.db.uow import SqlAlchemyOrdersUnitOfWork
from orders_payments.adapters.providers.fake_razorpay_adapter import (
    FakeRazorpayAdapter,
)
from orders_payments.adapters.providers.razorpay_adapter import RazorpayAdapter
from orders_payments.application.admin_use_case import (
    AdjustCreditsUseCase,
    ConfigUseCase,
    GetMetricsUseCase,
    RefundPaymentOrderUseCase,
    ReverseServiceOrderUseCase,
)
from orders_payments.application.anonymize_use_case import (
    AnonymizeUserFinancialsUseCase,
)
from orders_payments.application.catalog_use_case import GetPersonalizedOffersUseCase
from orders_payments.application.entitlement_use_case import CheckEntitlementUseCase
from orders_payments.application.expiry_use_case import (
    ExpireCreditLotsUseCase,
    PruneHousekeepingUseCase,
)
from orders_payments.application.history_use_case import GetUserBalanceHistoryUseCase
from orders_payments.application.hold_use_case import (
    CommitHoldUseCase,
    HeartbeatHoldUseCase,
    ReleaseHoldUseCase,
    ReleaseOrphanHoldsUseCase,
    ReserveHoldUseCase,
)
from orders_payments.application.manual_claim_use_case import (
    ApproveManualClaimUseCase,
    ExpireStaleClaimsAndOrdersUseCase,
    RejectManualClaimUseCase,
    SubmitManualClaimUseCase,
)
from orders_payments.application.outbox_use_case import DispatchOutboxBatchUseCase
from orders_payments.application.payment_use_case import StartPaymentFlowUseCase
from orders_payments.application.spend_use_case import DirectSpendCreditsUseCase
from orders_payments.application.webhook_use_case import (
    IngestRazorpayWebhookUseCase,
    ProcessWebhookJobUseCase,
)
from orders_payments.domain.discount_engine import DiscountEngine
from orders_payments.domain.entitlement_pipeline import EntitlementPipeline
from orders_payments.ports.providers import PaymentGatewayAdapter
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
    start_payment: StartPaymentFlowUseCase
    ingest_razorpay_webhook: IngestRazorpayWebhookUseCase
    process_webhook_jobs: ProcessWebhookJobUseCase
    submit_manual_claim: SubmitManualClaimUseCase
    approve_manual_claim: ApproveManualClaimUseCase
    reject_manual_claim: RejectManualClaimUseCase
    expire_stale_claims_and_orders: ExpireStaleClaimsAndOrdersUseCase
    expire_credit_lots: ExpireCreditLotsUseCase
    prune_housekeeping: PruneHousekeepingUseCase
    refund_payment_order: RefundPaymentOrderUseCase
    reverse_service_order: ReverseServiceOrderUseCase
    adjust_credits: AdjustCreditsUseCase
    config_use_case: ConfigUseCase
    get_metrics: GetMetricsUseCase
    anonymize_user: AnonymizeUserFinancialsUseCase
    dispatch_outbox: DispatchOutboxBatchUseCase | None = None
    payment_gateway: PaymentGatewayAdapter | None = None
    callback_client: HttpConversationBrainCallbackClient | None = None
    worker_runner: OrdersWorkerRunner | None = None
    alert_sink: AlertSink | None = None
    engine: AsyncEngine | None = None
    session_factory: async_sessionmaker[AsyncSession] | None = None

    async def close(self) -> None:
        if self.worker_runner is not None:
            await self.worker_runner.stop()
        if self.callback_client is not None:
            await self.callback_client.aclose()
        if isinstance(self.payment_gateway, RazorpayAdapter):
            await self.payment_gateway.aclose()
        if self.engine is not None:
            await self.engine.dispose()


def build_container(
    settings: OrdersSettings | None = None,
    *,
    enable_background_workers: bool = False,
) -> OrdersContainer:
    cfg = settings or OrdersSettings()
    engine = create_async_engine(cfg.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    config_cache = ServiceConfigCache(ttl_seconds=30.0)

    def uow_factory() -> SqlAlchemyOrdersUnitOfWork:
        return SqlAlchemyOrdersUnitOfWork(
            session_factory,
            config_cache=config_cache,
        )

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
    mode = cfg.razorpay_mode.strip().lower()
    payment_gateway: PaymentGatewayAdapter
    if mode == "real":
        payment_gateway = RazorpayAdapter(
            key_id=cfg.razorpay_key_id,
            key_secret=cfg.razorpay_key_secret,
            webhook_secret=cfg.razorpay_webhook_secret,
        )
    elif mode == "fake":
        payment_gateway = FakeRazorpayAdapter(
            webhook_secret=(
                cfg.razorpay_webhook_secret or "test-razorpay-webhook-secret"
            ),
        )
    else:
        raise ValueError(
            f"Unsupported RAZORPAY_MODE={cfg.razorpay_mode!r}; "
            "expected 'real' or 'fake'"
        )

    start_payment = StartPaymentFlowUseCase(
        uow_factory,
        payment_gateway,
        discount_engine=discount_engine,
        alert_sink=alert_sink,
    )
    process_webhook_jobs = ProcessWebhookJobUseCase(
        uow_factory,
        alert_sink=alert_sink,
    )
    ingest_razorpay_webhook = IngestRazorpayWebhookUseCase(
        uow_factory,
        payment_gateway,
        process_webhook_job=process_webhook_jobs,
        alert_sink=alert_sink,
    )
    submit_manual_claim = SubmitManualClaimUseCase(
        uow_factory,
        approval_token_secret=cfg.approval_token_secret,
        public_admin_base_url=cfg.public_admin_base_url,
        alert_sink=alert_sink,
    )
    approve_manual_claim = ApproveManualClaimUseCase(
        uow_factory,
        alert_sink=alert_sink,
    )
    reject_manual_claim = RejectManualClaimUseCase(uow_factory)
    expire_stale_claims_and_orders = ExpireStaleClaimsAndOrdersUseCase(uow_factory)
    expire_credit_lots = ExpireCreditLotsUseCase(uow_factory)
    prune_housekeeping = PruneHousekeepingUseCase(uow_factory)
    refund_payment_order = RefundPaymentOrderUseCase(uow_factory)
    reverse_service_order = ReverseServiceOrderUseCase(uow_factory)
    adjust_credits = AdjustCreditsUseCase(uow_factory)
    config_use_case = ConfigUseCase(
        uow_factory,
        allowed_keys=frozenset(default_service_config()),
    )
    get_metrics = GetMetricsUseCase(uow_factory)
    anonymize_user = AnonymizeUserFinancialsUseCase(
        uow_factory,
        anonymization_salt=cfg.anonymization_salt,
    )
    worker_runner = (
        OrdersWorkerRunner(
            release_orphan_holds=release_orphan_holds,
            dispatch_outbox=dispatch_outbox,
            process_webhook_jobs=process_webhook_jobs,
            expire_stale_claims_and_orders=expire_stale_claims_and_orders,
            expire_credit_lots=expire_credit_lots,
            prune_housekeeping=prune_housekeeping,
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
        payment_gateway=payment_gateway,
        start_payment=start_payment,
        ingest_razorpay_webhook=ingest_razorpay_webhook,
        process_webhook_jobs=process_webhook_jobs,
        submit_manual_claim=submit_manual_claim,
        approve_manual_claim=approve_manual_claim,
        reject_manual_claim=reject_manual_claim,
        expire_stale_claims_and_orders=expire_stale_claims_and_orders,
        expire_credit_lots=expire_credit_lots,
        prune_housekeeping=prune_housekeeping,
        refund_payment_order=refund_payment_order,
        reverse_service_order=reverse_service_order,
        adjust_credits=adjust_credits,
        config_use_case=config_use_case,
        get_metrics=get_metrics,
        anonymize_user=anonymize_user,
        callback_client=callback_client,
        worker_runner=worker_runner,
        alert_sink=alert_sink,
        engine=engine,
        session_factory=session_factory,
    )
