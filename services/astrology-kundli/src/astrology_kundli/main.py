"""FastAPI application factory for astrology-kundli."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

import structlog
from fastapi import FastAPI
from shared.alerts import AlertSink
from shared.errors import register_exception_handlers
from shared.logging import configure_logging

from astrology_kundli.adapters.db.uow import SqlAlchemyUnitOfWork
from astrology_kundli.api.admin_router import admin_router
from astrology_kundli.api.health_router import health_router
from astrology_kundli.api.router import router
from astrology_kundli.bootstrap import build_container
from astrology_kundli.domain.validation import IST
from astrology_kundli.ports.calculation_engine import AstrologyCalculationEngine
from astrology_kundli.ports.chart_renderer import ChartImageRenderer
from astrology_kundli.ports.clients import MediaStorageClient
from astrology_kundli.settings import AstrologySettings
from astrology_kundli.worker.runner import daily_transit_worker_loop
from astrology_kundli.worker.tasks import run_daily_transit_refresh


def create_app(
    settings: AstrologySettings | None = None,
    *,
    primary_engine_override: AstrologyCalculationEngine | None = None,
    backup_engine_override: AstrologyCalculationEngine | None = None,
    alert_sink_override: AlertSink | None = None,
    chart_renderer_override: ChartImageRenderer | None = None,
    media_storage_client_override: MediaStorageClient | None = None,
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
        chart_renderer_override=chart_renderer_override,
        media_storage_client_override=media_storage_client_override,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await container.config_store.startup_seed()

        # Non-fatal startup warm if today's IST transit row is missing
        today_ist = datetime.now(IST).date()
        try:
            async with SqlAlchemyUnitOfWork(container.session_factory) as uow:
                existing = await uow.daily_transits.get_by_date(today_ist)
            if existing is None:
                await run_daily_transit_refresh(
                    container.refresh_daily_transits_use_case,
                    prune_old=True,
                )
        except Exception as exc:
            structlog.get_logger("astrology_kundli.main").warning(
                "startup_transit_warm_failed",
                error_type=type(exc).__name__,
            )

        worker_task = asyncio.create_task(
            daily_transit_worker_loop(container.refresh_daily_transits_use_case)
        )
        try:
            yield
        finally:
            worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker_task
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
    app.include_router(admin_router)
    return app
