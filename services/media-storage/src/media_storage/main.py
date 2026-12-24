"""FastAPI application factory for media-storage."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from shared.envelope import ApiResponse, ErrorDetail
from shared.errors import register_exception_handlers
from shared.logging import configure_logging

from media_storage.api.health_router import health_router
from media_storage.api.router import resolve_trace_id, router
from media_storage.application.delete_media_use_case import DeleteMediaUseCase
from media_storage.application.get_media_info_use_case import GetMediaInfoUseCase
from media_storage.application.store_media_use_case import StoreMediaUseCase
from media_storage.bootstrap import MediaStorageContainer, build_container
from media_storage.settings import MediaStorageSettings


def _encode_bytes(value: bytes) -> str:
    return value.decode("utf-8", errors="replace")


async def _handle_media_validation_error(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Return 422 MediaEnvelope with status='Invalid File / Limit Exceeded' (D-032)."""
    assert isinstance(exc, RequestValidationError)
    trace_id = resolve_trace_id(request.headers.get("X-Trace-Id"))
    sanitized_errors = [
        {k: v for k, v in err.items() if k != "input"} if isinstance(err, dict) else err
        for err in exc.errors()
    ]
    encoded_errors = jsonable_encoder(
        sanitized_errors,
        custom_encoder={
            BaseException: str,
            bytes: _encode_bytes,
        },
    )
    envelope = ApiResponse[None](
        status="Invalid File / Limit Exceeded",
        data=None,
        error=ErrorDetail(
            code="VALIDATION_ERROR",
            message="Request validation failed",
            details={"errors": encoded_errors},
        ),
        trace_id=trace_id,
    )
    return JSONResponse(
        status_code=422,
        content=envelope.model_dump(mode="json"),
    )


def create_app(
    container: MediaStorageContainer | None = None,
    *,
    settings: MediaStorageSettings | None = None,
) -> FastAPI:
    """Create the media-storage FastAPI application."""
    owns_container = container is None
    resolved_container = (
        container if container is not None else build_container(settings)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        configure_logging("media-storage")
        await resolved_container.config_store.startup_seed()
        try:
            yield
        finally:
            if owns_container and resolved_container.close_callback is not None:
                await resolved_container.close_callback()

    app = FastAPI(
        title="Media & Storage Service",
        version="1.0.0",
        lifespan=lifespan,
    )

    register_exception_handlers(app)
    app.add_exception_handler(RequestValidationError, _handle_media_validation_error)

    app.state.container = resolved_container
    app.state.store_media_use_case = StoreMediaUseCase(
        uow_factory=resolved_container.uow_factory,
        storage=resolved_container.storage,
        source_fetcher=resolved_container.source_fetcher,
        config_store=resolved_container.config_store,
        alert_sink=resolved_container.alert_sink,
        clock=resolved_container.clock,
        allow_private_source_urls=(
            resolved_container.settings.media_allow_private_source_urls
        ),
    )
    app.state.get_media_info_use_case = GetMediaInfoUseCase(
        uow_factory=resolved_container.uow_factory,
        config_store=resolved_container.config_store,
        clock=resolved_container.clock,
    )
    app.state.delete_media_use_case = DeleteMediaUseCase(
        uow_factory=resolved_container.uow_factory,
        storage=resolved_container.storage,
        config_store=resolved_container.config_store,
        alert_sink=resolved_container.alert_sink,
        clock=resolved_container.clock,
    )

    app.include_router(health_router)
    app.include_router(router)
    return app
