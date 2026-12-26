"""Contract test validating KundliData response against astrology-kundli.yaml.

Covers approved case: 2.1b#17.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.bootstrap import seed_defaults
from astrology_kundli.main import create_app
from astrology_kundli.settings import AstrologySettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = (
    REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "astrology-kundli.yaml"
)
SERVICE_ROOT = Path(__file__).resolve().parents[2]

TEST_INTERNAL_KEY = "test-astro-contract-21b-key"
TEST_ADMIN_KEY = "test-astro-contract-21b-admin"

HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_0196000000007000800000000000021b",
}

JAIPUR_PAYLOAD = {
    "birth_date": "1995-08-15",
    "birth_time": "14:30:00",
    "time_accuracy": "Exact",
    "latitude": 26.9124,
    "longitude": 75.7873,
    "timezone": "Asia/Kolkata",
    "ayanamsa": "lahiri",
}


def _make_settings(db_url: str) -> AstrologySettings:
    return AstrologySettings(
        database_url=db_url,
        internal_api_key=TEST_INTERNAL_KEY,
        admin_api_key=TEST_ADMIN_KEY,
        prokerala_mode="fake",
        swisseph_ephe_path=str(SERVICE_ROOT / "data" / "ephe"),
        gazetteer_path=str(SERVICE_ROOT / "data" / "indian_gazetteer.json"),
        fonts_dir=str(SERVICE_ROOT / "data" / "fonts"),
    )


async def _reset_db(db_url: str, upgrade_fn: Callable[[str], None]) -> None:
    upgrade_fn(db_url)
    engine = create_async_engine(db_url)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE TABLE kundli_snapshots, daily_transit_cache, "
                    "api_quota_counters, service_config RESTART IDENTITY CASCADE"
                )
            )
        await seed_defaults(engine)
    finally:
        await engine.dispose()


def _assert_matches_kundli_data_schema(
    body: dict[str, Any], schemas: dict[str, Any]
) -> None:
    assert body["schema_version"] == "1.0"
    assert body["status"] == "Success"
    assert body["trace_id"] == HEADERS["X-Trace-Id"]

    data = body["data"]
    for req in schemas["KundliData"]["required"]:
        assert req in data, f"Missing KundliData.{req}"

    d1 = data["d1"]
    for req in schemas["D1Chart"]["required"]:
        assert req in d1, f"Missing D1Chart.{req}"
    assert len(d1["planets"]) == 9
    planet_names_enum = set(schemas["PlanetDetail"]["properties"]["name"]["enum"])
    signs_enum = set(schemas["PlanetDetail"]["properties"]["sign"]["enum"])
    dignity_enum = set(schemas["PlanetDetail"]["properties"]["dignity"]["enum"])
    for p in d1["planets"]:
        for req in schemas["PlanetDetail"]["required"]:
            assert req in p, f"Missing PlanetDetail.{req}"
        assert p["name"] in planet_names_enum
        assert p["sign"] in signs_enum
        assert p["dignity"] in dignity_enum
        assert 1 <= p["house"] <= 12
        assert 1 <= p["nakshatra_pada"] <= 4
        assert isinstance(p["aspects_houses"], list)

    d9 = data["d9"]
    for req in schemas["D9Chart"]["required"]:
        assert req in d9, f"Missing D9Chart.{req}"
    assert len(d9["planets"]) == 9
    assert isinstance(d9["lagna_vargottama"], bool)
    assert isinstance(d9["chandra_vargottama"], bool)

    dasha = data["dasha"]
    for req in schemas["DashaData"]["required"]:
        assert req in dasha, f"Missing DashaData.{req}"
    assert len(dasha["next_antardashas"]) == 8
    for period in [dasha["active_antardasha"], *dasha["next_antardashas"]]:
        for req in schemas["DashaPeriod"]["required"]:
            assert req in period, f"Missing DashaPeriod.{req}"

    yogas = data["yogas_and_doshas"]
    assert len(yogas) == 24, f"Expected 24 yogas_and_doshas, got {len(yogas)}"
    categories_enum = set(schemas["YogaDoshaItem"]["properties"]["category"]["enum"])
    for item in yogas:
        for req in schemas["YogaDoshaItem"]["required"]:
            assert req in item, f"Missing YogaDoshaItem.{req}"
        assert item["category"] in categories_enum
        assert isinstance(item["present"], bool)
        assert isinstance(item.get("cancellation_reasons", []), list)


async def test_2_1b_17_kundli_data_matches_openapi_schema(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1b#17 (AT-ASTRO-06): POST & GET KundliData match OpenAPI schemas."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    spec: dict[str, Any] = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    schemas = spec["components"]["schemas"]

    swe = SwissEphEngine(ephe_path=SERVICE_ROOT / "data" / "ephe")
    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=swe,
        backup_engine_override=swe,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_post = await client.post("/v1/kundlis", headers=HEADERS, json=JAIPUR_PAYLOAD)
        assert r_post.status_code == 200
        post_body = r_post.json()
        _assert_matches_kundli_data_schema(post_body, schemas)

        knd_id = post_body["data"]["kundli_id"]
        r_get = await client.get(f"/v1/kundlis/{knd_id}", headers=HEADERS)
        assert r_get.status_code == 200
        _assert_matches_kundli_data_schema(r_get.json(), schemas)
