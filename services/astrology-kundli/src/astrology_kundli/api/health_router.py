"""Liveness (/healthz) and database readiness (/readyz) endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

if TYPE_CHECKING:
    from astrology_kundli.bootstrap import AppContainer

health_router = APIRouter(tags=["health"])


@health_router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness check (always 200 when process is up)."""
    return {"status": "ok"}


@health_router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Readiness check verifying connectivity to db_astrology."""
    container = cast("AppContainer", request.app.state.container)
    try:
        async with container.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})
