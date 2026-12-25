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

from media_storage.api.admin_router import admin_router
from media_storage.api.health_router import health_router
from media_storage.api.router import resolve_trace_id, router
from media_storage.bootstrap import (
    MediaStorageContainer,
    build_container,
    build_use_cases,
)
from media_storage.settings import MediaStorageSettings
from media_storage.worker.runner import CleanupWorkerRunner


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
    start_worker: bool = True,
) -> FastAPI:
    """Create the media-storage FastAPI application."""
    owns_container = container is None
    resolved_container = (
        container if container is not None else build_container(settings)
    )
    use_cases = build_use_cases(resolved_container)
    worker_runner: CleanupWorkerRunner | None = (
        CleanupWorkerRunner(use_case=use_cases.cleanup_expired)
        if start_worker
        else None
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        configure_logging("media-storage")
        await resolved_container.config_store.startup_seed()
        if worker_runner is not None:
            await worker_runner.start()
        try:
            yield
        finally:
            if worker_runner is not None:
                await worker_runner.stop()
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
    app.state.store_media_use_case = use_cases.store_media
    app.state.get_media_info_use_case = use_cases.get_media_info
    app.state.delete_media_use_case = use_cases.delete_media
    app.state.issue_temp_link_use_case = use_cases.issue_temp_link
    app.state.download_media_use_case = use_cases.download_media
    app.state.admin_use_case = use_cases.admin
    app.state.cleanup_expired_use_case = use_cases.cleanup_expired
    app.state.cleanup_worker_runner = worker_runner

    app.include_router(health_router)
    app.include_router(router)
    app.include_router(admin_router)
    return app
