"""FastAPI application factory for llm_service."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from shared.errors import make_validation_error_handler, register_exception_handlers
from shared.logging import configure_logging

from llm_service.api.admin_router import admin_router
from llm_service.api.health_router import health_router
from llm_service.api.router import router
from llm_service.bootstrap import LlmContainer, build_container, seed_defaults
from llm_service.domain.entities import LlmStatus
from llm_service.settings import LlmSettings


def create_app(
    container: LlmContainer | None = None,
    *,
    settings: LlmSettings | None = None,
) -> FastAPI:
    """Create the llm_service FastAPI application."""
    owns_container = container is None
    resolved_container = (
        container if container is not None else build_container(settings)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        configure_logging("llm")
        if owns_container:
            await seed_defaults(resolved_container)
            resolved_container.cleanup_worker.start()
        try:
            yield
        finally:
            if owns_container:
                await resolved_container.close()

    app = FastAPI(
        title="LLM Service",
        version="1.0.0",
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    app.add_exception_handler(
        RequestValidationError,
        make_validation_error_handler(LlmStatus.INVALID_INPUT),
    )

    app.state.container = resolved_container
    app.include_router(health_router)
    app.include_router(router)
    app.include_router(admin_router)
    return app


def app() -> FastAPI:
    """Zero-arg ASGI factory for uvicorn --factory llm_service.main:app."""
    return create_app()
