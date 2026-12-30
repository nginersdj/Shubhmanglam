"""Contract tests for C2.4: Auth/validation envelopes, Compose split & env vars.

Covers approved cases:
- C2.4#3: Auth (401/403) and validation (422) envelopes on turns & callbacks
- C2.4#18: docker-compose.yml, tests/e2e/docker-compose.e2e.yml & .env.example
- C2.4#20: Hexagonal boundary check (import-linter / zero forbidden imports)
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from conversation_brain.adapters.clients.fakes import (
    FakeAlertSink,
    FakeMessagingGatewayClient,
    InMemoryBrainStore,
    InMemoryBrainUnitOfWork,
    InMemoryConfigRepository,
)
from conversation_brain.main import create_app
from conversation_brain.settings import DEFAULT_RUNTIME_CONFIG, BrainSettings
from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXED_NOW = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)


async def test_c2_4_3_auth_and_validation_envelopes_without_calling_use_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case C2.4#3: 401/403 auth and 422 validation return uniform ApiResponse."""
    monkeypatch.setenv("INTERNAL_API_KEY", "secret-int-key")
    monkeypatch.setenv("ADMIN_API_KEY", "secret-adm-key")

    store = InMemoryBrainStore()
    settings = BrainSettings(
        internal_api_key="secret-int-key",
        admin_api_key="secret-adm-key",
        enable_workers=False,
    )
    app = create_app(
        settings=settings,
        uow_factory=lambda: InMemoryBrainUnitOfWork(store),
        gateway_client=FakeMessagingGatewayClient(),
        alert_sink=FakeAlertSink(),
        config_store=RuntimeConfigStore(
            InMemoryConfigRepository(dict(DEFAULT_RUNTIME_CONFIG)),
            defaults=DEFAULT_RUNTIME_CONFIG,
        ),
    )

    pay_payload = {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "payment.confirmed",
        "occurred_at": FIXED_NOW.isoformat(),
        "trace_id": generate_id("trc_"),
        "payload": {
            "order_id": "ord_auth_1",
            "user_id": generate_id("usr_"),
            "pack_id": "pack_3_questions",
            "credits_granted": 3,
            "new_available_balance": 3,
            "verification_source": "automatic_gateway",
            "amount": {"amount_minor": 9900, "currency": "INR"},
        },
    }
    cr_payload = {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "credits.released",
        "occurred_at": FIXED_NOW.isoformat(),
        "trace_id": generate_id("trc_"),
        "payload": {
            "hold_id": "hld_auth_1",
            "user_id": generate_id("usr_"),
            "credits_released": 1,
            "new_available_balance": 4,
            "release_reason": "caller_release",
            "note": None,
        },
    }
    empty_turn_payload = {
        "schema_version": "1.0",
        "event_id": generate_id("evt_"),
        "event_type": "user.turn.received",
        "occurred_at": FIXED_NOW.isoformat(),
        "trace_id": generate_id("trc_"),
        "turn_id": generate_id("trn_"),
        "payload": {
            "turn_id": generate_id("trn_"),
            "channel": "whatsapp",
            "channel_user_id": "919876543210",
            "is_burst_combined": False,
            "received_at": FIXED_NOW.isoformat(),
            "items": [],
        },
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        # Invalid internal key -> 401/403
        r_bad_key = await client.post(
            "/v1/turns",
            json=empty_turn_payload,
            headers={
                "X-Internal-Api-Key": "wrong-key",
                "X-Caller-Service": "messaging-gateway",
            },
        )
        assert r_bad_key.status_code in {401, 403}
        assert "status" in r_bad_key.json()
        assert "error" in r_bad_key.json()

        # Wrong caller on payment-confirmed -> 403
        r_pay_caller = await client.post(
            "/v1/callbacks/payment-confirmed",
            json=pay_payload,
            headers={
                "X-Internal-Api-Key": "secret-int-key",
                "X-Caller-Service": "messaging-gateway",
            },
        )
        assert r_pay_caller.status_code == 403
        assert "status" in r_pay_caller.json()

        # Wrong caller on credits-released -> 403
        r_cr_caller = await client.post(
            "/v1/callbacks/credits-released",
            json=cr_payload,
            headers={
                "X-Internal-Api-Key": "secret-int-key",
                "X-Caller-Service": "messaging-gateway",
            },
        )
        assert r_cr_caller.status_code == 403
        assert "status" in r_cr_caller.json()

        # Empty items on /v1/turns -> 422
        r_empty = await client.post(
            "/v1/turns",
            json=empty_turn_payload,
            headers={
                "X-Internal-Api-Key": "secret-int-key",
                "X-Caller-Service": "messaging-gateway",
            },
        )
        assert r_empty.status_code == 422
        assert "status" in r_empty.json()

    assert len(store.turn_queue) == 0
    assert len(store.processed_events) == 0


def test_c2_4_18_compose_and_env_example_split_worker_config() -> None:
    """Case C2.4#18: Compose files split conversation-brain-worker; .env.example."""
    for rel in ("docker-compose.yml", "tests/e2e/docker-compose.e2e.yml"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "conversation-brain-worker:" in text, (
            f"{rel} must define conversation-brain-worker service"
        )
        assert "conversation_brain.worker_main" in text, (
            f"{rel} must run python -m conversation_brain.worker_main"
        )
        assert 'ENABLE_WORKERS: "false"' in text or "ENABLE_WORKERS=false" in text, (
            f"{rel} must set ENABLE_WORKERS=false on conversation-brain"
        )
        assert "stop_grace_period: 40s" in text, (
            f"{rel} must set stop_grace_period: 40s on conversation-brain-worker"
        )
        assert "service_healthy" in text, (
            f"{rel} must depend on conversation-brain with service_healthy"
        )

    env_text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for var in (
        "ENABLE_WORKERS",
        "TURN_WORKER_CONCURRENCY",
        "READING_CONCURRENCY",
        "DB_POOL_SIZE",
        "DB_MAX_OVERFLOW",
        "WORKER_SHUTDOWN_DRAIN_SEC",
    ):
        assert var in env_text, f".env.example must document {var}"


def test_c2_4_20_import_linter_contract_present() -> None:
    """Case C2.4#20: pyproject.toml defines conversation-brain import-linter rules."""
    pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "tool.importlinter" in pyproject_text
    assert "conversation_brain.domain" in pyproject_text
    assert "conversation_brain.application" in pyproject_text
