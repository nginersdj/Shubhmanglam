"""FastAPI application factory for conversation-brain."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from shared.alerts import AlertSink
from shared.config_store import RuntimeConfigStore
from shared.errors import register_exception_handlers
from shared.logging import configure_logging

from conversation_brain.api.admin_router import admin_router
from conversation_brain.api.health_router import health_router
from conversation_brain.api.router import router as turns_router
from conversation_brain.bootstrap import build_container
from conversation_brain.ports.clients import (
    LlmClient,
    MediaClient,
    MessagingGatewayClient,
    OrdersClient,
    VoiceSpeechClient,
)
from conversation_brain.ports.repositories import BrainUnitOfWork
from conversation_brain.settings import BrainSettings


def create_app(
    *,
    settings: BrainSettings | None = None,
    uow_factory: Callable[[], BrainUnitOfWork] | None = None,
    gateway_client: MessagingGatewayClient | None = None,
    orders_client: OrdersClient | None = None,
    media_client: MediaClient | None = None,
    llm_client: LlmClient | None = None,
    voice_client: VoiceSpeechClient | None = None,
    alert_sink: AlertSink | None = None,
    config_store: RuntimeConfigStore | None = None,
    db_healthcheck: Callable[[], Awaitable[bool]] | None = None,
) -> FastAPI:
    """Create the conversation-brain FastAPI application."""
    configure_logging("conversation-brain")
    container = build_container(
        settings=settings,
        uow_factory=uow_factory,
        gateway_client=gateway_client,
        orders_client=orders_client,
        media_client=media_client,
        llm_client=llm_client,
        voice_client=voice_client,
        alert_sink=alert_sink,
        config_store=config_store,
        db_healthcheck=db_healthcheck,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await container.startup()
        try:
            yield
        finally:
            await container.shutdown()

    app = FastAPI(
        title="Conversation & Pandit Brain Service",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.container = container
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(turns_router)
    app.include_router(admin_router)
    return app
