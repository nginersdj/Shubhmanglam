"""Composition root for media-storage."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from shared.alerts import AlertSink, build_alert_sink
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from media_storage.adapters.db.uow import (
    SqlAlchemyMediaUnitOfWork,
    check_db_ready,
    create_media_engine,
)
from media_storage.adapters.providers.fake_storage import FakeStorageAdapter
from media_storage.adapters.providers.httpx_source_fetcher import HttpxSourceFetcher
from media_storage.adapters.providers.local_volume_storage import (
    LocalVolumeStorageAdapter,
)
from media_storage.application.admin_use_case import AdminUseCase
from media_storage.application.cleanup_expired_use_case import CleanupExpiredUseCase
from media_storage.application.delete_media_use_case import DeleteMediaUseCase
from media_storage.application.download_media_use_case import DownloadMediaUseCase
from media_storage.application.get_media_info_use_case import GetMediaInfoUseCase
from media_storage.application.issue_temp_link_use_case import IssueTempLinkUseCase
from media_storage.application.store_media_use_case import StoreMediaUseCase
from media_storage.domain.rules import RollingErrorCounter, default_runtime_config
from media_storage.ports.providers import SourceFetcher, StorageAdapter
from media_storage.ports.repositories import MediaUnitOfWork
from media_storage.settings import MediaStorageSettings


@dataclass
class MediaStorageContainer:
    """Dependency container injected into the FastAPI application."""

    settings: MediaStorageSettings
    uow_factory: Callable[[], MediaUnitOfWork]
    storage: StorageAdapter
    source_fetcher: SourceFetcher
    config_store: RuntimeConfigStore
    alert_sink: AlertSink
    db_health_check: Callable[[], Awaitable[bool]]
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    error_counter: RollingErrorCounter = field(default_factory=RollingErrorCounter)
    close_callback: Callable[[], Awaitable[None]] | None = None


def build_container(
    settings: MediaStorageSettings | None = None,
) -> MediaStorageContainer:
    """Build production MediaStorageContainer from settings."""
    resolved = settings if settings is not None else MediaStorageSettings()
    engine = create_media_engine(resolved.database_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )

    config_repo = PostgresConfigRepository(engine)
    config_store = RuntimeConfigStore(
        repo=config_repo,
        defaults=default_runtime_config(),
    )

    storage: StorageAdapter
    if resolved.media_storage_backend == "fake":
        storage = FakeStorageAdapter()
    elif resolved.media_storage_backend == "local_volume":
        storage = LocalVolumeStorageAdapter(resolved.media_storage_root)
    else:
        raise ValueError(
            f"Unsupported MEDIA_STORAGE_BACKEND: {resolved.media_storage_backend!r}"
        )

    source_fetcher: SourceFetcher = HttpxSourceFetcher(
        allow_private_urls=resolved.media_allow_private_source_urls,
    )
    alert_sink = build_alert_sink(resolved.alert_webhook_url)

    async def _db_health() -> bool:
        return await check_db_ready(engine)

    async def _close() -> None:
        await engine.dispose()

    return MediaStorageContainer(
        settings=resolved,
        uow_factory=lambda: SqlAlchemyMediaUnitOfWork(session_factory),
        storage=storage,
        source_fetcher=source_fetcher,
        config_store=config_store,
        alert_sink=alert_sink,
        db_health_check=_db_health,
        close_callback=_close,
    )


@dataclass(frozen=True)
class MediaUseCases:
    """Bundle of wired media-storage application use cases."""

    store_media: StoreMediaUseCase
    get_media_info: GetMediaInfoUseCase
    delete_media: DeleteMediaUseCase
    issue_temp_link: IssueTempLinkUseCase
    download_media: DownloadMediaUseCase
    admin: AdminUseCase
    cleanup_expired: CleanupExpiredUseCase


def build_use_cases(container: MediaStorageContainer) -> MediaUseCases:
    """Wire all application use cases from a MediaStorageContainer."""
    return MediaUseCases(
        store_media=StoreMediaUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            source_fetcher=container.source_fetcher,
            config_store=container.config_store,
            alert_sink=container.alert_sink,
            clock=container.clock,
            allow_private_source_urls=container.settings.media_allow_private_source_urls,
            error_counter=container.error_counter,
        ),
        get_media_info=GetMediaInfoUseCase(
            uow_factory=container.uow_factory,
            config_store=container.config_store,
            clock=container.clock,
        ),
        delete_media=DeleteMediaUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            config_store=container.config_store,
            alert_sink=container.alert_sink,
            clock=container.clock,
            error_counter=container.error_counter,
        ),
        issue_temp_link=IssueTempLinkUseCase(
            uow_factory=container.uow_factory,
            config_store=container.config_store,
            clock=container.clock,
            internal_base_url=container.settings.media_internal_base_url,
        ),
        download_media=DownloadMediaUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            config_store=container.config_store,
            alert_sink=container.alert_sink,
            clock=container.clock,
            error_counter=container.error_counter,
        ),
        admin=AdminUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            config_store=container.config_store,
            clock=container.clock,
            error_counter=container.error_counter,
        ),
        cleanup_expired=CleanupExpiredUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            config_store=container.config_store,
            alert_sink=container.alert_sink,
            clock=container.clock,
            error_counter=container.error_counter,
        ),
    )
