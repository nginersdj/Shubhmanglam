"""Health and readiness routes for media-storage (unauthenticated)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from media_storage.bootstrap import MediaStorageContainer

health_router = APIRouter(tags=["health"])


@health_router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@health_router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Readiness probe verifying PostgreSQL and StorageAdapter writability."""
    container: MediaStorageContainer = request.app.state.container
    db_ok = await container.db_health_check()
    storage_health = await container.storage.check_health()
    storage_ok = storage_health.available
    if db_ok and storage_ok:
        return JSONResponse(
            status_code=200,
            content={"status": "ready", "db": True, "storage": True},
        )
    return JSONResponse(
        status_code=503,
        content={"status": "not_ready", "db": db_ok, "storage": storage_ok},
    )
