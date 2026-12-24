"""Unit tests for D-030 FastAPI HTTP/validation handlers (Task 0.2-fix1)."""

from __future__ import annotations

import json

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, field_validator, model_validator
from shared.errors import register_exception_handlers


class _IntPayload(BaseModel):
    count: int


class _FieldValidatedPayload(BaseModel):
    amount: int

    @field_validator("amount")
    @classmethod
    def _must_be_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be positive")
        return value


class _ModelValidatedPayload(BaseModel):
    min_value: int
    max_value: int

    @model_validator(mode="after")
    def _check_positive_span(self) -> _ModelValidatedPayload:
        if self.max_value - self.min_value <= 0:
            raise ValueError("must be positive")
        return self


def _build_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    @app.post("/typed")
    async def typed_endpoint(payload: _IntPayload) -> dict[str, int]:
        return {"count": payload.count}

    @app.post("/field-validated")
    async def field_validated_endpoint(
        payload: _FieldValidatedPayload,
    ) -> dict[str, int]:
        return {"amount": payload.amount}

    @app.post("/model-validated")
    async def model_validated_endpoint(
        payload: _ModelValidatedPayload,
    ) -> dict[str, int]:
        return {"span": payload.max_value - payload.min_value}

    return app


async def test_02_fix1_1_validation_error_returns_api_response_envelope() -> None:
    """0.2-fix1#1: Bad field returns HTTP 422 ApiResponse, never bare detail."""
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/typed",
            json={"count": "not-an-int"},
            headers={"X-Trace-Id": "trc_test_422"},
        )

    assert response.status_code == 422
    body = response.json()
    assert "detail" not in body
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Invalid Input"
    assert body["data"] is None
    assert body["trace_id"] == "trc_test_422"
    assert body["error"] is not None
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(body["error"]["details"]["errors"], list)
    assert len(body["error"]["details"]["errors"]) >= 1


async def test_02_fix1_2_custom_validator_value_error_serializes_to_422() -> None:
    """0.2-fix1#2: Validator ValueError returns 422 JSON envelope, not 500."""
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        field_resp = await client.post(
            "/field-validated",
            json={"amount": -5},
            headers={"X-Trace-Id": "trc_field_val_422"},
        )
        model_resp = await client.post(
            "/model-validated",
            json={"min_value": 10, "max_value": 5},
            headers={"X-Trace-Id": "trc_model_val_422"},
        )

    for resp, expected_trace in (
        (field_resp, "trc_field_val_422"),
        (model_resp, "trc_model_val_422"),
    ):
        assert resp.status_code == 422
        body = resp.json()
        assert "detail" not in body
        assert body["status"] == "Invalid Input"
        assert body["data"] is None
        assert body["trace_id"] == expected_trace
        assert body["error"] is not None
        assert body["error"]["code"] == "VALIDATION_ERROR"
        errors = body["error"]["details"]["errors"]
        assert isinstance(errors, list)
        assert len(errors) >= 1
        assert "must be positive" in json.dumps(errors)


async def test_02_fix1_3_starlette_http_exceptions_404_and_405_return_envelope() -> (
    None
):
    """0.2-fix1#3: 404 and 405 return uniform ApiResponse envelopes."""
    app = _build_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp_404 = await client.get(
            "/does-not-exist",
            headers={"X-Trace-Id": "trc_test_404"},
        )
        resp_405 = await client.post(
            "/ping",
            headers={"X-Trace-Id": "trc_test_405"},
        )

    assert resp_404.status_code == 404
    body_404 = resp_404.json()
    assert "detail" not in body_404
    assert body_404["status"] == "Not Found"
    assert body_404["data"] is None
    assert body_404["trace_id"] == "trc_test_404"
    assert body_404["error"] is not None
    assert body_404["error"]["code"] == "HTTP_404"

    assert resp_405.status_code == 405
    body_405 = resp_405.json()
    assert "detail" not in body_405
    assert body_405["status"] == "HTTP Error"
    assert body_405["data"] is None
    assert body_405["trace_id"] == "trc_test_405"
    assert body_405["error"] is not None
    assert body_405["error"]["code"] == "HTTP_405"
