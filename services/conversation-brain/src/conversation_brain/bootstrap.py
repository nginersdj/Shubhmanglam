"""Composition root wiring DB, HTTP clients, use cases, and workers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shared.alerts import AlertSink, build_alert_sink
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.http_client import SharedHttpClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from conversation_brain.adapters.clients.astrology_client import HttpAstrologyClient
from conversation_brain.adapters.clients.gateway_client import (
    HttpMessagingGatewayClient,
)
from conversation_brain.adapters.clients.llm_client import HttpLlmClient
from conversation_brain.adapters.clients.media_client import HttpMediaClient
from conversation_brain.adapters.clients.orders_client import HttpOrdersClient
from conversation_brain.adapters.clients.voice_client import HttpVoiceSpeechClient
from conversation_brain.adapters.db.uow import SqlAlchemyBrainUnitOfWork
from conversation_brain.adapters.providers.llm_scripture_adapter import (
    LlmScriptureAdapter,
)
from conversation_brain.application.admin_user_use_case import AdminUserUseCase
from conversation_brain.application.credits_released_use_case import (
    CreditsReleasedUseCase,
)
from conversation_brain.application.crisis_checkin_use_case import CrisisCheckInUseCase
from conversation_brain.application.delayed_flow_use_case import DelayedFlowUseCase
from conversation_brain.application.delivery_status_use_case import (
    DeliveryStatusUseCase,
)
from conversation_brain.application.entitlement_service import EntitlementService
from conversation_brain.application.followup_service import FollowUpService
from conversation_brain.application.hold_settlement_outbox_use_case import (
    HoldSettlementOutboxUseCase,
)
from conversation_brain.application.outbound_notification_use_case import (
    OutboundNotificationUseCase,
)
from conversation_brain.application.payment_confirmed_use_case import (
    PaymentConfirmedUseCase,
)
from conversation_brain.application.process_turn_use_case import ProcessTurnUseCase
from conversation_brain.application.receive_turn_use_case import ReceiveTurnUseCase
from conversation_brain.domain.flows.transitions import StageTransitionGuard
from conversation_brain.ports.clients import (
    AstrologyClient,
    LlmClient,
    MediaClient,
    MessagingGatewayClient,
    OrdersClient,
    VoiceSpeechClient,
)
from conversation_brain.ports.providers import ScriptureKnowledgePort
from conversation_brain.ports.repositories import BrainUnitOfWork
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from conversation_brain.worker.runner import BrainWorkerRunner


@dataclass
class BrainContainer:
    """Holds wired application dependencies and owned resources."""

    settings: BrainSettings
    uow_factory: Callable[[], BrainUnitOfWork]
    gateway_client: MessagingGatewayClient
    orders_client: OrdersClient
    media_client: MediaClient
    astrology_client: AstrologyClient
    llm_client: LlmClient
    alert_sink: AlertSink
    config_store: RuntimeConfigStore
    receive_turn_use_case: ReceiveTurnUseCase
    process_turn_use_case: ProcessTurnUseCase
    outbox_use_case: HoldSettlementOutboxUseCase
    crisis_checkin_use_case: CrisisCheckInUseCase
    admin_user_use_case: AdminUserUseCase
    delivery_status_use_case: DeliveryStatusUseCase
    payment_confirmed_use_case: PaymentConfirmedUseCase
    credits_released_use_case: CreditsReleasedUseCase
    delayed_flow_use_case: DelayedFlowUseCase
    outbound_notification_use_case: OutboundNotificationUseCase
    worker_runner: BrainWorkerRunner
    db_healthcheck: Callable[[], Awaitable[bool]]
    owned_engine: AsyncEngine | None = None
    owned_http_clients: tuple[SharedHttpClient, ...] = ()
    seed_config_on_startup: bool = False

    async def startup(self) -> None:
        if self.seed_config_on_startup:
            await self.config_store.startup_seed()
        if self.settings.enable_workers:
            self.worker_runner.start()

    async def shutdown(self) -> None:
        await self.worker_runner.stop()
        for client in self.owned_http_clients:
            await client.aclose()
        if self.owned_engine is not None:
            await self.owned_engine.dispose()


def build_container(
    *,
    settings: BrainSettings | None = None,
    uow_factory: Callable[[], BrainUnitOfWork] | None = None,
    gateway_client: MessagingGatewayClient | None = None,
    orders_client: OrdersClient | None = None,
    media_client: MediaClient | None = None,
    astrology_client: AstrologyClient | None = None,
    llm_client: LlmClient | None = None,
    voice_client: VoiceSpeechClient | None = None,
    scripture_port: ScriptureKnowledgePort | None = None,
    alert_sink: AlertSink | None = None,
    config_store: RuntimeConfigStore | None = None,
    db_healthcheck: Callable[[], Awaitable[bool]] | None = None,
) -> BrainContainer:
    resolved_settings = settings or BrainSettings()

    owned_engine: AsyncEngine | None = None
    owned_http_clients: list[SharedHttpClient] = []
    seed_config_on_startup = False

    if uow_factory is None or config_store is None or db_healthcheck is None:
        owned_engine = create_async_engine(
            resolved_settings.database_url,
            pool_size=resolved_settings.db_pool_size,
            max_overflow=resolved_settings.db_max_overflow,
            pool_pre_ping=True,
        )
        session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            owned_engine,
            expire_on_commit=False,
        )
        if uow_factory is None:

            def _default_uow_factory(
                sf: async_sessionmaker[AsyncSession] = session_factory,
            ) -> BrainUnitOfWork:
                return SqlAlchemyBrainUnitOfWork(sf)

            uow_factory = _default_uow_factory

        if config_store is None:
            config_store = RuntimeConfigStore(
                PostgresConfigRepository(owned_engine),
                defaults=DEFAULT_RUNTIME_CONFIG,
            )
            seed_config_on_startup = True

        if db_healthcheck is None:

            async def _default_db_healthcheck(
                eng: AsyncEngine = owned_engine,
            ) -> bool:
                try:
                    async with eng.connect() as conn:
                        await conn.execute(text("SELECT 1"))
                    return True
                except Exception:
                    return False

            db_healthcheck = _default_db_healthcheck

    if gateway_client is None:
        gw_http = SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key=resolved_settings.internal_api_key,
            base_url=resolved_settings.messaging_gateway_url,
            timeout_seconds=15.0,
        )
        owned_http_clients.append(gw_http)
        gateway_client = HttpMessagingGatewayClient(gw_http)

    if orders_client is None:
        ord_http = SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key=resolved_settings.internal_api_key,
            base_url=resolved_settings.orders_payments_url,
            timeout_seconds=10.0,
        )
        owned_http_clients.append(ord_http)
        orders_client = HttpOrdersClient(ord_http)

    if media_client is None:
        med_http = SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key=resolved_settings.internal_api_key,
            base_url=resolved_settings.media_storage_url,
            timeout_seconds=15.0,
        )
        owned_http_clients.append(med_http)
        media_client = HttpMediaClient(med_http)

    if astrology_client is None:
        astro_http = SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key=resolved_settings.internal_api_key,
            base_url=resolved_settings.astrology_kundli_url,
            timeout_seconds=25.0,
        )
        owned_http_clients.append(astro_http)
        astrology_client = HttpAstrologyClient(astro_http)

    if llm_client is None:
        llm_http = SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key=resolved_settings.internal_api_key,
            base_url=resolved_settings.llm_service_url,
            timeout_seconds=130.0,
        )
        owned_http_clients.append(llm_http)
        llm_client = HttpLlmClient(llm_http)

    if voice_client is None:
        voice_http = SharedHttpClient(
            caller_service="conversation-brain",
            internal_api_key=resolved_settings.internal_api_key,
            base_url=resolved_settings.voice_speech_url,
            timeout_seconds=185.0,
        )
        owned_http_clients.append(voice_http)
        voice_client = HttpVoiceSpeechClient(voice_http)

    resolved_scripture = scripture_port or LlmScriptureAdapter(llm_client)
    resolved_alerts = alert_sink or build_alert_sink(
        webhook_url=resolved_settings.alert_webhook_url
    )
    stage_guard = StageTransitionGuard(
        strict=resolved_settings.strict_stage_transitions,
        alert_sink=resolved_alerts,
    )
    followup_service = FollowUpService(
        llm_client=llm_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
    )
    entitlement_service = EntitlementService(
        orders_client=orders_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
        stage_guard=stage_guard,
    )

    receive_turn_uc = ReceiveTurnUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
    )
    process_turn_uc = ProcessTurnUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
        llm_client=llm_client,
        voice_client=voice_client,
        astrology_client=astrology_client,
        orders_client=orders_client,
        media_client=media_client,
        scripture_port=resolved_scripture,
        stage_guard=stage_guard,
        followup_service=followup_service,
        entitlement_service=entitlement_service,
    )
    outbox_uc = HoldSettlementOutboxUseCase(
        uow_factory=uow_factory,
        orders_client=orders_client,
        alert_sink=resolved_alerts,
    )
    checkin_uc = CrisisCheckInUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
    )
    admin_user_uc = AdminUserUseCase(
        uow_factory=uow_factory,
        media_client=media_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
    )
    delivery_status_uc = DeliveryStatusUseCase(
        uow_factory=uow_factory,
        alert_sink=resolved_alerts,
    )
    payment_confirmed_uc = PaymentConfirmedUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        config_store=config_store,
    )
    credits_released_uc = CreditsReleasedUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
    )
    delayed_flow_uc = DelayedFlowUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        reading_orchestrator=process_turn_uc.reading_orchestrator,
        config_store=config_store,
        stage_guard=stage_guard,
    )
    outbound_notification_uc = OutboundNotificationUseCase(
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        alert_sink=resolved_alerts,
    )
    worker_runner = BrainWorkerRunner(
        process_turn_use_case=process_turn_uc,
        outbox_use_case=outbox_uc,
        crisis_checkin_use_case=checkin_uc,
        delayed_flow_use_case=delayed_flow_uc,
        outbound_notification_use_case=outbound_notification_uc,
        turn_worker_concurrency=resolved_settings.turn_worker_concurrency,
        reading_concurrency=resolved_settings.reading_concurrency,
        shutdown_drain_sec=float(resolved_settings.worker_shutdown_drain_sec),
    )
    process_turn_uc.reading_orchestrator.set_reading_bulkhead(
        worker_runner.reading_bulkhead
    )

    return BrainContainer(
        settings=resolved_settings,
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        orders_client=orders_client,
        media_client=media_client,
        astrology_client=astrology_client,
        llm_client=llm_client,
        alert_sink=resolved_alerts,
        config_store=config_store,
        receive_turn_use_case=receive_turn_uc,
        process_turn_use_case=process_turn_uc,
        outbox_use_case=outbox_uc,
        crisis_checkin_use_case=checkin_uc,
        admin_user_use_case=admin_user_uc,
        delivery_status_use_case=delivery_status_uc,
        payment_confirmed_use_case=payment_confirmed_uc,
        credits_released_use_case=credits_released_uc,
        delayed_flow_use_case=delayed_flow_uc,
        outbound_notification_use_case=outbound_notification_uc,
        worker_runner=worker_runner,
        db_healthcheck=db_healthcheck,
        owned_engine=owned_engine,
        owned_http_clients=tuple(owned_http_clients),
        seed_config_on_startup=seed_config_on_startup,
    )
