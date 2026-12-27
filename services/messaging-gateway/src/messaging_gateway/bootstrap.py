"""Composition root wiring DB, config store, adapters, and use cases."""

from __future__ import annotations

from dataclasses import dataclass

from shared.alerts import AlertSink, build_alert_sink
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from messaging_gateway.adapters.clients.brain_client import (
    HttpConversationBrainClient,
)
from messaging_gateway.adapters.clients.media_storage_client import (
    HttpMediaStorageClient,
)
from messaging_gateway.adapters.clients.voice_speech_client import (
    HttpVoiceSpeechClient,
)
from messaging_gateway.adapters.db.repositories import check_database_ready
from messaging_gateway.adapters.db.uow import SqlAlchemyGatewayUnitOfWork
from messaging_gateway.adapters.providers.fake_whatsapp_adapter import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.adapters.providers.whatsapp_adapter import WhatsAppAdapter
from messaging_gateway.application.admin_use_cases import (
    GetConfigUseCase,
    GetMetricsUseCase,
    ManageAllowlistUseCase,
    ManageBlocklistUseCase,
    PatchConfigUseCase,
)
from messaging_gateway.application.check_reachability_use_case import (
    CheckReachabilityUseCase,
)
from messaging_gateway.application.dispatch_outbox_use_case import (
    DispatchOutboxUseCase,
)
from messaging_gateway.application.fetch_voice_media_use_case import (
    FetchVoiceMediaUseCase,
)
from messaging_gateway.application.flush_burst_use_case import (
    FlushBurstUseCase,
)
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.application.metrics import GatewayMetrics
from messaging_gateway.application.prune_records_use_case import (
    PruneRecordsUseCase,
)
from messaging_gateway.application.send_message_use_case import (
    SendMessageUseCase,
)
from messaging_gateway.application.show_activity_use_case import (
    ShowActivityUseCase,
)
from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG
from messaging_gateway.ports.clients import (
    ConversationBrainClient,
    MediaStorageClient,
    VoiceSpeechClient,
)
from messaging_gateway.ports.providers import ChannelAdapter
from messaging_gateway.settings import GatewaySettings
from messaging_gateway.worker.runner import GatewayWorkerRunner


@dataclass(slots=True)
class GatewayContainer:
    settings: GatewaySettings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    config_store: RuntimeConfigStore
    channel_adapter: ChannelAdapter
    alert_sink: AlertSink
    metrics: GatewayMetrics
    media_storage_client: MediaStorageClient
    voice_speech_client: VoiceSpeechClient
    brain_client: ConversationBrainClient
    ingest_webhook: IngestWebhookUseCase
    send_message: SendMessageUseCase
    show_activity: ShowActivityUseCase
    check_reachability: CheckReachabilityUseCase
    prune_old_records: PruneRecordsUseCase
    fetch_voice_media: FetchVoiceMediaUseCase
    flush_burst: FlushBurstUseCase
    dispatch_outbox: DispatchOutboxUseCase
    worker_runner: GatewayWorkerRunner
    get_config: GetConfigUseCase
    get_metrics: GetMetricsUseCase
    patch_config: PatchConfigUseCase
    manage_blocklist: ManageBlocklistUseCase
    manage_allowlist: ManageAllowlistUseCase

    async def check_ready(self) -> bool:
        async with self.session_factory() as session:
            return await check_database_ready(session)


def build_channel_adapter(settings: GatewaySettings) -> ChannelAdapter:
    """Build real or fake WhatsApp adapter based on WHATSAPP_MODE."""
    mode = settings.whatsapp_mode.strip().lower()
    if mode == "real":
        return WhatsAppAdapter(
            app_secret=settings.whatsapp_app_secret,
            access_token=settings.whatsapp_access_token,
            phone_number_id=settings.whatsapp_phone_number_id,
            api_base_url=settings.whatsapp_api_base_url,
            api_version=settings.whatsapp_api_version,
        )
    if mode == "fake":
        return FakeWhatsAppAdapter(
            app_secret=settings.whatsapp_app_secret,
            fake_media_base_url=settings.whatsapp_fake_media_base_url or None,
        )
    raise ValueError(
        f"Invalid WHATSAPP_MODE: {settings.whatsapp_mode!r}; expected 'real' or 'fake'"
    )


def build_container(
    settings: GatewaySettings,
    *,
    channel_adapter: ChannelAdapter | None = None,
    media_storage_client: MediaStorageClient | None = None,
    voice_speech_client: VoiceSpeechClient | None = None,
    brain_client: ConversationBrainClient | None = None,
    alert_sink: AlertSink | None = None,
) -> GatewayContainer:
    """Wire all runtime dependencies for messaging-gateway."""
    engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 5},
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    config_repo = PostgresConfigRepository(engine, table_name="service_config")
    config_store = RuntimeConfigStore(
        config_repo,
        DEFAULT_SERVICE_CONFIG,
        ttl_seconds=30.0,
    )
    adapter = channel_adapter or build_channel_adapter(settings)
    resolved_alerts = alert_sink or build_alert_sink(settings.alert_webhook_url)
    resolved_media = media_storage_client or HttpMediaStorageClient(
        base_url=settings.media_storage_url,
        internal_api_key=settings.internal_api_key,
    )
    resolved_voice = voice_speech_client or HttpVoiceSpeechClient(
        base_url=settings.voice_speech_url,
        internal_api_key=settings.internal_api_key,
    )
    resolved_brain = brain_client or HttpConversationBrainClient(
        base_url=settings.conversation_brain_url,
        internal_api_key=settings.internal_api_key,
    )

    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    metrics = GatewayMetrics()
    send_message = SendMessageUseCase(
        uow_factory,
        adapter,
        resolved_media,
        resolved_alerts,
        metrics,
    )
    show_activity = ShowActivityUseCase(uow_factory, adapter)
    check_reachability = CheckReachabilityUseCase(
        uow_factory,
        config_provider=config_store.get_all,
    )
    prune_old_records = PruneRecordsUseCase(uow_factory)

    fetch_voice_media = FetchVoiceMediaUseCase(
        uow_factory,
        adapter,
        resolved_media,
        resolved_alerts,
        config_provider=config_store.get_all,
    )
    flush_burst = FlushBurstUseCase(
        uow_factory,
        adapter,
        resolved_voice,
        resolved_alerts,
        config_provider=config_store.get_all,
        metrics=metrics,
    )
    dispatch_outbox = DispatchOutboxUseCase(
        uow_factory,
        resolved_brain,
        resolved_alerts,
    )
    worker_runner = GatewayWorkerRunner(
        fetch_voice_media=fetch_voice_media,
        flush_burst=flush_burst,
        dispatch_outbox=dispatch_outbox,
        prune_old_records=prune_old_records,
    )

    return GatewayContainer(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        config_store=config_store,
        channel_adapter=adapter,
        alert_sink=resolved_alerts,
        metrics=metrics,
        media_storage_client=resolved_media,
        voice_speech_client=resolved_voice,
        brain_client=resolved_brain,
        ingest_webhook=IngestWebhookUseCase(
            uow_factory,
            adapter,
            config_provider=config_store.get_all,
            metrics=metrics,
        ),
        send_message=send_message,
        show_activity=show_activity,
        check_reachability=check_reachability,
        prune_old_records=prune_old_records,
        fetch_voice_media=fetch_voice_media,
        flush_burst=flush_burst,
        dispatch_outbox=dispatch_outbox,
        worker_runner=worker_runner,
        get_config=GetConfigUseCase(config_store),
        get_metrics=GetMetricsUseCase(uow_factory, metrics),
        patch_config=PatchConfigUseCase(config_store),
        manage_blocklist=ManageBlocklistUseCase(uow_factory),
        manage_allowlist=ManageAllowlistUseCase(uow_factory),
    )
