"""Unit tests for AdminConfigUseCase and CacheCleanupUseCase / worker (1.3b#11-#12)."""

from __future__ import annotations

import json

import pytest
import structlog.testing
from llm_service.adapters.db.fake_uow import build_test_harness
from llm_service.application.cache_cleanup_use_case import CacheCleanupUseCase
from llm_service.application.dto import AdminConfigPatchCommand
from llm_service.domain.errors import InvalidInputError
from llm_service.worker.tasks import run_cache_cleanup_once
from shared.kv_store import InMemoryKeyValueStore


async def test_1_3b_11_admin_config_patch_validation_and_cache_invalidation() -> None:
    """1.3b#11: Invalid patches raise 422 without mutating; valid invalidates cache."""
    harness = build_test_harness()

    # Warm the 30s RuntimeConfigStore cache before patching
    assert await harness.config_store.get("offline_mode_enabled") is True

    # (a) Invalid patches raise InvalidInputError (422) without mutating state
    invalid_commands = [
        AdminConfigPatchCommand(
            operator_id="ops-1",
            task_profiles=(
                {
                    "task_type": "chat",
                    "live_chain": [{"provider": "grok", "model": "grok-2"}],
                },
            ),
        ),
        AdminConfigPatchCommand(
            operator_id="ops-1",
            task_profiles=({"task_type": "chat", "live_chain": []},),
        ),
        AdminConfigPatchCommand(
            operator_id="ops-1",
            circuit_breaker_failure_threshold=0,
        ),
        AdminConfigPatchCommand(
            operator_id="ops-1",
            circuit_breaker_cooldown_sec=4,
        ),
    ]
    for bad_cmd in invalid_commands:
        with pytest.raises(InvalidInputError) as exc_info:
            await harness.admin_config_use_case.patch_config(bad_cmd)
        assert exc_info.value.http_status == 422

    # Confirm state was not mutated by invalid patches
    assert await harness.config_store.get("offline_mode_enabled") is True
    assert harness.db.task_profiles["evaluation"].is_enabled is True

    # (b) Valid patch persists atomically and invalidates 30s config cache immediately
    snapshot = await harness.admin_config_use_case.patch_config(
        AdminConfigPatchCommand(
            operator_id="ops-1",
            offline_mode_enabled=False,
            task_profiles=({"task_type": "evaluation", "is_enabled": False},),
            budget_policies=(
                {
                    "scope_type": "source_tag",
                    "scope_value": "whatsapp",
                    "period_type": "daily",
                    "max_spend_usd_micros": 2_500_000,
                    "max_call_count": 500,
                },
            ),
            model_pricing_usd_per_1m_tokens={
                "openai/gpt-4o-mini-2026": {
                    "input_micros": 100_000,
                    "cached_input_micros": 50_000,
                    "output_micros": 400_000,
                }
            },
        )
    )
    assert snapshot.service_config["offline_mode_enabled"] is False
    # Immediate read from RuntimeConfigStore sees new value without waiting 30s
    assert await harness.config_store.get("offline_mode_enabled") is False
    assert harness.db.task_profiles["evaluation"].is_enabled is False
    assert any(
        p.scope_value == "whatsapp" and p.max_spend_usd_micros == 2_500_000
        for p in harness.db.budget_policies.values()
    )
    pricing = await harness.config_store.get("model_pricing_usd_per_1m_tokens")
    assert "openai/gpt-4o-mini-2026" in pricing


async def test_1_3b_12_cache_cleanup_use_case_and_worker_error_handling() -> None:
    """1.3b#12: Prunes expired cache only; keeps live/cb rows; logs errors safely."""
    clock = [1000.0]
    kv = InMemoryKeyValueStore(clock=lambda: clock[0])

    await kv.set("llm:cache:expired_1", '{"ok": 1}', ttl_seconds=10)
    await kv.set("llm:cache:live_1", '{"ok": 2}', ttl_seconds=3600)
    await kv.set("llm:cb:anthropic", '{"state": "OPEN"}', ttl_seconds=None)

    clock[0] = 1015.0  # expire llm:cache:expired_1 only
    use_case = CacheCleanupUseCase(kv)
    deleted = await run_cache_cleanup_once(use_case)
    assert deleted == 1
    assert await kv.get("llm:cache:expired_1") is None
    assert await kv.get("llm:cache:live_1") == '{"ok": 2}'
    assert await kv.get("llm:cb:anthropic") == '{"state": "OPEN"}'

    # Error path: transient store failure is caught & logged safely
    class _FailingKvStore:
        async def get(self, key: str) -> str | None:
            return None

        async def set(
            self, key: str, value: str, ttl_seconds: int | None = None
        ) -> None:
            return None

        async def delete(self, key: str) -> None:
            return None

        async def cleanup_expired(self) -> int:
            raise RuntimeError("secret-db-password-must-not-leak")

    failing_uc = CacheCleanupUseCase(_FailingKvStore())
    with structlog.testing.capture_logs() as captured:
        result = await run_cache_cleanup_once(failing_uc)

    assert result is None
    serialized = json.dumps(captured, default=str)
    assert "RuntimeError" in serialized
    assert "secret-db-password-must-not-leak" not in serialized
