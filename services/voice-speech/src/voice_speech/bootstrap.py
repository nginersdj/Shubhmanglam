"""Composition root for voice-speech."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
from shared.alerts import AlertSink, build_alert_sink
from shared.config_store import PostgresConfigRepository, RuntimeConfigStore
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from voice_speech.adapters.clients.llm_client import HttpLlmClient
from voice_speech.adapters.clients.media_storage_client import HttpMediaStorageClient
from voice_speech.adapters.clock import SystemClock
from voice_speech.adapters.db.uow import (
    SqlAlchemyVoiceUnitOfWork,
    check_db_ready,
    create_voice_engine,
)
from voice_speech.adapters.providers.audio_processor import FfmpegAudioProcessor
from voice_speech.adapters.providers.registry import ProviderRegistry
from voice_speech.application.generate_voice_use_case import GenerateVoiceUseCase
from voice_speech.application.get_metrics_use_case import GetMetricsUseCase
from voice_speech.application.manage_config_use_case import ManageConfigUseCase
from voice_speech.application.manage_personas_use_case import ManagePersonasUseCase
from voice_speech.application.transcribe_voice_use_case import TranscribeVoiceUseCase
from voice_speech.domain.entities import DEFAULT_PANDIT_JI_PERSONA, DEFAULT_VOICE_CONFIG
from voice_speech.ports.clients import LlmClient, MediaStorageClient
from voice_speech.ports.clock import Clock
from voice_speech.ports.providers import AudioProcessor
from voice_speech.ports.repositories import VoiceUnitOfWork
from voice_speech.settings import VoiceSpeechSettings
from voice_speech.worker.runner import DailyCleanupRunner


@dataclass
class VoiceSpeechContainer:
    """Dependency container for voice-speech."""

    settings: VoiceSpeechSettings
    uow_factory: Callable[[], VoiceUnitOfWork]
    config_store: RuntimeConfigStore
    media_client: MediaStorageClient
    audio_processor: AudioProcessor
    provider_registry: ProviderRegistry
    alert_sink: AlertSink
    clock: Clock
    db_health_check: Callable[[], Awaitable[bool]]
    llm_client: LlmClient | None = None
    cleanup_runner: DailyCleanupRunner | None = None
    close_callback: Callable[[], Awaitable[None]] | None = None
    extra: dict[str, Any] | None = None


@dataclass(frozen=True)
class VoiceUseCases:
    """Bundle of wired voice-speech application use cases."""

    transcribe_voice: TranscribeVoiceUseCase
    generate_voice: GenerateVoiceUseCase
    manage_config: ManageConfigUseCase
    manage_personas: ManagePersonasUseCase
    get_metrics: GetMetricsUseCase


def build_container(
    settings: VoiceSpeechSettings | None = None,
    *,
    media_client: MediaStorageClient | None = None,
    llm_client: LlmClient | None = None,
    audio_processor: AudioProcessor | None = None,
    provider_registry: ProviderRegistry | None = None,
    alert_sink: AlertSink | None = None,
    clock: Clock | None = None,
) -> VoiceSpeechContainer:
    """Build production/integration dependency container."""
    resolved = settings if settings is not None else VoiceSpeechSettings()
    engine = create_voice_engine(resolved.database_url)
    session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )

    config_repo = PostgresConfigRepository(engine)
    config_store = RuntimeConfigStore(
        repo=config_repo,
        defaults=DEFAULT_VOICE_CONFIG,
    )

    owned_media_http_client: httpx.AsyncClient | None = None
    resolved_media_client: MediaStorageClient
    if media_client is not None:
        resolved_media_client = media_client
    else:
        owned_media_http_client = httpx.AsyncClient()
        resolved_media_client = HttpMediaStorageClient(
            base_url=resolved.media_storage_base_url,
            internal_api_key=resolved.internal_api_key,
            caller_service=resolved.service_name,
            client=owned_media_http_client,
        )

    owned_llm_http_client: httpx.AsyncClient | None = None
    resolved_llm_client: LlmClient
    if llm_client is not None:
        resolved_llm_client = llm_client
    else:
        owned_llm_http_client = httpx.AsyncClient()
        resolved_llm_client = HttpLlmClient(
            base_url=resolved.llm_base_url,
            internal_api_key=resolved.internal_api_key,
            caller_service=resolved.service_name,
            client=owned_llm_http_client,
        )

    resolved_audio_processor: AudioProcessor = (
        audio_processor if audio_processor is not None else FfmpegAudioProcessor()
    )
    owned_provider_http_client: httpx.AsyncClient | None = None
    if provider_registry is not None:
        resolved_registry = provider_registry
    else:
        owned_provider_http_client = httpx.AsyncClient()
        resolved_registry = ProviderRegistry.from_settings(
            resolved, client=owned_provider_http_client
        )
    resolved_alert_sink = (
        alert_sink
        if alert_sink is not None
        else build_alert_sink(resolved.alert_webhook_url)
    )
    resolved_clock: Clock = clock if clock is not None else SystemClock()
    cleanup_runner = DailyCleanupRunner(engine)

    async def _db_health() -> bool:
        return await check_db_ready(engine)

    async def _close() -> None:
        await cleanup_runner.stop()
        if owned_provider_http_client is not None:
            await owned_provider_http_client.aclose()
        if owned_llm_http_client is not None:
            await owned_llm_http_client.aclose()
        if owned_media_http_client is not None:
            await owned_media_http_client.aclose()
        await engine.dispose()

    return VoiceSpeechContainer(
        settings=resolved,
        uow_factory=lambda: SqlAlchemyVoiceUnitOfWork(session_factory),
        config_store=config_store,
        media_client=resolved_media_client,
        llm_client=resolved_llm_client,
        audio_processor=resolved_audio_processor,
        provider_registry=resolved_registry,
        alert_sink=resolved_alert_sink,
        clock=resolved_clock,
        db_health_check=_db_health,
        cleanup_runner=cleanup_runner,
        close_callback=_close,
    )


def build_use_cases(container: VoiceSpeechContainer) -> VoiceUseCases:
    """Wire all application use cases from a VoiceSpeechContainer."""
    return VoiceUseCases(
        transcribe_voice=TranscribeVoiceUseCase(
            uow_factory=container.uow_factory,
            config_store=container.config_store,
            media_client=container.media_client,
            audio_processor=container.audio_processor,
            provider_registry=container.provider_registry,
            alert_sink=container.alert_sink,
            clock=container.clock,
        ),
        generate_voice=GenerateVoiceUseCase(
            uow_factory=container.uow_factory,
            config_store=container.config_store,
            media_client=container.media_client,
            llm_client=container.llm_client,
            audio_processor=container.audio_processor,
            provider_registry=container.provider_registry,
            alert_sink=container.alert_sink,
            clock=container.clock,
        ),
        manage_config=ManageConfigUseCase(
            config_store=container.config_store,
            uow_factory=container.uow_factory,
        ),
        manage_personas=ManagePersonasUseCase(
            uow_factory=container.uow_factory,
        ),
        get_metrics=GetMetricsUseCase(
            uow_factory=container.uow_factory,
            config_store=container.config_store,
            clock=container.clock,
        ),
    )


async def seed_startup_defaults(container: VoiceSpeechContainer) -> None:
    """Idempotently seed runtime service_config and default pandit_ji_v1 persona."""
    await container.config_store.startup_seed()
    async with container.uow_factory() as uow:
        if await uow.personas.get_default() is None:
            await uow.personas.upsert(DEFAULT_PANDIT_JI_PERSONA)
            await uow.commit()
