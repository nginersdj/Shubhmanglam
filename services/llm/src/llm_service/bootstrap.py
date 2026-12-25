"""Composition root for llm_service."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shared.alerts import AlertSink, build_alert_sink
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from shared.kv_store import KeyValueStore, PostgresKeyValueStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from llm_service.adapters.crypto.fernet_cipher import FernetCipher
from llm_service.adapters.db.circuit_breaker_store import PostgresCircuitBreakerStore
from llm_service.adapters.db.seed import run_startup_seed
from llm_service.adapters.db.uow import SqlAlchemyLlmUnitOfWork
from llm_service.application.admin_config_use_case import AdminConfigUseCase
from llm_service.application.cache_cleanup_use_case import CacheCleanupUseCase
from llm_service.application.generate_use_case import GenerateUseCase
from llm_service.application.manage_keys_use_case import ManageKeysUseCase
from llm_service.application.metrics_use_case import MetricsUseCase
from llm_service.domain.rules import default_service_config
from llm_service.ports.crypto import SecretCipher
from llm_service.ports.providers import (
    ProviderRegistry,
    build_default_provider_registry,
)
from llm_service.ports.repositories import CircuitBreakerStore
from llm_service.settings import LlmSettings
from llm_service.worker.runner import CacheCleanupWorker


@dataclass
class LlmContainer:
    """Wired service dependencies."""

    settings: LlmSettings
    generate_use_case: GenerateUseCase
    manage_keys_use_case: ManageKeysUseCase
    admin_config_use_case: AdminConfigUseCase
    metrics_use_case: MetricsUseCase
    cache_cleanup_use_case: CacheCleanupUseCase
    cleanup_worker: CacheCleanupWorker
    provider_registry: ProviderRegistry
    cipher: SecretCipher
    config_store: RuntimeConfigStore
    kv_store: KeyValueStore
    circuit_store: CircuitBreakerStore
    alert_sink: AlertSink
    check_ready: Callable[[], Awaitable[bool]]
    close: Callable[[], Awaitable[None]]
    engine: AsyncEngine | None = None


def build_container(
    settings: LlmSettings | None = None,
    *,
    provider_registry: ProviderRegistry | None = None,
) -> LlmContainer:
    """Build wired container for llm_service."""
    resolved_settings = settings or LlmSettings()
    engine = create_async_engine(
        resolved_settings.database_url,
        pool_pre_ping=True,
        connect_args={"timeout": 5},
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    cipher = FernetCipher(resolved_settings.llm_key_encryption_key)
    config_repo = PostgresConfigRepository(engine)
    config_store = RuntimeConfigStore(
        config_repo,
        defaults=default_service_config(),
    )
    kv_store: KeyValueStore = PostgresKeyValueStore(engine)
    circuit_store: CircuitBreakerStore = PostgresCircuitBreakerStore(engine)
    alert_sink: AlertSink = build_alert_sink(resolved_settings.alert_webhook_url)
    registry = provider_registry or build_default_provider_registry(
        mode=resolved_settings.llm_provider_mode
    )

    def uow_factory() -> SqlAlchemyLlmUnitOfWork:
        return SqlAlchemyLlmUnitOfWork(session_factory)

    generate_use_case = GenerateUseCase(
        uow_factory=uow_factory,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
        alert_sink=alert_sink,
        kv_store=kv_store,
        circuit_store=circuit_store,
    )
    manage_keys_use_case = ManageKeysUseCase(
        uow_factory=uow_factory,
        cipher=cipher,
    )
    admin_config_use_case = AdminConfigUseCase(
        uow_factory=uow_factory,
        config_store=config_store,
    )
    metrics_use_case = MetricsUseCase(
        uow_factory=uow_factory,
        circuit_store=circuit_store,
    )
    cache_cleanup_use_case = CacheCleanupUseCase(kv_store)
    cleanup_worker = CacheCleanupWorker(cache_cleanup_use_case)

    async def check_ready() -> bool:
        try:
            probe = cipher.encrypt("ready")
            if cipher.decrypt(probe) != "ready":
                return False
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    async def close() -> None:
        await cleanup_worker.stop()
        await engine.dispose()

    return LlmContainer(
        settings=resolved_settings,
        generate_use_case=generate_use_case,
        manage_keys_use_case=manage_keys_use_case,
        admin_config_use_case=admin_config_use_case,
        metrics_use_case=metrics_use_case,
        cache_cleanup_use_case=cache_cleanup_use_case,
        cleanup_worker=cleanup_worker,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
        kv_store=kv_store,
        circuit_store=circuit_store,
        alert_sink=alert_sink,
        check_ready=check_ready,
        close=close,
        engine=engine,
    )


async def seed_defaults(container: LlmContainer) -> None:
    """Idempotently seed config, 11 task profiles, 4 budget policies & env keys."""
    if container.engine is None:
        await container.config_store.startup_seed()
        return
    await run_startup_seed(
        engine=container.engine,
        config_store=container.config_store,
        cipher=container.cipher,
        settings=container.settings,
    )
