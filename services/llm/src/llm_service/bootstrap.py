"""Composition root for llm_service."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from shared.alerts import AlertSink, build_alert_sink
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from llm_service.adapters.crypto.fernet_cipher import FernetCipher
from llm_service.adapters.db.seed import run_startup_seed
from llm_service.adapters.db.uow import SqlAlchemyLlmUnitOfWork
from llm_service.application.generate_use_case import GenerateUseCase
from llm_service.application.manage_keys_use_case import ManageKeysUseCase
from llm_service.domain.rules import default_service_config
from llm_service.ports.crypto import SecretCipher
from llm_service.ports.providers import (
    ProviderRegistry,
    build_default_provider_registry,
)
from llm_service.settings import LlmSettings


@dataclass
class LlmContainer:
    """Wired service dependencies."""

    settings: LlmSettings
    generate_use_case: GenerateUseCase
    manage_keys_use_case: ManageKeysUseCase
    provider_registry: ProviderRegistry
    cipher: SecretCipher
    config_store: RuntimeConfigStore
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
    )
    manage_keys_use_case = ManageKeysUseCase(
        uow_factory=uow_factory,
        cipher=cipher,
    )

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
        await engine.dispose()

    return LlmContainer(
        settings=resolved_settings,
        generate_use_case=generate_use_case,
        manage_keys_use_case=manage_keys_use_case,
        provider_registry=registry,
        cipher=cipher,
        config_store=config_store,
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
