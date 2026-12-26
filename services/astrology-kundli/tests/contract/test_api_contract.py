"""Contract tests for astrology-kundli HTTP API, auth, statuses, and logging.

Covers approved cases: 2.1a#01, 2.1a#02, 2.1a#14, 2.1a#15.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from astrology_kundli.adapters.providers.fake_engine import FakeAstrologyEngine
from astrology_kundli.bootstrap import seed_defaults
from astrology_kundli.domain.errors import AstrologyStatus
from astrology_kundli.main import create_app
from astrology_kundli.settings import AstrologySettings
from shared.logging import configure_logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = (
    REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "astrology-kundli.yaml"
)
SERVICE_ROOT = Path(__file__).resolve().parents[2]

TEST_INTERNAL_KEY = "test-astro-internal-secret-999"
TEST_ADMIN_KEY = "test-astro-admin-secret-888"
TEST_PROKERALA_ID = "pk-client-id-secret-777"
TEST_PROKERALA_SECRET = "pk-client-secret-666"

VALID_HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_01960000000070008000000000000001",
    "X-Turn-Id": "trn_01960000000070008000000000000002",
}

JAIPUR_KUNDLI_PAYLOAD = {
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
        prokerala_client_id=TEST_PROKERALA_ID,
        prokerala_client_secret=TEST_PROKERALA_SECRET,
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


async def test_2_1a_01_envelope_extra_ignore_and_zero_pii(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#01 (AT-ASTRO-01): envelope, extra='ignore', zero PII persisted."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    fake_engine = FakeAstrologyEngine(provider_name="prokerala")
    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=fake_engine,
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )

    valid_statuses = {s.value for s in AstrologyStatus}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_loc = await client.post(
            "/v1/locations/resolve",
            headers=VALID_HEADERS,
            json={"query": "Jaipur", "user_id": "usr_should_be_ignored"},
        )
        assert r_loc.status_code == 200
        body_loc = r_loc.json()
        assert body_loc["schema_version"] == "1.0"
        assert body_loc["status"] in valid_statuses
        assert body_loc["trace_id"] == VALID_HEADERS["X-Trace-Id"]

        r_create = await client.post(
            "/v1/kundlis",
            headers=VALID_HEADERS,
            json={**JAIPUR_KUNDLI_PAYLOAD, "user_id": "usr_should_be_ignored"},
        )
        assert r_create.status_code == 200
        body_create = r_create.json()
        assert body_create["schema_version"] == "1.0"
        assert body_create["status"] == AstrologyStatus.SUCCESS.value
        assert body_create["trace_id"] == VALID_HEADERS["X-Trace-Id"]
        kundli_id = body_create["data"]["kundli_id"]
        assert kundli_id.startswith("knd_")

        r_get = await client.get(
            f"/v1/kundlis/{kundli_id}",
            headers=VALID_HEADERS,
        )
        assert r_get.status_code == 200
        body_get = r_get.json()
        assert body_get["schema_version"] == "1.0"
        assert body_get["status"] == AstrologyStatus.SUCCESS.value
        assert body_get["trace_id"] == VALID_HEADERS["X-Trace-Id"]

    # Verify zero PII persisted in db_astrology
    engine = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT raw_positions_json, chart_data_json "
                        "FROM kundli_snapshots"
                    )
                )
            ).first()
            assert row is not None
            serialized = json.dumps(row[0]) + json.dumps(row[1])
            assert "usr_should_be_ignored" not in serialized
    finally:
        await engine.dispose()


async def test_2_1a_02_locations_resolve_contract(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#02 (AT-ASTRO-02): Jaipur, Aurangabad, state_hint, Rajasthan, London."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    # Pre-seed today's daily_transit_cache so lifespan startup warm does not
    # invoke fake_engine during location resolution contract test (D-047).
    from datetime import datetime
    from zoneinfo import ZoneInfo

    db = create_async_engine(isolated_astrology_test_database)
    try:
        async with db.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO daily_transit_cache "
                    "(transit_date_ist, ayanamsa, source_provider, positions_json) "
                    "VALUES (:d, 'lahiri', 'prokerala', '{}'::jsonb)"
                ),
                {"d": datetime.now(ZoneInfo("Asia/Kolkata")).date()},
            )
    finally:
        await db.dispose()

    fake_engine = FakeAstrologyEngine(provider_name="prokerala")
    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=fake_engine,
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # (a) Jaipur -> exact
        r_a = await client.post(
            "/v1/locations/resolve", headers=VALID_HEADERS, json={"query": "Jaipur"}
        )
        assert r_a.status_code == 200
        d_a = r_a.json()
        assert d_a["status"] == "Success"
        assert d_a["data"]["match_type"] == "exact"
        assert d_a["data"]["resolved"]["city"] == "Jaipur"
        assert d_a["data"]["resolved"]["state"] == "Rajasthan"
        assert d_a["data"]["resolved"]["timezone"] == "Asia/Kolkata"

        # (b) Aurangabad -> ambiguous with Maharashtra & Bihar
        r_b = await client.post(
            "/v1/locations/resolve",
            headers=VALID_HEADERS,
            json={"query": "Aurangabad"},
        )
        assert r_b.status_code == 200
        d_b = r_b.json()
        assert d_b["status"] == "Success"
        assert d_b["data"]["match_type"] == "ambiguous"
        assert d_b["data"]["resolved"] is None
        candidates = d_b["data"]["candidates"]
        assert 2 <= len(candidates) <= 5
        states = {c["state"] for c in candidates}
        assert "Maharashtra" in states
        assert "Bihar" in states

        # (c) Aurangabad + state_hint=Bihar -> exact Bihar
        r_c = await client.post(
            "/v1/locations/resolve",
            headers=VALID_HEADERS,
            json={"query": "Aurangabad", "state_hint": "Bihar"},
        )
        assert r_c.status_code == 200
        d_c = r_c.json()
        assert d_c["data"]["match_type"] == "exact"
        assert d_c["data"]["resolved"]["state"] == "Bihar"

        # (d) Rajasthan -> 422 state_only
        r_d = await client.post(
            "/v1/locations/resolve",
            headers=VALID_HEADERS,
            json={"query": "Rajasthan"},
        )
        assert r_d.status_code == 422
        d_d = r_d.json()
        assert d_d["status"] == "Needs Location / Boundary Review"
        assert d_d["error"]["code"] == "state_only"

        # (e) London -> 422 not_found_in_india_gazetteer
        r_e = await client.post(
            "/v1/locations/resolve", headers=VALID_HEADERS, json={"query": "London"}
        )
        assert r_e.status_code == 422
        d_e = r_e.json()
        assert d_e["status"] == "Needs Location / Boundary Review"
        assert d_e["error"]["code"] == "not_found_in_india_gazetteer"

    assert fake_engine.call_count == 0
    assert fake_engine.transit_call_count == 0


async def test_2_1a_14_auth_validation_service_disabled_and_status_vocabulary(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#14: auth 401/403, 422 D-032 no echo, disabled, 9 statuses."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    # Verify all 9 AstrologyStatus values match astrology-kundli.yaml
    spec: dict[str, Any] = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    yaml_statuses = spec["components"]["schemas"]["AstrologyStatus"]["enum"]
    assert [s.value for s in AstrologyStatus] == yaml_statuses
    assert len(yaml_statuses) == 9

    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # (a) Missing/wrong X-Internal-Api-Key -> 401 envelope with trace_id
        r_unauth = await client.post(
            "/v1/locations/resolve",
            headers={
                "X-Internal-Api-Key": "wrong-key",
                "X-Caller-Service": "conversation-brain",
                "X-Trace-Id": "trc_unauth_1",
            },
            json={"query": "Jaipur"},
        )
        assert r_unauth.status_code == 401
        assert r_unauth.json()["trace_id"] == "trc_unauth_1"

        # (b) Valid key without X-Caller-Service -> 403 envelope
        r_forbid = await client.post(
            "/v1/locations/resolve",
            headers={
                "X-Internal-Api-Key": TEST_INTERNAL_KEY,
                "X-Trace-Id": "trc_forbid_1",
            },
            json={"query": "Jaipur"},
        )
        assert r_forbid.status_code == 403
        assert r_forbid.json()["trace_id"] == "trc_forbid_1"

        # (c) Malformed Pydantic body -> 422 Invalid Input without input echo (D-032)
        r_malformed = await client.post(
            "/v1/kundlis",
            headers=VALID_HEADERS,
            json={"birth_date": "not-a-date", "secret_token": "DO_NOT_ECHO_ME"},
        )
        assert r_malformed.status_code == 422
        body_m = r_malformed.json()
        assert body_m["status"] == "Invalid Input"
        assert "DO_NOT_ECHO_ME" not in json.dumps(body_m)
        for err in body_m["error"]["details"]["errors"]:
            assert "input" not in err

    # (d) service_enabled=false -> 503 Service Disabled on /v1/*; /healthz stays 200
    engine = create_async_engine(isolated_astrology_test_database)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE service_config SET value_json = 'false'::jsonb "
                    "WHERE key = 'service_enabled'"
                )
            )
    finally:
        await engine.dispose()

    app_disabled = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )
    async with (
        app_disabled.router.lifespan_context(app_disabled),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_disabled), base_url="http://test"
        ) as client,
    ):
        r_health = await client.get("/healthz")
        assert r_health.status_code == 200

        for method, path, payload in (
            ("POST", "/v1/locations/resolve", {"query": "Jaipur"}),
            ("POST", "/v1/kundlis", JAIPUR_KUNDLI_PAYLOAD),
            ("GET", "/v1/kundlis/knd_any", None),
        ):
            resp = await client.request(
                method, path, headers=VALID_HEADERS, json=payload
            )
            assert resp.status_code == 503
            assert resp.json()["status"] == "Service Disabled"


async def test_2_1a_15_healthz_readyz_and_structured_logs(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.1a#15: /healthz, /readyz (up & down), JSON logs with no secrets."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    log_stream = io.StringIO()
    configure_logging(service_name="astrology-kundli", stream=log_stream)

    app = create_app(
        _make_settings(isolated_astrology_test_database),
        primary_engine_override=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        r_health = await client.get("/healthz")
        assert r_health.status_code == 200
        assert r_health.json() == {"status": "ok"}

        r_ready = await client.get("/readyz")
        assert r_ready.status_code == 200

        r_create = await client.post(
            "/v1/kundlis",
            headers=VALID_HEADERS,
            json=JAIPUR_KUNDLI_PAYLOAD,
        )
        assert r_create.status_code == 200
        kundli_id = r_create.json()["data"]["kundli_id"]

    raw_logs = log_stream.getvalue()
    assert TEST_INTERNAL_KEY not in raw_logs
    assert TEST_ADMIN_KEY not in raw_logs
    assert TEST_PROKERALA_ID not in raw_logs
    assert TEST_PROKERALA_SECRET not in raw_logs

    parsed_lines = [
        json.loads(line)
        for line in raw_logs.splitlines()
        if line.strip().startswith("{")
    ]
    kundli_logs = [
        entry for entry in parsed_lines if entry.get("kundli_id") == kundli_id
    ]
    assert kundli_logs, "Expected structured log entry carrying kundli_id"
    log_entry = kundli_logs[-1]
    assert log_entry.get("service") == "astrology-kundli"
    assert log_entry.get("trace_id") == VALID_HEADERS["X-Trace-Id"]
    assert log_entry.get("turn_id") == VALID_HEADERS["X-Turn-Id"]
    assert log_entry.get("source_provider") == "prokerala"
    assert log_entry.get("cache_hit") is False
    assert isinstance(log_entry.get("boundary_caution"), bool)
    assert isinstance(log_entry.get("latency_ms"), (int, float))
    assert log_entry.get("status") == "Success"

    # Simulated DB down -> /readyz returns 503
    bad_settings = _make_settings(
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:1/nonexistent_db"
    )
    app_down = create_app(
        bad_settings,
        primary_engine_override=FakeAstrologyEngine(provider_name="prokerala"),
        backup_engine_override=FakeAstrologyEngine(provider_name="pyswisseph"),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_down), base_url="http://test"
    ) as client_down:
        r_ready_down = await client_down.get("/readyz")
        assert r_ready_down.status_code == 503
