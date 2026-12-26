"""Admin persona profile management use case for voice-speech."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from voice_speech.domain.entities import PersonaProfile
from voice_speech.ports.repositories import VoiceUnitOfWork


class ManagePersonasUseCase:
    """Lists and upserts separable TTS persona profiles."""

    def __init__(self, *, uow_factory: Callable[[], VoiceUnitOfWork]) -> None:
        self._uow_factory = uow_factory

    async def list_personas(self) -> list[PersonaProfile]:
        """Return all persisted persona profiles."""
        async with self._uow_factory() as uow:
            return await uow.personas.list_all()

    async def upsert_persona(
        self,
        profile: PersonaProfile,
        *,
        operator_id: str,
    ) -> PersonaProfile:
        """Upsert a persona profile, flipping any prior default atomically."""
        stamped = replace(profile, updated_by=operator_id)
        async with self._uow_factory() as uow:
            saved = await uow.personas.upsert(stamped)
            await uow.commit()
            return saved
