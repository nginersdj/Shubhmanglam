"""FastAPI application factory for astrology-kundli."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from shared.alerts import AlertSink
from shared.errors import register_exception_handlers
from shared.logging import configure_logging

from astrology_kundli.api.health_router import health_router
from astrology_kundli.api.router import router
from astrology_kundli.bootstrap import build_container
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.settings import AstrologySettings


def create_app(
    settings: AstrologySettings | None = None,
    *,
    primary_engine_override: AstrologyCalculationEngine | None = None,
    backup_engine_override: AstrologyCalculationEngine | None = None,
    alert_sink_override: AlertSink | None = None,
) -> FastAPI:
    """Create and configure the astrology-kundli FastAPI application."""
    if not structlog.is_configured():
        configure_logging("astrology-kundli")
    resolved_settings = settings if settings is not None else AstrologySettings()
    container = build_container(
        resolved_settings,
        primary_engine_override=primary_engine_override,
        backup_engine_override=backup_engine_override,
        alert_sink_override=alert_sink_override,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await container.config_store.startup_seed()
        try:
            yield
        finally:
            await container.aclose()

    app = FastAPI(
        title="Astrology & Kundli Service",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.container = container
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(router)
    return app
