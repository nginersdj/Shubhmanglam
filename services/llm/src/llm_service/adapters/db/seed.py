"""Idempotent startup seeder for db_llm (config, 11 profiles, 4 budgets, env keys)."""

from __future__ import annotations

from datetime import UTC, datetime

from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from llm_service.adapters.db.models import (
    BudgetPolicyModel,
    ProviderKeyModel,
    TaskProfileModel,
)
from llm_service.domain.entities import ProviderKeyStatus, ProviderName
from llm_service.domain.rules import (
    compute_key_fingerprint,
    default_budget_policy_seeds,
    default_task_profiles,
)
from llm_service.ports.crypto import SecretCipher
from llm_service.settings import LlmSettings


async def run_startup_seed(
    *,
    engine: AsyncEngine,
    config_store: RuntimeConfigStore,
    cipher: SecretCipher,
    settings: LlmSettings,
) -> None:
    """Idempotently seed service_config, 11 profiles, 4 budget policies & env keys."""
    await config_store.startup_seed()

    now = datetime.now(UTC)

    profile_rows = [
        {
            "task_type": profile.task_type,
            "is_enabled": profile.is_enabled,
            "live_chain_json": [
                {"provider": t.provider.value, "model": t.model}
                for t in profile.live_chain
            ],
            "offline_chain_json": [
                {"provider": t.provider.value, "model": t.model}
                for t in profile.offline_chain
            ],
            "default_timeout_sec": profile.default_timeout_sec,
            "max_timeout_sec": profile.max_timeout_sec,
            "request_ceiling_sec": profile.request_ceiling_sec,
            "default_max_output_tokens": profile.default_max_output_tokens,
            "max_input_chars": profile.max_input_chars,
            "default_variability": profile.default_variability,
            "thinking_effort": profile.thinking_effort.value,
            "cache_enabled": profile.cache_enabled,
            "cache_ttl_sec": profile.cache_ttl_sec,
            "updated_at": now,
            "updated_by": "system_seed",
        }
        for profile in default_task_profiles()
    ]

    budget_rows = [
        {
            "policy_id": generate_id("pol_"),
            "scope_type": seed.scope_type,
            "scope_value": seed.scope_value,
            "period_type": seed.period_type,
            "max_spend_usd_micros": seed.max_spend_usd_micros,
            "max_call_count": seed.max_call_count,
            "warn_threshold_1_pct": seed.warn_threshold_1_pct,
            "warn_threshold_2_pct": seed.warn_threshold_2_pct,
            "is_enabled": seed.is_enabled,
            "updated_at": now,
        }
        for seed in default_budget_policy_seeds()
    ]

    env_keys: list[tuple[ProviderName, str]] = [
        (ProviderName.ANTHROPIC, settings.anthropic_api_key.strip()),
        (ProviderName.OPENAI, settings.openai_api_key.strip()),
        (ProviderName.GEMINI, settings.gemini_api_key.strip()),
        (ProviderName.GROQ, settings.groq_api_key.strip()),
        (ProviderName.CEREBRAS, settings.cerebras_api_key.strip()),
    ]
    key_rows = [
        {
            "provider_name": provider.value,
            "encrypted_api_key": cipher.encrypt(raw_key),
            "key_fingerprint": compute_key_fingerprint(raw_key),
            "status": ProviderKeyStatus.ACTIVE.value,
            "rotated_at": now,
            "updated_by": "system_seed",
            "updated_at": now,
        }
        for provider, raw_key in env_keys
        if raw_key
    ]

    async with engine.begin() as conn:
        await conn.execute(
            pg_insert(TaskProfileModel)
            .values(profile_rows)
            .on_conflict_do_nothing(index_elements=["task_type"])
        )
        await conn.execute(
            pg_insert(BudgetPolicyModel)
            .values(budget_rows)
            .on_conflict_do_nothing(
                index_elements=["scope_type", "scope_value", "period_type"]
            )
        )
        if key_rows:
            await conn.execute(
                pg_insert(ProviderKeyModel)
                .values(key_rows)
                .on_conflict_do_nothing(index_elements=["provider_name"])
            )
