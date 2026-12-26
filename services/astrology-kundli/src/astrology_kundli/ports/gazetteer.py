"""GazetteerProvider Protocol."""

from __future__ import annotations

from typing import Protocol

from astrology_kundli.domain.entities import LocationResolution


class GazetteerProvider(Protocol):
    def resolve(
        self,
        query: str,
        state_hint: str | None = None,
    ) -> LocationResolution: ...
