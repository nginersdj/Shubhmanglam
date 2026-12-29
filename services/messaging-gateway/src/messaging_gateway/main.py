"""FastAPI app factory and lifespan for messaging-gateway."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from shared.errors import register_exception_handlers
from shared.logging import configure_logging

from messaging_gateway.api.admin_router import router as admin_router
from messaging_gateway.api.health_router import router as health_router
from messaging_gateway.api.router import router as webhook_router
from messaging_gateway.bootstrap import build_container
from messaging_gateway.ports.providers import ChannelAdapterRegistry
from messaging_gateway.settings import GatewaySettings


def create_app(
    settings: GatewaySettings | None = None,
    *,
    adapter_registry: ChannelAdapterRegistry | None = None,
) -> FastAPI:
    """Create configured messaging-gateway FastAPI application."""
    resolved_settings = settings or GatewaySettings()
    container = build_container(resolved_settings, adapter_registry=adapter_registry)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging("messaging-gateway")
        await container.config_store.startup_seed()
        await container.worker_runner.start()
        try:
            yield
        finally:
            await container.worker_runner.stop()
            await container.engine.dispose()

    app = FastAPI(title="Messaging Gateway Service", lifespan=lifespan)
    app.state.container = container
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(webhook_router)
    app.include_router(admin_router)
    return app
