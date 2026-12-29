"""Integration tests for Task 4.1a: schema, seeding, admin -> DB -> webhook gating.

Covers: 4.1a#03, 4.1a#15, 4.1a#16, 4.1a#17.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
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
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

SERVICE_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_TABLES = {
    "service_config",
    "blocklist_entries",
    "allowlist_entries",
    "channel_session_states",
    "inbound_dedup_records",
    "burst_buffers",
    "burst_items",
    "outbound_messages",
    "notice_cooldowns",
    "callback_outbox",
}

EXPECTED_CONFIG_KEYS = {
    "access_mode",
    "global_pause_enabled",
    "active_session_window_minutes",
    "burst_enabled",
    "burst_wait_normal_text_sec",
    "burst_wait_short_text_sec",
    "burst_wait_single_voice_sec",
    "burst_wait_multi_voice_sec",
    "burst_max_wait_sec",
    "burst_max_items",
    "max_inbound_text_chars",
    "stuck_voice_timeout_sec",
    "notice_cooldown_sec",
    "notice_global_pause",
    "notice_unsupported_media",
    "notice_text_too_long",
    "notice_voice_store_error",
    "notice_voice_stt_error",
}


def _sign(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _run_alembic_upgrade(database_url: str) -> None:
    env = dict(os.environ)
    env["DATABASE_URL"] = database_url
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(SERVICE_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"alembic upgrade head failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )


def _settings(db_url: str) -> GatewaySettings:
    return GatewaySettings(
        database_url=db_url,
        internal_api_key="internal-secret",
        admin_api_key="admin-secret",
    )


def _wa_text_bytes(sender: str, msg_id: str, body: str) -> bytes:
    payload: dict[str, Any] = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba_1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "messages": [
                                {
                                    "from": sender,
                                    "id": msg_id,
                                    "timestamp": str(
                                        int(datetime.now(UTC).timestamp())
                                    ),
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    return json.dumps(payload).encode("utf-8")


@pytest.mark.asyncio
async def test_4_1a_15_alembic_creates_all_10_tables_and_required_indexes(
    isolated_gateway_test_database: str,
) -> None:
    """4.1a#15: Alembic upgrade head creates all 10 tables and required indexes."""
    _run_alembic_upgrade(isolated_gateway_test_database)

    engine = create_async_engine(isolated_gateway_test_database)
    try:
        async with engine.connect() as conn:
            tables_res = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            tables = {row[0] for row in tables_res}
            assert EXPECTED_TABLES.issubset(tables), (
                f"Missing tables: {EXPECTED_TABLES - tables}"
            )

            idx_res = await conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            )
            indexes = {row[0] for row in idx_res}
            for required_idx in (
                "uq_burst_collecting_user",
                "idx_burst_items_pending_fetch",
                "idx_outbound_provider_msg_id",
                "idx_outbox_due",
            ):
                assert required_idx in indexes, f"Missing index {required_idx}"

            uniq_res = await conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid = 'burst_items'::regclass AND contype = 'u'"
                )
            )
            uniq_defs = [row[0] for row in uniq_res]
            assert any("burst_id" in d and "item_index" in d for d in uniq_defs), (
                f"Missing UNIQUE (burst_id, item_index) constraint; got {uniq_defs}"
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_4_1a_03_lifespan_seeds_18_defaults_and_patch_invalidates_cache(
    isolated_gateway_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4.1a#03: Boot seeds 18 defaults; PATCH persists and invalidates 30s cache."""
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")
    _run_alembic_upgrade(isolated_gateway_test_database)

    app = create_app(
        _settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(app_secret="app-secret")]
        ),
    )
    headers = {"X-Admin-Api-Key": "admin-secret", "X-Operator-Id": "ops-seed"}

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        initial = await client.get("/v1/admin/config", headers=headers)
        assert initial.status_code == 200
        data = initial.json()["data"]
        assert EXPECTED_CONFIG_KEYS.issubset(data.keys()), (
            f"Missing config keys: {EXPECTED_CONFIG_KEYS - set(data.keys())}"
        )
        assert data["access_mode"] == "everyone"
        assert data["global_pause_enabled"] is False
        assert data["active_session_window_minutes"] == 15
        assert data["burst_enabled"] is True
        assert data["stuck_voice_timeout_sec"] == 360
        assert data["notice_cooldown_sec"] == 300

        patch = await client.patch(
            "/v1/admin/config",
            headers=headers,
            json={"burst_enabled": False},
        )
        assert patch.status_code == 200
        assert patch.json()["data"]["burst_enabled"] is False

        after = await client.get("/v1/admin/config", headers=headers)
        assert after.status_code == 200
        assert after.json()["data"]["burst_enabled"] is False


@pytest.mark.asyncio
async def test_4_1a_16_admin_to_db_to_webhook_gating_end_to_end(
    isolated_gateway_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4.1a#16: Allowlist tester -> approved_only+pause passes; blocklist drops."""
    monkeypatch.setenv("ADMIN_API_KEY", "admin-secret")
    monkeypatch.setenv("GATEWAY_WHATSAPP__APP_SECRET", "app-secret")
    _run_alembic_upgrade(isolated_gateway_test_database)

    app = create_app(
        _settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(app_secret="app-secret")]
        ),
    )
    headers = {"X-Admin-Api-Key": "admin-secret", "X-Operator-Id": "ops-e2e"}
    phone_raw = "+91 98765-43210"
    phone_norm = "919876543210"

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r1 = await client.post(
            "/v1/admin/allowlist",
            headers=headers,
            json={
                "action": "add",
                "channel_user_id": phone_raw,
                "is_tester": True,
                "note": "QA tester",
            },
        )
        assert r1.status_code == 200

        r2 = await client.patch(
            "/v1/admin/config",
            headers=headers,
            json={"access_mode": "approved_only", "global_pause_enabled": True},
        )
        assert r2.status_code == 200

        body1 = _wa_text_bytes(phone_raw, "wamid.e2e.1", "Tester hello")
        w1 = await client.post(
            "/v1/webhooks/whatsapp",
            content=body1,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(body1, "app-secret"),
            },
        )
        assert w1.status_code == 200

        r3 = await client.post(
            "/v1/admin/blocklist",
            headers=headers,
            json={
                "action": "add",
                "channel_user_id": phone_raw,
                "reason": "abuse",
            },
        )
        assert r3.status_code == 200

        body2 = _wa_text_bytes(phone_raw, "wamid.e2e.2", "Blocked hello")
        w2 = await client.post(
            "/v1/webhooks/whatsapp",
            content=body2,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(body2, "app-secret"),
            },
        )
        assert w2.status_code == 200

        r4 = await client.post(
            "/v1/admin/blocklist",
            headers=headers,
            json={"action": "remove", "channel_user_id": phone_raw},
        )
        assert r4.status_code == 200

    engine = create_async_engine(isolated_gateway_test_database)
    try:
        async with engine.connect() as conn:
            alw = await conn.execute(
                text(
                    "SELECT channel_user_id, is_tester, updated_by "
                    "FROM allowlist_entries WHERE channel_user_id = :u"
                ),
                {"u": phone_norm},
            )
            alw_row = alw.fetchone()
            assert alw_row is not None
            assert alw_row[1] is True
            assert alw_row[2] == "ops-e2e"

            items = await conn.execute(
                text("SELECT text FROM burst_items ORDER BY item_index ASC")
            )
            texts = [row[0] for row in items]
            assert texts == ["Tester hello"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_4_1a_17_empty_status_payload_and_malformed_json_with_valid_hmac(
    isolated_gateway_test_database: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4.1a#17: Status-only payload -> 200; malformed JSON w/ valid HMAC -> 400/422."""
    monkeypatch.setenv("GATEWAY_WHATSAPP__APP_SECRET", "app-secret")
    _run_alembic_upgrade(isolated_gateway_test_database)

    app = create_app(
        _settings(isolated_gateway_test_database),
        adapter_registry=ChannelAdapterRegistry(
            [FakeWhatsAppAdapter(app_secret="app-secret")]
        ),
    )
    empty_status_body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "waba_1",
                    "changes": [{"field": "messages", "value": {"statuses": []}}],
                }
            ],
        }
    ).encode("utf-8")
    malformed_body = b"{not valid json"

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        ok = await client.post(
            "/v1/webhooks/whatsapp",
            content=empty_status_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(empty_status_body, "app-secret"),
            },
        )
        assert ok.status_code == 200
        assert ok.json().get("status") == "Success"

        bad = await client.post(
            "/v1/webhooks/whatsapp",
            content=malformed_body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign(malformed_body, "app-secret"),
            },
        )
        assert bad.status_code in {400, 422}
        bad_json = bad.json()
        assert bad_json.get("error") is not None
        assert bad_json.get("trace_id")
