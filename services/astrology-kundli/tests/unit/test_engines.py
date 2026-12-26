"""Unit tests for ProkeralaEngine and SwissEphEngine.

Covers approved cases: 2.1a#08, 2.1a#09.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from astrology_kundli.adapters.providers.prokerala_engine import ProkeralaEngine
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.domain.errors import ProviderCalculationError

SERVICE_ROOT = Path(__file__).resolve().parents[2]
EPHE_DIR = SERVICE_ROOT / "data" / "ephe"

NINE_GRAHAS = {
    "Sun",
    "Moon",
    "Mars",
    "Mercury",
    "Jupiter",
    "Venus",
    "Saturn",
    "Rahu",
    "Ketu",
}


def _prokerala_planet_payload() -> dict[str, object]:
    return {
        "status": "ok",
        "data": {
            "planet_position": [
                {"id": 100, "name": "Ascendant", "longitude": 225.41, "speed": 0.0},
                {"id": 0, "name": "Sun", "longitude": 118.42, "speed": 0.96},
                {"id": 1, "name": "Moon", "longitude": 345.18, "speed": 13.21},
                {"id": 2, "name": "Mercury", "longitude": 142.33, "speed": 1.40},
                {"id": 3, "name": "Venus", "longitude": 116.12, "speed": 1.22},
                {"id": 4, "name": "Mars", "longitude": 165.80, "speed": 0.62},
                {"id": 5, "name": "Jupiter", "longitude": 221.70, "speed": 0.05},
                {"id": 6, "name": "Saturn", "longitude": 329.40, "speed": -0.06},
                {"id": 101, "name": "Rahu", "longitude": 185.00, "speed": -0.05},
                {"id": 102, "name": "Ketu", "longitude": 5.00, "speed": -0.05},
            ]
        },
    }


async def test_2_1a_08_prokerala_engine_oauth_caching_and_immediate_failure() -> None:
    """Case 2.1a#08: OAuth2 token caching/refresh and immediate error on 500/timeout."""
    token_calls = 0
    planet_calls = 0
    now_holder = [1000.0]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls, planet_calls
        if request.url.path == "/token":
            token_calls += 1
            return httpx.Response(
                200,
                json={"access_token": f"tok_{token_calls}", "expires_in": 3600},
            )
        if request.url.path == "/v2/astrology/planet-position":
            planet_calls += 1
            return httpx.Response(200, json=_prokerala_planet_payload())
        return httpx.Response(404, json={"error": "not found"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        engine = ProkeralaEngine(
            client_id="cid",
            client_secret="csec",
            base_url="https://api.prokerala.test",
            timeout_seconds=15.0,
            client=client,
            clock=lambda: now_holder[0],
        )

        birth_utc = datetime(1995, 8, 15, 9, 0, 0, tzinfo=UTC)

        # Call 1: fetches token
        snap1 = await engine.calculate_planetary_positions(
            birth_utc, 26.9124, 75.7873, "lahiri"
        )
        assert snap1.provider_name == "prokerala"
        assert 0.0 <= snap1.lagna_longitude < 360.0
        assert set(snap1.planets.keys()) == NINE_GRAHAS
        for p in snap1.planets.values():
            assert 0.0 <= p.longitude < 360.0
        assert token_calls == 1

        # Call 2: reuses cached token while valid (1000 + 500 < 1000 + 3600 - 60)
        now_holder[0] = 1500.0
        snap2 = await engine.calculate_planetary_positions(
            birth_utc, 26.9124, 75.7873, "lahiri"
        )
        assert snap2.provider_name == "prokerala"
        assert token_calls == 1

        # Call 3: past expires_in - 60s -> refreshes token
        now_holder[0] = 4545.0
        await engine.calculate_planetary_positions(
            birth_utc, 26.9124, 75.7873, "lahiri"
        )
        assert token_calls == 2
        assert planet_calls == 3

    # (b) HTTP 500 raises ProviderCalculationError immediately (0 long retries)
    err_calls = 0

    def error_500_handler(request: httpx.Request) -> httpx.Response:
        nonlocal err_calls
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        err_calls += 1
        return httpx.Response(500, json={"error": "upstream failure"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(error_500_handler)
    ) as client_500:
        engine_500 = ProkeralaEngine(
            client_id="cid",
            client_secret="csec",
            base_url="https://api.prokerala.test",
            client=client_500,
        )
        with pytest.raises(ProviderCalculationError):
            await engine_500.calculate_planetary_positions(
                datetime(1995, 8, 15, 9, 0, 0, tzinfo=UTC),
                26.9124,
                75.7873,
                "lahiri",
            )
        assert err_calls == 1

    # (b2) TimeoutException raises ProviderCalculationError immediately (0 retries)
    timeout_calls = 0

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        timeout_calls += 1
        raise httpx.ReadTimeout("Prokerala timed out", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(timeout_handler)
    ) as client_to:
        engine_to = ProkeralaEngine(
            client_id="cid",
            client_secret="csec",
            base_url="https://api.prokerala.test",
            client=client_to,
        )
        with pytest.raises(ProviderCalculationError):
            await engine_to.calculate_planetary_positions(
                datetime(1995, 8, 15, 9, 0, 0, tzinfo=UTC),
                26.9124,
                75.7873,
                "lahiri",
            )
        assert timeout_calls == 1


async def test_2_1a_09_swisseph_engine_planetary_and_transit_positions() -> None:
    """Case 2.1a#09: SwissEphEngine with bundled sepl_18.se1 & semo_18.se1."""
    assert (EPHE_DIR / "sepl_18.se1").is_file(), "sepl_18.se1 must be bundled (D-042)"
    assert (EPHE_DIR / "semo_18.se1").is_file(), "semo_18.se1 must be bundled (D-042)"

    engine = SwissEphEngine(ephe_path=EPHE_DIR)
    snap = await engine.calculate_planetary_positions(
        datetime(1995, 8, 15, 9, 0, 0, tzinfo=UTC),
        26.9124,
        75.7873,
        "lahiri",
    )
    assert snap.provider_name == "pyswisseph"
    assert 0.0 <= snap.lagna_longitude < 360.0
    assert set(snap.planets.keys()) == NINE_GRAHAS
    for p in snap.planets.values():
        assert 0.0 <= p.longitude < 360.0

    rahu_lon = snap.planets["Rahu"].longitude
    ketu_lon = snap.planets["Ketu"].longitude
    expected_ketu = (rahu_lon + 180.0) % 360.0
    angular_diff = abs(((ketu_lon - expected_ketu + 180.0) % 360.0) - 180.0)
    assert angular_diff <= 0.0001
    assert snap.planets["Sun"].speed != 0.0
    assert snap.planets["Moon"].speed != 0.0

    transit = await engine.calculate_transit_positions(
        datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
        "lahiri",
    )
    assert transit.provider_name == "pyswisseph"
    assert set(transit.planets.keys()) == {"Jupiter", "Saturn", "Rahu", "Ketu"}
    for tp in transit.planets.values():
        assert 0.0 <= tp.longitude < 360.0
        assert isinstance(tp.speed, float)
