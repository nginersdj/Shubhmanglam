"""E2E contract & auth enforcement tests (e2e#5)."""

from __future__ import annotations

import httpx
import pytest

from .conftest import E2EConfig, admin_headers, unique_id

pytestmark = pytest.mark.asyncio


async def test_e2e_5_health_readyz_and_auth_enforcement(
    http_client: httpx.AsyncClient,
    e2e_config: E2EConfig,
) -> None:
    """Case e2e#5: all 7 services report /healthz + /readyz 200 and enforce auth."""
    for name, base_url in e2e_config.service_urls.items():
        health = await http_client.get(f"{base_url}/healthz")
        assert health.status_code == 200, f"{name} /healthz -> {health.status_code}"
        ready = await http_client.get(f"{base_url}/readyz")
        assert ready.status_code == 200, f"{name} /readyz -> {ready.status_code}"

    internal_probes: list[tuple[str, str, str]] = [
        (
            "messaging-gateway",
            "GET",
            f"{e2e_config.messaging_gateway_url}"
            "/v1/users/whatsapp/919800000000/reachability",
        ),
        (
            "voice-speech",
            "POST",
            f"{e2e_config.voice_speech_url}/v1/stt",
        ),
        (
            "llm",
            "POST",
            f"{e2e_config.llm_url}/v1/generate",
        ),
        (
            "conversation-brain",
            "POST",
            f"{e2e_config.conversation_brain_url}/v1/turns",
        ),
        (
            "media-storage",
            "GET",
            f"{e2e_config.media_storage_url}/v1/media/med_nonexistent",
        ),
        (
            "astrology-kundli",
            "GET",
            f"{e2e_config.astrology_kundli_url}/v1/kundlis/knd_nonexistent",
        ),
        (
            "orders-payments",
            "GET",
            f"{e2e_config.orders_payments_url}"
            "/v1/users/usr_nonexistent/balance-history",
        ),
    ]
    for name, method, url in internal_probes:
        resp = await http_client.request(method, url)
        assert resp.status_code == 401, (
            f"{name} {method} {url} without key -> {resp.status_code}, expected 401"
        )
        missing_caller = await http_client.request(
            method,
            url,
            headers={
                "X-Internal-Api-Key": e2e_config.internal_api_key,
                "X-Trace-Id": unique_id("trc"),
            },
        )
        assert missing_caller.status_code == 403, (
            f"{name} {method} {url} without X-Caller-Service "
            f"-> {missing_caller.status_code}, expected 403"
        )

    for name, base_url in e2e_config.service_urls.items():
        missing_op = await http_client.get(
            f"{base_url}/v1/admin/config",
            headers={
                "X-Admin-Api-Key": e2e_config.admin_api_key,
                "X-Trace-Id": unique_id("trc"),
            },
        )
        assert missing_op.status_code == 403, (
            f"{name} /v1/admin/config without X-Operator-Id "
            f"-> {missing_op.status_code}, expected 403"
        )

        valid_admin = await http_client.get(
            f"{base_url}/v1/admin/config",
            headers=admin_headers(e2e_config),
        )
        assert valid_admin.status_code == 200, (
            f"{name} /v1/admin/config with valid headers -> {valid_admin.status_code}"
        )
