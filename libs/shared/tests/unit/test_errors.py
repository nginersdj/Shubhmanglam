"""Unit tests for shared.errors FastAPI exception handlers (Case shared#2b)."""

from __future__ import annotations

import httpx
from fastapi import FastAPI
from shared import DomainError
from shared.errors import register_exception_handlers


def _build_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/domain-error")
    async def domain_error_route() -> dict[str, str]:
        raise DomainError(
            http_status=409,
            domain_status="Hold Already Active",
            message="User already has an active credit hold",
            details={"hold_id": "hld_01900000-0000-7000-8000-000000000001"},
        )

    @app.get("/unhandled-error")
    async def unhandled_error_route() -> dict[str, str]:
        raise RuntimeError("secret_vendor_token_123")

    return app


async def test_shared_2b_domain_error_returns_uniform_envelope() -> None:
    """shared#2b: DomainError maps to its HTTP status and uniform ApiResponse."""
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/domain-error",
            headers={"X-Trace-Id": "trc_01900000-0000-7000-8000-000000000042"},
        )

    assert response.status_code == 409
    body = response.json()
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Hold Already Active"
    assert body["data"] is None
    assert body["trace_id"] == "trc_01900000-0000-7000-8000-000000000042"
    assert body["error"] is not None
    assert body["error"]["message"] == "User already has an active credit hold"
    assert body["error"]["details"] == {
        "hold_id": "hld_01900000-0000-7000-8000-000000000001"
    }


async def test_shared_2b_unhandled_exception_sanitized_500() -> None:
    """shared#2b: Unhandled exception returns HTTP 500 with no secret or stack trace."""
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/unhandled-error",
            headers={"X-Trace-Id": "trc_01900000-0000-7000-8000-000000000043"},
        )

    assert response.status_code == 500
    assert "secret_vendor_token_123" not in response.text
    assert "Traceback" not in response.text
    body = response.json()
    assert body["schema_version"] == "1.0"
    assert body["data"] is None
    assert body["trace_id"] == "trc_01900000-0000-7000-8000-000000000043"
    assert body["error"] is not None
    assert body["error"]["message"]
