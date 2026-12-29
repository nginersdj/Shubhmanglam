"""Contract tests for Task 4.1a: webhooks, HMAC, admin auth/validation, health, imports.

Covers: 4.1a#09, 4.1a#10, 4.1a#11, 4.1a#12, 4.1a#13, 4.1a#18.
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from messaging_gateway.adapters.providers.registry import ChannelAdapterRegistry
from messaging_gateway.adapters.providers.whatsapp.fake import (
    FakeWhatsAppAdapter,
)
from messaging_gateway.main import create_app
from messaging_gateway.settings import GatewaySettings

SERVICE_SRC = Path(__file__).resolve().parents[2] / "src" / "messaging_gateway"


def _sign(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _build_settings() -> GatewaySettings:
    return GatewaySettings(
        database_url="postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway",
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
    )


def _assert_error_envelope(payload: dict[str, Any]) -> None:
    assert payload.get("schema_version") == "1.0"
    assert isinstance(payload.get("status"), str)
    assert isinstance(payload.get("trace_id"), str) and payload["trace_id"]
    err = payload.get("error")
    assert isinstance(err, dict)
    assert isinstance(err.get("code"), str)
    assert isinstance(err.get("message"), str)


@pytest.mark.asyncio
async def test_4_1a_09_whatsapp_webhook_get_challenge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4.1a#09: GET /v1/webhooks/whatsapp echoes challenge on match, 403 otherwise."""
    monkeypatch.setenv("GATEWAY_WHATSAPP__VERIFY_TOKEN", "verify-secret")
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(verify_token="verify-secret", app_secret="app-secret")]
        ),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ok = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-secret",
                "hub.challenge": "12345",
            },
        )
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("text/plain")
        assert ok.text == "12345"

        bad_token = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong-token",
                "hub.challenge": "12345",
            },
        )
        assert bad_token.status_code == 403

        bad_mode = await client.get(
            "/v1/webhooks/whatsapp",
            params={
                "hub.mode": "unsubscribe",
                "hub.verify_token": "verify-secret",
                "hub.challenge": "12345",
            },
        )
        assert bad_mode.status_code == 403


@pytest.mark.asyncio
async def test_4_1a_10_whatsapp_webhook_post_hmac_verification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4.1a#10: POST /v1/webhooks/whatsapp checks X-Hub-Signature-256 HMAC."""
    monkeypatch.setenv("GATEWAY_WHATSAPP__APP_SECRET", "app-secret")
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(verify_token="verify-secret", app_secret="app-secret")]
        ),
    )
    body = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        ok = await client.post(
            "/v1/webhooks/whatsapp",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(body, "app-secret"),
            },
        )
        assert ok.status_code == 200
        assert ok.json().get("status") == "Success"

        bad_sig = await client.post(
            "/v1/webhooks/whatsapp",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=deadbeef",
            },
        )
        assert bad_sig.status_code == 401
        _assert_error_envelope(bad_sig.json())

        missing_sig = await client.post(
            "/v1/webhooks/whatsapp",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        assert missing_sig.status_code == 401
        _assert_error_envelope(missing_sig.json())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("GET", "/v1/admin/config", None),
        ("PATCH", "/v1/admin/config", {"burst_enabled": False}),
        (
            "POST",
            "/v1/admin/blocklist",
            {"action": "add", "channel_user_id": "919876543210"},
        ),
        (
            "POST",
            "/v1/admin/allowlist",
            {"action": "add", "channel_user_id": "919876543210", "is_tester": True},
        ),
    ],
)
async def test_4_1a_11_admin_endpoints_enforce_api_key_and_operator_id(
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
    json_body: dict[str, Any] | None,
) -> None:
    """4.1a#11: Missing/wrong X-Admin-Api-Key -> 401; missing X-Operator-Id -> 403."""
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry([FakeWhatsAppAdapter()]),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        missing_key = await client.request(method, path, json=json_body)
        assert missing_key.status_code == 401
        _assert_error_envelope(missing_key.json())

        wrong_key = await client.request(
            method,
            path,
            json=json_body,
            headers={"X-Admin-Api-Key": "wrong", "X-Operator-Id": "ops-1"},
        )
        assert wrong_key.status_code == 401
        _assert_error_envelope(wrong_key.json())

        missing_op = await client.request(
            method,
            path,
            json=json_body,
            headers={"X-Admin-Api-Key": "admin-secret"},
        )
        assert missing_op.status_code == 403
        _assert_error_envelope(missing_op.json())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_patch",
    [
        {"access_mode": "invalid"},
        {"stuck_voice_timeout_sec": 180},
        {"stuck_voice_timeout_sec": 120},
        {"burst_max_items": -1},
        {"unknown_key": True},
    ],
)
async def test_4_1a_12_admin_config_patch_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    bad_patch: dict[str, Any],
) -> None:
    """4.1a#12: Invalid PATCH /v1/admin/config returns 400 or 422 ErrorEnvelope."""
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")
    app = create_app(
        _build_settings(),
        adapter_registry=ChannelAdapterRegistry([FakeWhatsAppAdapter()]),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.patch(
            "/v1/admin/config",
            json=bad_patch,
            headers={"X-Admin-Api-Key": "admin-secret", "X-Operator-Id": "ops-1"},
        )
        assert resp.status_code in {400, 422}
        _assert_error_envelope(resp.json())


@pytest.mark.asyncio
async def test_4_1a_13_healthz_and_readyz_contract() -> None:
    """4.1a#13: /healthz returns 200 ok; /readyz returns 503 when DB is unreachable."""
    broken_settings = GatewaySettings(
        database_url="postgresql+asyncpg://postgres:postgres@127.0.0.1:1/db_gateway",
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
    )
    app = create_app(
        broken_settings,
        adapter_registry=ChannelAdapterRegistry([FakeWhatsAppAdapter()]),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        health = await client.get("/healthz")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        ready = await client.get("/readyz")
        assert ready.status_code == 503


def _imported_roots(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
                roots.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
            roots.add(node.module)
    return roots


def test_4_1a_18_domain_purity_and_api_layer_import_boundaries() -> None:
    """4.1a#18: domain/ has zero I/O imports and api/ does not import adapters/."""
    domain_dir = SERVICE_SRC / "domain"
    forbidden_domain = {"fastapi", "httpx", "sqlalchemy", "asyncpg"}
    domain_files = list(domain_dir.glob("*.py"))
    assert domain_files, "Expected domain modules to exist"

    for py_file in domain_files:
        imports = _imported_roots(py_file)
        assert not (imports & forbidden_domain), (
            f"{py_file} imports forbidden modules: {imports & forbidden_domain}"
        )

    api_dir = SERVICE_SRC / "api"
    for py_file in api_dir.glob("*.py"):
        imports = _imported_roots(py_file)
        bad = [m for m in imports if m.startswith("messaging_gateway.adapters")]
        assert not bad, f"{py_file} must not import adapters directly: {bad}"
