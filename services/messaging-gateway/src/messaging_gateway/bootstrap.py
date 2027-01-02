"""Composition root wiring DB, config store, adapters, and use cases."""

from __future__ import annotations

from collections.abc import Callable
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
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp import build_whatsapp_adapter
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
from messaging_gateway.ports.providers import (
    ChannelAdapterRegistry as ChannelAdapterRegistryPort,
)
from messaging_gateway.settings import GatewaySettings
from messaging_gateway.worker.runner import GatewayWorkerRunner


@dataclass(slots=True)
class GatewayContainer:
    settings: GatewaySettings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    config_store: RuntimeConfigStore
    adapter_registry: ChannelAdapterRegistryPort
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


def build_default_adapter_registry() -> ChannelAdapterRegistry:
    """Build the default ChannelAdapterRegistry with configured providers."""
    return ChannelAdapterRegistry([build_whatsapp_adapter()])


@dataclass(slots=True)
class _ResolvedClients:
    alert_sink: AlertSink
    media_storage_client: MediaStorageClient
    voice_speech_client: VoiceSpeechClient
    brain_client: ConversationBrainClient


@dataclass(slots=True)
class _WorkerStack:
    prune_old_records: PruneRecordsUseCase
    fetch_voice_media: FetchVoiceMediaUseCase
    flush_burst: FlushBurstUseCase
    dispatch_outbox: DispatchOutboxUseCase
    worker_runner: GatewayWorkerRunner


@dataclass(slots=True)
class _RequestUseCases:
    ingest_webhook: IngestWebhookUseCase
    send_message: SendMessageUseCase
    show_activity: ShowActivityUseCase
    check_reachability: CheckReachabilityUseCase
    get_config: GetConfigUseCase
    get_metrics: GetMetricsUseCase
    patch_config: PatchConfigUseCase
    manage_blocklist: ManageBlocklistUseCase
    manage_allowlist: ManageAllowlistUseCase


def _resolve_registry_and_default_channel(
    settings: GatewaySettings,
    adapter_registry: ChannelAdapterRegistryPort | None,
) -> tuple[ChannelAdapterRegistryPort, str]:
    registry = adapter_registry or build_default_adapter_registry()
    default_channel = settings.default_channel.strip() or "whatsapp"
    if not registry.contains(default_channel):
        raise ValueError(
            f"DEFAULT_CHANNEL {default_channel!r} is not registered; "
            f"registered channels: {registry.list_channels()}"
        )
    return registry, default_channel


def _build_clients(
    settings: GatewaySettings,
    media_storage_client: MediaStorageClient | None,
    voice_speech_client: VoiceSpeechClient | None,
    brain_client: ConversationBrainClient | None,
    alert_sink: AlertSink | None,
) -> _ResolvedClients:
    return _ResolvedClients(
        alert_sink=alert_sink or build_alert_sink(settings.alert_webhook_url),
        media_storage_client=media_storage_client
        or HttpMediaStorageClient(
            base_url=settings.media_storage_url,
            internal_api_key=settings.internal_api_key,
        ),
        voice_speech_client=voice_speech_client
        or HttpVoiceSpeechClient(
            base_url=settings.voice_speech_url,
            internal_api_key=settings.internal_api_key,
        ),
        brain_client=brain_client
        or HttpConversationBrainClient(
            base_url=settings.conversation_brain_url,
            internal_api_key=settings.internal_api_key,
        ),
    )


def _make_uow_factory(
    session_factory: async_sessionmaker[AsyncSession],
) -> Callable[[], SqlAlchemyGatewayUnitOfWork]:
    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    return uow_factory


def _build_worker_stack(
    uow_factory: Callable[[], SqlAlchemyGatewayUnitOfWork],
    registry: ChannelAdapterRegistryPort,
    clients: _ResolvedClients,
    config_store: RuntimeConfigStore,
    metrics: GatewayMetrics,
) -> _WorkerStack:
    prune_old_records = PruneRecordsUseCase(uow_factory)
    fetch_voice_media = FetchVoiceMediaUseCase(
        uow_factory,
        registry,
        clients.media_storage_client,
        clients.alert_sink,
        config_provider=config_store.get_all,
    )
    flush_burst = FlushBurstUseCase(
        uow_factory,
        registry,
        clients.voice_speech_client,
        clients.alert_sink,
        config_provider=config_store.get_all,
        metrics=metrics,
    )
    dispatch_outbox = DispatchOutboxUseCase(
        uow_factory,
        clients.brain_client,
        clients.alert_sink,
    )
    worker_runner = GatewayWorkerRunner(
        fetch_voice_media=fetch_voice_media,
        flush_burst=flush_burst,
        dispatch_outbox=dispatch_outbox,
        prune_old_records=prune_old_records,
    )
    return _WorkerStack(
        prune_old_records=prune_old_records,
        fetch_voice_media=fetch_voice_media,
        flush_burst=flush_burst,
        dispatch_outbox=dispatch_outbox,
        worker_runner=worker_runner,
    )


def _build_request_use_cases(
    uow_factory: Callable[[], SqlAlchemyGatewayUnitOfWork],
    registry: ChannelAdapterRegistryPort,
    clients: _ResolvedClients,
    config_store: RuntimeConfigStore,
    default_channel: str,
    metrics: GatewayMetrics,
) -> _RequestUseCases:
    return _RequestUseCases(
        ingest_webhook=IngestWebhookUseCase(
            uow_factory,
            registry,
            config_provider=config_store.get_all,
            metrics=metrics,
        ),
        send_message=SendMessageUseCase(
            uow_factory,
            registry,
            clients.media_storage_client,
            clients.alert_sink,
            metrics,
        ),
        show_activity=ShowActivityUseCase(uow_factory, registry),
        check_reachability=CheckReachabilityUseCase(
            uow_factory,
            registry,
            config_provider=config_store.get_all,
        ),
        get_config=GetConfigUseCase(config_store),
        get_metrics=GetMetricsUseCase(uow_factory, metrics),
        patch_config=PatchConfigUseCase(config_store),
        manage_blocklist=ManageBlocklistUseCase(
            uow_factory, registry, default_channel=default_channel
        ),
        manage_allowlist=ManageAllowlistUseCase(
            uow_factory, registry, default_channel=default_channel
        ),
    )


def _assemble_container(
    settings: GatewaySettings,
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    config_store: RuntimeConfigStore,
    registry: ChannelAdapterRegistryPort,
    clients: _ResolvedClients,
    metrics: GatewayMetrics,
    worker_stack: _WorkerStack,
    request_use_cases: _RequestUseCases,
) -> GatewayContainer:
    return GatewayContainer(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        config_store=config_store,
        adapter_registry=registry,
        alert_sink=clients.alert_sink,
        metrics=metrics,
        media_storage_client=clients.media_storage_client,
        voice_speech_client=clients.voice_speech_client,
        brain_client=clients.brain_client,
        ingest_webhook=request_use_cases.ingest_webhook,
        send_message=request_use_cases.send_message,
        show_activity=request_use_cases.show_activity,
        check_reachability=request_use_cases.check_reachability,
        prune_old_records=worker_stack.prune_old_records,
        fetch_voice_media=worker_stack.fetch_voice_media,
        flush_burst=worker_stack.flush_burst,
        dispatch_outbox=worker_stack.dispatch_outbox,
        worker_runner=worker_stack.worker_runner,
        get_config=request_use_cases.get_config,
        get_metrics=request_use_cases.get_metrics,
        patch_config=request_use_cases.patch_config,
        manage_blocklist=request_use_cases.manage_blocklist,
        manage_allowlist=request_use_cases.manage_allowlist,
    )


def build_container(
    settings: GatewaySettings,
    *,
    adapter_registry: ChannelAdapterRegistryPort | None = None,
    media_storage_client: MediaStorageClient | None = None,
    voice_speech_client: VoiceSpeechClient | None = None,
    brain_client: ConversationBrainClient | None = None,
    alert_sink: AlertSink | None = None,
) -> GatewayContainer:
    """Wire all runtime dependencies for messaging-gateway."""
    registry, default_channel = _resolve_registry_and_default_channel(
        settings, adapter_registry
    )
    engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 5},
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    config_store = RuntimeConfigStore(
        PostgresConfigRepository(engine, table_name="service_config"),
        DEFAULT_SERVICE_CONFIG,
        ttl_seconds=30.0,
    )
    clients = _build_clients(
        settings, media_storage_client, voice_speech_client, brain_client, alert_sink
    )
    uow_factory = _make_uow_factory(session_factory)
    metrics = GatewayMetrics()
    worker_stack = _build_worker_stack(
        uow_factory, registry, clients, config_store, metrics
    )
    request_use_cases = _build_request_use_cases(
        uow_factory, registry, clients, config_store, default_channel, metrics
    )
    return _assemble_container(
        settings,
        engine,
        session_factory,
        config_store,
        registry,
        clients,
        metrics,
        worker_stack,
        request_use_cases,
    )
