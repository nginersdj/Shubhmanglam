"""AstrologyCalculationEngine Protocol (D-005)."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from astrology_kundli.domain.entities import RawPlanetarySnapshot, RawTransitSnapshot


class AstrologyCalculationEngine(Protocol):
    @property
    def provider_name(self) -> str: ...

    async def calculate_planetary_positions(
        self,
        birth_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str = "lahiri",
    ) -> RawPlanetarySnapshot: ...

    async def calculate_transit_positions(
        self,
        target_utc: datetime,
        ayanamsa: str = "lahiri",
    ) -> RawTransitSnapshot: ...
