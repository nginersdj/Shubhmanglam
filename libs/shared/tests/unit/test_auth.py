"""Unit tests for shared.auth HMAC and FastAPI dependencies (Cases shared#3, #3b)."""

from __future__ import annotations

import hashlib
import hmac

import httpx
import pytest
from fastapi import Depends, FastAPI
from shared.auth import (
    verify_admin_api_key,
    verify_internal_api_key,
    verify_razorpay_signature,
    verify_whatsapp_signature,
)
from shared.errors import register_exception_handlers


def _hmac_hex(payload: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def test_shared_3_whatsapp_and_razorpay_hmac_verification() -> None:
    """shared#3: Valid HMAC signatures pass; tampered, wrong secret, malformed fail."""
    payload = b'{"event":"payment.captured","amount":9900}'
    secret = "whsec_test_secret_key"
    digest = _hmac_hex(payload, secret)

    assert verify_whatsapp_signature(payload, f"sha256={digest}", secret) is True
    assert verify_razorpay_signature(payload, digest, secret) is True

    # Tampered payload
    tampered = b'{"event":"payment.captured","amount":9901}'
    assert verify_whatsapp_signature(tampered, f"sha256={digest}", secret) is False
    assert verify_razorpay_signature(tampered, digest, secret) is False

    # Wrong secret
    assert verify_whatsapp_signature(payload, f"sha256={digest}", "wrong") is False
    assert verify_razorpay_signature(payload, digest, "wrong") is False

    # Missing / wrong prefix
    assert verify_whatsapp_signature(payload, digest, secret) is False
    assert verify_whatsapp_signature(payload, f"sha1={digest}", secret) is False
    assert verify_razorpay_signature(payload, f"sha256={digest}", secret) is False

    # Empty signature
    assert verify_whatsapp_signature(payload, "", secret) is False
    assert verify_razorpay_signature(payload, "", secret) is False


def _build_auth_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/internal")
    async def internal_route(
        caller: str = Depends(verify_internal_api_key),
    ) -> dict[str, str]:
        return {"caller": caller}

    @app.get("/admin")
    async def admin_route(
        operator_id: str = Depends(verify_admin_api_key),
    ) -> dict[str, str]:
        return {"operator_id": operator_id}

    return app


async def test_shared_3b_internal_and_admin_auth_dependencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """shared#3b: Internal and admin dependencies enforce keys and audit headers."""
    monkeypatch.setenv("INTERNAL_API_KEY", "internal-secret-xyz")
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret-abc")

    app = _build_auth_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # (a) Valid internal request
        ok_internal = await client.get(
            "/internal",
            headers={
                "X-Internal-Api-Key": "internal-secret-xyz",
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_auth_1",
            },
        )
        assert ok_internal.status_code == 200
        assert ok_internal.json() == {"caller": "conversation-brain"}

        # (b) Invalid/missing internal key or missing caller service
        for bad_headers in [
            {"X-Internal-Api-Key": "wrong-key", "X-Caller-Service": "brain"},
            {"X-Caller-Service": "conversation-brain"},
            {"X-Internal-Api-Key": "internal-secret-xyz"},
        ]:
            resp = await client.get("/internal", headers=bad_headers)
            assert resp.status_code in {401, 403}
            body = resp.json()
            assert body["schema_version"] == "1.0"
            assert body["data"] is None
            assert body["error"] is not None

        # (c) Valid admin request
        ok_admin = await client.get(
            "/admin",
            headers={
                "X-Admin-Api-Key": "admin-secret-abc",
                "X-Operator-Id": "op_42",
                "X-Trace-Id": "trc_auth_2",
            },
        )
        assert ok_admin.status_code == 200
        assert ok_admin.json() == {"operator_id": "op_42"}

        # (d) Cross-key usage or missing X-Operator-Id
        for bad_admin_headers in [
            {"X-Admin-Api-Key": "internal-secret-xyz", "X-Operator-Id": "op_42"},
            {"X-Internal-Api-Key": "internal-secret-xyz", "X-Operator-Id": "op_42"},
            {"X-Admin-Api-Key": "admin-secret-abc"},
        ]:
            resp = await client.get("/admin", headers=bad_admin_headers)
            assert resp.status_code in {401, 403}
            body = resp.json()
            assert body["schema_version"] == "1.0"
            assert body["data"] is None
            assert body["error"] is not None
