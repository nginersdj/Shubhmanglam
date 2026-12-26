"""Composition root for astrology-kundli."""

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

from astrology_kundli.adapters.clients.media_storage_client import (
    HttpMediaStorageClient,
)
from astrology_kundli.adapters.db.uow import SqlAlchemyUnitOfWork
from astrology_kundli.adapters.providers.fake_engine import FakeAstrologyEngine
from astrology_kundli.adapters.providers.json_gazetteer import JsonGazetteer
from astrology_kundli.adapters.providers.pillow_renderer import PillowChartRenderer
from astrology_kundli.adapters.providers.prokerala_engine import ProkeralaEngine
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.application.admin_use_case import GetAdminMetricsUseCase
from astrology_kundli.application.generate_chart_image_use_case import (
    GenerateChartImageUseCase,
)
from astrology_kundli.application.get_kundli_use_case import GetKundliUseCase
from astrology_kundli.application.get_or_create_kundli_use_case import (
    GetOrCreateKundliUseCase,
)
from astrology_kundli.application.get_transits_use_case import GetTransitsUseCase
from astrology_kundli.application.refresh_daily_transits_use_case import (
    RefreshDailyTransitsUseCase,
)
from astrology_kundli.application.resolve_location_use_case import (
    ResolveLocationUseCase,
)
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.chart_renderer import ChartImageRenderer
from astrology_kundli.ports.clients import MediaStorageClient
from astrology_kundli.settings import DEFAULT_RUNTIME_CONFIG, AstrologySettings


async def seed_defaults(engine: AsyncEngine) -> None:
    """Idempotently seed all 13 documented service_config defaults."""
    repo = PostgresConfigRepository(engine)
    await repo.seed_missing(DEFAULT_RUNTIME_CONFIG, updated_by="system")


@dataclass
class AppContainer:
    """Wired dependency container for astrology-kundli."""

    settings: AstrologySettings
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    config_store: RuntimeConfigStore
    alert_sink: AlertSink
    gazetteer: JsonGazetteer
    primary_engine: AstrologyCalculationEngine
    backup_engine: AstrologyCalculationEngine
    chart_renderer: ChartImageRenderer
    media_client: MediaStorageClient
    resolve_location_use_case: ResolveLocationUseCase
    get_or_create_kundli_use_case: GetOrCreateKundliUseCase
    get_kundli_use_case: GetKundliUseCase
    refresh_daily_transits_use_case: RefreshDailyTransitsUseCase
    get_transits_use_case: GetTransitsUseCase
    generate_chart_image_use_case: GenerateChartImageUseCase
    get_admin_metrics_use_case: GetAdminMetricsUseCase

    async def aclose(self) -> None:
        if isinstance(self.primary_engine, ProkeralaEngine):
            await self.primary_engine.aclose()
        if isinstance(self.media_client, HttpMediaStorageClient):
            await self.media_client.aclose()
        await self.engine.dispose()


def build_container(
    settings: AstrologySettings,
    *,
    primary_engine_override: AstrologyCalculationEngine | None = None,
    backup_engine_override: AstrologyCalculationEngine | None = None,
    alert_sink_override: AlertSink | None = None,
    chart_renderer_override: ChartImageRenderer | None = None,
    media_storage_client_override: MediaStorageClient | None = None,
) -> AppContainer:
    """Wire database, config store, gazetteer, engines, and use cases."""
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    config_repo = PostgresConfigRepository(engine)
    config_store = RuntimeConfigStore(config_repo, DEFAULT_RUNTIME_CONFIG)
    alert_sink = (
        alert_sink_override
        if alert_sink_override is not None
        else build_alert_sink(settings.alert_webhook_url)
    )
    gazetteer = JsonGazetteer(settings.gazetteer_path)

    if primary_engine_override is not None:
        primary_engine: AstrologyCalculationEngine = primary_engine_override
    elif settings.prokerala_mode.lower() == "fake":
        primary_engine = FakeAstrologyEngine(provider_name="prokerala")
    else:
        primary_engine = ProkeralaEngine(
            client_id=settings.prokerala_client_id,
            client_secret=settings.prokerala_client_secret,
            base_url=settings.prokerala_base_url,
            timeout_seconds=float(DEFAULT_RUNTIME_CONFIG["prokerala_timeout_seconds"]),
        )

    backup_engine: AstrologyCalculationEngine = (
        backup_engine_override
        if backup_engine_override is not None
        else SwissEphEngine(settings.swisseph_ephe_path)
    )

    chart_renderer: ChartImageRenderer = (
        chart_renderer_override
        if chart_renderer_override is not None
        else PillowChartRenderer(fonts_dir=settings.fonts_dir)
    )
    media_client: MediaStorageClient = (
        media_storage_client_override
        if media_storage_client_override is not None
        else HttpMediaStorageClient(
            base_url=settings.media_storage_base_url,
            internal_api_key=settings.internal_api_key,
        )
    )

    def uow_factory() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    resolve_location_use_case = ResolveLocationUseCase(
        gazetteer=gazetteer,
        config_store=config_store,
    )
    get_or_create_kundli_use_case = GetOrCreateKundliUseCase(
        uow_factory=uow_factory,
        primary_engine=primary_engine,
        backup_engine=backup_engine,
        config_store=config_store,
        alert_sink=alert_sink,
    )
    get_kundli_use_case = GetKundliUseCase(
        uow_factory=uow_factory,
        local_engine=backup_engine,
        config_store=config_store,
    )
    refresh_daily_transits_use_case = RefreshDailyTransitsUseCase(
        uow_factory=uow_factory,
        primary_engine=primary_engine,
        backup_engine=backup_engine,
        config_store=config_store,
        alert_sink=alert_sink,
    )
    get_transits_use_case = GetTransitsUseCase(
        uow_factory=uow_factory,
        local_engine=backup_engine,
        refresh_daily_transits_use_case=refresh_daily_transits_use_case,
        config_store=config_store,
    )
    generate_chart_image_use_case = GenerateChartImageUseCase(
        uow_factory=uow_factory,
        chart_renderer=chart_renderer,
        media_client=media_client,
        config_store=config_store,
        alert_sink=alert_sink,
    )
    get_admin_metrics_use_case = GetAdminMetricsUseCase(uow_factory=uow_factory)

    return AppContainer(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        config_store=config_store,
        alert_sink=alert_sink,
        gazetteer=gazetteer,
        primary_engine=primary_engine,
        backup_engine=backup_engine,
        chart_renderer=chart_renderer,
        media_client=media_client,
        resolve_location_use_case=resolve_location_use_case,
        get_or_create_kundli_use_case=get_or_create_kundli_use_case,
        get_kundli_use_case=get_kundli_use_case,
        refresh_daily_transits_use_case=refresh_daily_transits_use_case,
        get_transits_use_case=get_transits_use_case,
        generate_chart_image_use_case=generate_chart_image_use_case,
        get_admin_metrics_use_case=get_admin_metrics_use_case,
    )
