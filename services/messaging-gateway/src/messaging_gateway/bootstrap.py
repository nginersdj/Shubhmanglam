"""Composition root wiring DB, config store, adapters, and use cases."""

from __future__ import annotations

from dataclasses import dataclass

from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from messaging_gateway.adapters.db.repositories import check_database_ready
from messaging_gateway.adapters.db.uow import SqlAlchemyGatewayUnitOfWork
from messaging_gateway.adapters.providers.fake_whatsapp_adapter import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.adapters.providers.whatsapp_adapter import WhatsAppAdapter
from messaging_gateway.application.admin_use_cases import (
    GetConfigUseCase,
    ManageAllowlistUseCase,
    ManageBlocklistUseCase,
    PatchConfigUseCase,
)
from messaging_gateway.application.ingest_webhook_use_case import (
    IngestWebhookUseCase,
)
from messaging_gateway.domain.rules import DEFAULT_SERVICE_CONFIG
from messaging_gateway.ports.providers import ChannelAdapter
from messaging_gateway.settings import GatewaySettings


@dataclass(slots=True)
class GatewayContainer:
    settings: GatewaySettings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    config_store: RuntimeConfigStore
    channel_adapter: ChannelAdapter
    ingest_webhook: IngestWebhookUseCase
    get_config: GetConfigUseCase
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
        return FakeWhatsAppAdapter(app_secret=settings.whatsapp_app_secret)
    raise ValueError(
        f"Invalid WHATSAPP_MODE: {settings.whatsapp_mode!r}; expected 'real' or 'fake'"
    )


def build_container(
    settings: GatewaySettings,
    *,
    channel_adapter: ChannelAdapter | None = None,
) -> GatewayContainer:
    """Wire all runtime dependencies for messaging-gateway."""
    engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 2},
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    config_repo = PostgresConfigRepository(engine, table_name="service_config")
    config_store = RuntimeConfigStore(
        config_repo,
        DEFAULT_SERVICE_CONFIG,
        ttl_seconds=30.0,
    )
    adapter = channel_adapter or build_channel_adapter(settings)

    def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
        return SqlAlchemyGatewayUnitOfWork(session_factory)

    return GatewayContainer(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        config_store=config_store,
        channel_adapter=adapter,
        ingest_webhook=IngestWebhookUseCase(
            uow_factory,
            adapter,
            config_provider=config_store.get_all,
        ),
        get_config=GetConfigUseCase(config_store),
        patch_config=PatchConfigUseCase(config_store),
        manage_blocklist=ManageBlocklistUseCase(uow_factory),
        manage_allowlist=ManageAllowlistUseCase(uow_factory),
    )
