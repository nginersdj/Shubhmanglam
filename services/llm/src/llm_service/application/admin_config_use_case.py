"""AdminConfigUseCase for reading and atomically updating LLM configuration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from shared.config_store import RuntimeConfigStore
from shared.ids import generate_id

from llm_service.application.dto import (
    AdminConfigPatchCommand,
    AdminConfigSnapshot,
    ProviderKeyMetadataResult,
)
from llm_service.domain.entities import (
    BudgetPeriodType,
    BudgetPolicy,
    BudgetScopeType,
    TaskProfile,
    ThinkingEffort,
)
from llm_service.domain.errors import InvalidInputError
from llm_service.domain.rules import (
    serialize_chain,
    validate_admin_config_patch_values,
    validate_chain,
)
from llm_service.ports.repositories import LlmUnitOfWork


def _profile_to_dict(profile: TaskProfile) -> dict[str, Any]:
    return {
        "task_type": profile.task_type,
        "is_enabled": profile.is_enabled,
        "live_chain": serialize_chain(profile.live_chain),
        "offline_chain": serialize_chain(profile.offline_chain),
        "default_timeout_sec": profile.default_timeout_sec,
        "max_timeout_sec": profile.max_timeout_sec,
        "request_ceiling_sec": profile.request_ceiling_sec,
        "default_max_output_tokens": profile.default_max_output_tokens,
        "max_input_chars": profile.max_input_chars,
        "default_variability": profile.default_variability,
        "thinking_effort": profile.thinking_effort.value,
        "cache_enabled": profile.cache_enabled,
        "cache_ttl_sec": profile.cache_ttl_sec,
    }


def _policy_to_dict(policy: BudgetPolicy) -> dict[str, Any]:
    return {
        "policy_id": policy.policy_id,
        "scope_type": policy.scope_type.value,
        "scope_value": policy.scope_value,
        "period_type": policy.period_type.value,
        "max_spend_usd_micros": policy.max_spend_usd_micros,
        "max_call_count": policy.max_call_count,
        "warn_threshold_1_pct": policy.warn_threshold_1_pct,
        "warn_threshold_2_pct": policy.warn_threshold_2_pct,
        "is_enabled": policy.is_enabled,
    }


def _merge_task_profile(
    existing: TaskProfile | None,
    patch: dict[str, Any],
) -> TaskProfile:
    task_type = patch.get("task_type")
    if not isinstance(task_type, str) or not task_type.strip():
        raise InvalidInputError("task_profile entry must include non-empty task_type")
    task_type = task_type.strip()

    live_chain = (
        validate_chain(patch["live_chain"], field_name="live_chain")
        if "live_chain" in patch
        else (existing.live_chain if existing is not None else None)
    )
    offline_chain = (
        validate_chain(patch["offline_chain"], field_name="offline_chain")
        if "offline_chain" in patch
        else (existing.offline_chain if existing is not None else None)
    )
    if live_chain is None or offline_chain is None:
        raise InvalidInputError(
            f"New task_type '{task_type}' must define both live_chain and offline_chain"
        )

    thinking_raw = patch.get(
        "thinking_effort",
        existing.thinking_effort.value if existing is not None else "off",
    )
    try:
        thinking = ThinkingEffort(str(thinking_raw))
    except ValueError as exc:
        raise InvalidInputError(f"Invalid thinking_effort: {thinking_raw}") from exc

    if existing is not None:
        return replace(
            existing,
            is_enabled=bool(patch.get("is_enabled", existing.is_enabled)),
            live_chain=live_chain,
            offline_chain=offline_chain,
            default_timeout_sec=int(
                patch.get("default_timeout_sec", existing.default_timeout_sec)
            ),
            max_timeout_sec=int(patch.get("max_timeout_sec", existing.max_timeout_sec)),
            request_ceiling_sec=int(
                patch.get("request_ceiling_sec", existing.request_ceiling_sec)
            ),
            default_max_output_tokens=int(
                patch.get(
                    "default_max_output_tokens", existing.default_max_output_tokens
                )
            ),
            max_input_chars=int(patch.get("max_input_chars", existing.max_input_chars)),
            default_variability=float(
                patch.get("default_variability", existing.default_variability)
            ),
            thinking_effort=thinking,
            cache_enabled=bool(patch.get("cache_enabled", existing.cache_enabled)),
            cache_ttl_sec=int(patch.get("cache_ttl_sec", existing.cache_ttl_sec)),
        )

    return TaskProfile(
        task_type=task_type,
        is_enabled=bool(patch.get("is_enabled", True)),
        live_chain=live_chain,
        offline_chain=offline_chain,
        default_timeout_sec=int(patch.get("default_timeout_sec", 20)),
        max_timeout_sec=int(patch.get("max_timeout_sec", 35)),
        request_ceiling_sec=int(patch.get("request_ceiling_sec", 45)),
        default_max_output_tokens=int(patch.get("default_max_output_tokens", 600)),
        max_input_chars=int(patch.get("max_input_chars", 40000)),
        default_variability=float(patch.get("default_variability", 0.5)),
        thinking_effort=thinking,
        cache_enabled=bool(patch.get("cache_enabled", False)),
        cache_ttl_sec=int(patch.get("cache_ttl_sec", 86400)),
    )


class AdminConfigUseCase:
    """Read and atomically patch service config, task profiles, budgets, and pricing."""

    def __init__(
        self,
        *,
        uow_factory: Callable[[], LlmUnitOfWork],
        config_store: RuntimeConfigStore,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._config_store = config_store
        self._now_fn = now_fn

    def _now(self) -> datetime:
        return self._now_fn() if self._now_fn is not None else datetime.now(UTC)

    async def get_config(self) -> AdminConfigSnapshot:
        service_config = await self._config_store.get_all()
        async with self._uow_factory() as uow:
            profiles = await uow.task_profiles.list_all()
            policies = await uow.budgets.list_policies()
            keys = await uow.provider_keys.list_all()

        return AdminConfigSnapshot(
            service_config=service_config,
            task_profiles=[_profile_to_dict(p) for p in profiles],
            budget_policies=[_policy_to_dict(p) for p in policies],
            provider_keys=[
                ProviderKeyMetadataResult(
                    provider_name=k.provider_name,
                    key_fingerprint=k.key_fingerprint,
                    status=k.status,
                    rotated_at=k.rotated_at,
                )
                for k in keys
            ],
        )

    async def patch_config(
        self, command: AdminConfigPatchCommand
    ) -> AdminConfigSnapshot:
        validate_admin_config_patch_values(
            disabled_providers=command.disabled_providers,
            circuit_breaker_failure_threshold=command.circuit_breaker_failure_threshold,
            circuit_breaker_cooldown_sec=command.circuit_breaker_cooldown_sec,
            budget_policies=command.budget_policies,
            model_pricing=command.model_pricing_usd_per_1m_tokens,
        )

        now = self._now()

        # Validate and prepare task profiles & budget policies before mutating anything
        async with self._uow_factory() as uow:
            existing_profiles = {
                p.task_type: p for p in await uow.task_profiles.list_all()
            }
            existing_policies = {
                (p.scope_type, p.scope_value, p.period_type): p
                for p in await uow.budgets.list_policies()
            }

            profiles_to_save: list[TaskProfile] = []
            if command.task_profiles is not None:
                for patch in command.task_profiles:
                    task_type_raw = patch.get("task_type")
                    existing = (
                        existing_profiles.get(task_type_raw)
                        if isinstance(task_type_raw, str)
                        else None
                    )
                    profiles_to_save.append(_merge_task_profile(existing, patch))

            policies_to_save: list[BudgetPolicy] = []
            if command.budget_policies is not None:
                for item in command.budget_policies:
                    scope_type = BudgetScopeType(str(item["scope_type"]))
                    scope_value = str(item["scope_value"]).strip()
                    period_type = BudgetPeriodType(str(item["period_type"]))
                    existing_pol = existing_policies.get(
                        (scope_type, scope_value, period_type)
                    )
                    policy_id = (
                        str(item["policy_id"])
                        if isinstance(item.get("policy_id"), str) and item["policy_id"]
                        else (
                            existing_pol.policy_id
                            if existing_pol is not None
                            else generate_id("pol_")
                        )
                    )
                    max_spend_raw = item.get(
                        "max_spend_usd_micros",
                        existing_pol.max_spend_usd_micros
                        if existing_pol is not None
                        else None,
                    )
                    max_calls_raw = item.get(
                        "max_call_count",
                        existing_pol.max_call_count
                        if existing_pol is not None
                        else None,
                    )
                    policies_to_save.append(
                        BudgetPolicy(
                            policy_id=policy_id,
                            scope_type=scope_type,
                            scope_value=scope_value,
                            period_type=period_type,
                            max_spend_usd_micros=(
                                int(max_spend_raw)
                                if max_spend_raw is not None
                                else None
                            ),
                            max_call_count=(
                                int(max_calls_raw)
                                if max_calls_raw is not None
                                else None
                            ),
                            warn_threshold_1_pct=int(
                                item.get(
                                    "warn_threshold_1_pct",
                                    existing_pol.warn_threshold_1_pct
                                    if existing_pol is not None
                                    else 75,
                                )
                            ),
                            warn_threshold_2_pct=int(
                                item.get(
                                    "warn_threshold_2_pct",
                                    existing_pol.warn_threshold_2_pct
                                    if existing_pol is not None
                                    else 90,
                                )
                            ),
                            is_enabled=bool(
                                item.get(
                                    "is_enabled",
                                    existing_pol.is_enabled
                                    if existing_pol is not None
                                    else True,
                                )
                            ),
                            updated_at=now,
                        )
                    )

            for profile in profiles_to_save:
                await uow.task_profiles.upsert(profile, updated_by=command.operator_id)
            for policy in policies_to_save:
                await uow.budgets.upsert_policy(policy)
            await uow.commit()

        config_updates: dict[str, Any] = {}
        if command.global_enabled is not None:
            config_updates["global_enabled"] = command.global_enabled
        if command.offline_mode_enabled is not None:
            config_updates["offline_mode_enabled"] = command.offline_mode_enabled
        if command.disabled_providers is not None:
            config_updates["disabled_providers"] = list(command.disabled_providers)
        if command.circuit_breaker_failure_threshold is not None:
            config_updates["circuit_breaker_failure_threshold"] = (
                command.circuit_breaker_failure_threshold
            )
        if command.circuit_breaker_cooldown_sec is not None:
            config_updates["circuit_breaker_cooldown_sec"] = (
                command.circuit_breaker_cooldown_sec
            )
        if command.model_pricing_usd_per_1m_tokens is not None:
            current_pricing = await self._config_store.get(
                "model_pricing_usd_per_1m_tokens"
            )
            merged_pricing: dict[str, Any] = (
                dict(current_pricing) if isinstance(current_pricing, dict) else {}
            )
            merged_pricing.update(command.model_pricing_usd_per_1m_tokens)
            config_updates["model_pricing_usd_per_1m_tokens"] = merged_pricing

        if config_updates:
            await self._config_store.patch(
                config_updates, updated_by=command.operator_id
            )

        return await self.get_config()
