"""Liveness (/healthz) and readiness (/readyz) routes for orders-payments."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from orders_payments.bootstrap import OrdersContainer

health_router = APIRouter(tags=["health"])


@health_router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@health_router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    container: OrdersContainer = request.app.state.container
    is_ready = await container.check_db_ready()
    if not is_ready:
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})
