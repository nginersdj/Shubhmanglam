"""Unauthenticated liveness (/healthz) and readiness (/readyz) routes."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from llm_service.bootstrap import LlmContainer

health_router = APIRouter()


@health_router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Process liveness check."""
    return {"status": "ok"}


@health_router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Readiness check: verifies db_llm connectivity and Fernet cipher readiness."""
    container: LlmContainer = request.app.state.container
    is_ready = await container.check_ready()
    if not is_ready:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ready"})
