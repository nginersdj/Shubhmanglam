"""Admin runtime config use case for voice-speech."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from shared.config_store import RuntimeConfigStore

from voice_speech.domain.entities import VoiceProviderHealth
from voice_speech.domain.state_machine import (
    ProviderHealthState,
    set_provider_manual_bypass,
)
from voice_speech.ports.repositories import VoiceUnitOfWork


class ManageConfigUseCase:
    """Reads and patches voice-speech runtime config with immediate cache refresh."""

    def __init__(
        self,
        *,
        config_store: RuntimeConfigStore,
        uow_factory: Callable[[], VoiceUnitOfWork],
    ) -> None:
        self._config_store = config_store
        self._uow_factory = uow_factory

    async def get_config(self) -> dict[str, Any]:
        """Return the current non-secret runtime configuration."""
        return dict(await self._config_store.get_all())

    async def patch_config(
        self,
        patch: dict[str, Any],
        *,
        operator_id: str,
    ) -> dict[str, Any]:
        """Persist config updates, sync provider bypass states, and refresh cache."""
        if patch:
            await self._config_store.patch(patch, updated_by=operator_id)
        if "bypassed_providers" in patch:
            bypassed_set = {str(pid) for pid in patch["bypassed_providers"]}
            async with self._uow_factory() as uow:
                existing = await uow.provider_health.get_all(None)
                seen: set[str] = set()
                for health in existing:
                    seen.add(health.provider_id)
                    should_bypass = health.provider_id in bypassed_set
                    if should_bypass:
                        set_provider_manual_bypass(health, True)
                        await uow.provider_health.upsert(health)
                    elif health.state == ProviderHealthState.MANUALLY_BYPASSED:
                        set_provider_manual_bypass(health, False)
                        await uow.provider_health.upsert(health)
                for pid in bypassed_set:
                    if pid not in seen:
                        op = "stt" if pid.endswith("_stt") else "tts"
                        await uow.provider_health.upsert(
                            VoiceProviderHealth(
                                provider_id=pid,
                                operation=op,
                                state=ProviderHealthState.MANUALLY_BYPASSED,
                                consecutive_failures=0,
                            )
                        )
                await uow.commit()
        return dict(await self._config_store.get_all())
