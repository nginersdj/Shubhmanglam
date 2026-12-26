"""ResolveLocationUseCase — bundled India gazetteer resolution."""

from __future__ import annotations

from shared.config_store import RuntimeConfigStore

from astrology_kundli.application.dto import ResolveLocationCommand
from astrology_kundli.domain.entities import LocationResolution
from astrology_kundli.domain.errors import ServiceDisabledError
from astrology_kundli.ports.gazetteer import GazetteerProvider


class ResolveLocationUseCase:
    """Resolve Indian birthplace names via the bundled local gazetteer."""

    def __init__(
        self,
        *,
        gazetteer: GazetteerProvider,
        config_store: RuntimeConfigStore,
    ) -> None:
        self._gazetteer = gazetteer
        self._config_store = config_store

    async def execute(self, cmd: ResolveLocationCommand) -> LocationResolution:
        if not bool(await self._config_store.get("service_enabled")):
            raise ServiceDisabledError()
        return self._gazetteer.resolve(cmd.query, state_hint=cmd.state_hint)
