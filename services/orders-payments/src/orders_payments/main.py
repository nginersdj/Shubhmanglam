"""FastAPI application factory for orders-payments."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from shared.errors import register_exception_handlers
from shared.logging import configure_logging

from orders_payments.adapters.db.seed import seed_defaults
from orders_payments.api.health_router import health_router
from orders_payments.api.router import router as orders_router
from orders_payments.bootstrap import OrdersContainer, build_container
from orders_payments.settings import OrdersSettings


def create_app(
    container: OrdersContainer | None = None,
    *,
    settings: OrdersSettings | None = None,
) -> FastAPI:
    configure_logging("orders-payments")
    resolved_container = container or build_container(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if resolved_container.session_factory is not None:
            async with resolved_container.session_factory() as session:
                await seed_defaults(session)
                await session.commit()
        if resolved_container.worker_runner is not None:
            resolved_container.worker_runner.start()
        try:
            yield
        finally:
            if resolved_container.worker_runner is not None:
                await resolved_container.worker_runner.stop()
            if resolved_container.callback_client is not None:
                await resolved_container.callback_client.aclose()
            if resolved_container.engine is not None:
                await resolved_container.engine.dispose()

    app = FastAPI(
        title="Orders, Payments & Credits Service",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.container = resolved_container
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(orders_router)
    return app
