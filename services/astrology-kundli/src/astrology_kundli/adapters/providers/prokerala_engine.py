"""Prokerala primary AstrologyCalculationEngine adapter (OAuth2 + planet-position)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from astrology_kundli.domain.entities import (
    RawPlanetarySnapshot,
    RawPlanetPosition,
    RawTransitSnapshot,
)
from astrology_kundli.domain.errors import ProviderCalculationError

NINE_GRAHAS = frozenset(
    {"Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"}
)
TRANSIT_GRAHAS = ("Jupiter", "Saturn", "Rahu", "Ketu")
DELHI_LAT = 28.6139
DELHI_LON = 77.2090
TOKEN_REFRESH_BUFFER_SECONDS = 60.0


class ProkeralaEngine:
    """Primary Vedic calculation engine backed by Prokerala API v2."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        base_url: str = "https://api.prokerala.com",
        timeout_seconds: float = 15.0,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._owns_client = client is None
        self._client = (
            client
            if client is not None
            else httpx.AsyncClient(timeout=self._timeout_seconds)
        )
        self._clock = clock
        self._token: str | None = None
        self._token_expires_at: float = 0.0
        self._token_lock = asyncio.Lock()

    @property
    def provider_name(self) -> str:
        return "prokerala"

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _get_access_token(self) -> str:
        now = self._clock()
        if self._token is not None and now < self._token_expires_at:
            return self._token

        async with self._token_lock:
            now = self._clock()
            if self._token is not None and now < self._token_expires_at:
                return self._token

            try:
                response = await self._client.post(
                    f"{self._base_url}/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                    },
                    timeout=self._timeout_seconds,
                )
            except httpx.HTTPError as exc:
                raise ProviderCalculationError(
                    f"Prokerala OAuth2 token request failed: {type(exc).__name__}"
                ) from exc

            if response.status_code != 200:
                raise ProviderCalculationError(
                    "Prokerala OAuth2 token request returned "
                    f"HTTP {response.status_code}"
                )

            try:
                payload: dict[str, Any] = response.json()
                access_token = str(payload["access_token"])
                expires_in = float(payload.get("expires_in", 3600))
            except (ValueError, KeyError, TypeError) as exc:
                raise ProviderCalculationError(
                    "Prokerala OAuth2 token response was malformed"
                ) from exc

            self._token = access_token
            self._token_expires_at = self._clock() + max(
                0.0, expires_in - TOKEN_REFRESH_BUFFER_SECONDS
            )
            return access_token

    async def _fetch_planet_positions(
        self,
        target_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str,
    ) -> list[dict[str, Any]]:
        if ayanamsa != "lahiri":
            raise ProviderCalculationError(f"Unsupported ayanamsa: {ayanamsa}")

        token = await self._get_access_token()
        dt_iso = target_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            response = await self._client.get(
                f"{self._base_url}/v2/astrology/planet-position",
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "ayanamsa": "1",
                    "coordinates": f"{latitude:.4f},{longitude:.4f}",
                    "datetime": dt_iso,
                },
                timeout=self._timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise ProviderCalculationError(
                f"Prokerala planet-position request failed: {type(exc).__name__}"
            ) from exc

        if response.status_code != 200:
            raise ProviderCalculationError(
                f"Prokerala planet-position returned HTTP {response.status_code}"
            )

        try:
            body: dict[str, Any] = response.json()
            positions = body["data"]["planet_position"]
            if not isinstance(positions, list):
                raise TypeError("planet_position is not a list")
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderCalculationError(
                "Prokerala planet-position response was malformed"
            ) from exc

        return positions

    async def calculate_planetary_positions(
        self,
        birth_utc: datetime,
        latitude: float,
        longitude: float,
        ayanamsa: str = "lahiri",
    ) -> RawPlanetarySnapshot:
        rows = await self._fetch_planet_positions(
            birth_utc, latitude, longitude, ayanamsa
        )
        lagna_lon: float | None = None
        planets: dict[str, RawPlanetPosition] = {}

        try:
            for row in rows:
                name = str(row.get("name", "")).strip()
                lon = float(row["longitude"]) % 360.0
                speed = float(row.get("speed", 0.0))
                if name in ("Ascendant", "Lagna"):
                    lagna_lon = lon
                elif name in NINE_GRAHAS:
                    planets[name] = RawPlanetPosition(
                        name=name, longitude=lon, speed=speed
                    )
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise ProviderCalculationError(
                "Prokerala planet-position item was malformed"
            ) from exc

        if lagna_lon is None or set(planets.keys()) != NINE_GRAHAS:
            raise ProviderCalculationError(
                "Prokerala response missing Ascendant or one or more Vedic grahas"
            )

        return RawPlanetarySnapshot(
            provider_name=self.provider_name,
            lagna_longitude=lagna_lon,
            planets=planets,
        )

    async def calculate_transit_positions(
        self,
        target_utc: datetime,
        ayanamsa: str = "lahiri",
    ) -> RawTransitSnapshot:
        rows = await self._fetch_planet_positions(
            target_utc, DELHI_LAT, DELHI_LON, ayanamsa
        )
        planets: dict[str, RawPlanetPosition] = {}
        try:
            for row in rows:
                name = str(row.get("name", "")).strip()
                if name in TRANSIT_GRAHAS:
                    planets[name] = RawPlanetPosition(
                        name=name,
                        longitude=float(row["longitude"]) % 360.0,
                        speed=float(row.get("speed", 0.0)),
                    )
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise ProviderCalculationError(
                "Prokerala transit planet-position item was malformed"
            ) from exc

        if set(planets.keys()) != set(TRANSIT_GRAHAS):
            raise ProviderCalculationError(
                "Prokerala transit response missing slow planets"
            )

        return RawTransitSnapshot(provider_name=self.provider_name, planets=planets)
