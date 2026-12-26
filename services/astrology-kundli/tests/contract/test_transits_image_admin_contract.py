"""Contract tests for transits, chart-image, and admin APIs.

Covers approved cases: 2.2#23, 2.2#24.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from astrology_kundli.adapters.clients.fake_media_storage_client import (
    FakeMediaStorageClient,
)
from astrology_kundli.adapters.providers.fake_engine import FakeAstrologyEngine
from astrology_kundli.adapters.providers.fake_renderer import FakeChartImageRenderer
from astrology_kundli.adapters.providers.swisseph_engine import SwissEphEngine
from astrology_kundli.bootstrap import seed_defaults
from astrology_kundli.domain.errors import AstrologyStatus
from astrology_kundli.main import create_app
from astrology_kundli.settings import AstrologySettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_PATH = (
    REPO_ROOT / "docs" / "tech" / "contracts" / "api" / "astrology-kundli.yaml"
)
SERVICE_ROOT = Path(__file__).resolve().parents[2]
EPHE_PATH = SERVICE_ROOT / "data" / "ephe"

TEST_INTERNAL_KEY = "test-astro-22-contract-internal"
TEST_ADMIN_KEY = "test-astro-22-contract-admin"

INTERNAL_HEADERS = {
    "X-Internal-Api-Key": TEST_INTERNAL_KEY,
    "X-Caller-Service": "conversation-brain",
    "X-Trace-Id": "trc_01960000000070008000000000002223",
}
ADMIN_HEADERS = {
    "X-Admin-Api-Key": TEST_ADMIN_KEY,
    "X-Operator-Id": "ops_tester",
    "X-Trace-Id": "trc_01960000000070008000000000002224",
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


def _build_app(db_url: str) -> Any:
    settings = AstrologySettings(
        database_url=db_url,
        internal_api_key=TEST_INTERNAL_KEY,
        admin_api_key=TEST_ADMIN_KEY,
        prokerala_mode="fake",
        swisseph_ephe_path=str(EPHE_PATH),
        gazetteer_path=str(SERVICE_ROOT / "data" / "indian_gazetteer.json"),
        fonts_dir=str(SERVICE_ROOT / "data" / "fonts"),
    )
    kwargs: dict[str, Any] = {
        "primary_engine_override": FakeAstrologyEngine(provider_name="prokerala"),
        "backup_engine_override": SwissEphEngine(EPHE_PATH),
    }
    params = inspect.signature(create_app).parameters
    if "chart_renderer_override" in params:
        kwargs["chart_renderer_override"] = FakeChartImageRenderer()
    if "media_storage_client_override" in params:
        kwargs["media_storage_client_override"] = FakeMediaStorageClient()
    return create_app(settings, **kwargs)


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


async def test_2_2_23_admin_and_internal_auth_and_invalid_config_patch(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#23 (D-007): auth enforcement and invalid PATCH /v1/admin/config."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    app = _build_app(isolated_astrology_test_database)
    valid_statuses = {s.value for s in AstrologyStatus}

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Missing/wrong admin key on admin routes
        for method, path in (
            ("GET", "/v1/admin/config"),
            ("PATCH", "/v1/admin/config"),
            ("GET", "/v1/admin/metrics"),
        ):
            r_no_key = await client.request(method, path, json={})
            assert r_no_key.status_code in {401, 403, 422}, (
                f"{method} {path}: {r_no_key.status_code}"
            )
            assert r_no_key.json()["status"] in valid_statuses

            r_internal_key = await client.request(
                method,
                path,
                headers={"X-Admin-Api-Key": TEST_INTERNAL_KEY, "X-Operator-Id": "op"},
                json={},
            )
            assert r_internal_key.status_code in {401, 403}, (
                f"{method} {path}: {r_internal_key.status_code}"
            )

            r_no_op = await client.request(
                method,
                path,
                headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
                json={},
            )
            assert r_no_op.status_code in {400, 401, 403, 422}, (
                f"{method} {path}: {r_no_op.status_code}"
            )

        # Missing/wrong internal key on /transits and /chart-image
        r_t_unauth = await client.get("/v1/kundlis/knd_123/transits")
        assert r_t_unauth.status_code in {401, 403, 422}
        r_c_unauth = await client.post("/v1/kundlis/knd_123/chart-image", json={})
        assert r_c_unauth.status_code in {401, 403, 422}

        # Invalid admin config values
        r_bad_timeout = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={"prokerala_timeout_seconds": 0},
        )
        assert r_bad_timeout.status_code in {400, 422}, r_bad_timeout.text
        assert r_bad_timeout.json()["status"] == "Invalid Input"

        r_bad_mode = await client.patch(
            "/v1/admin/config",
            headers=ADMIN_HEADERS,
            json={"boundary_review_mode": "yolo"},
        )
        assert r_bad_mode.status_code in {400, 422}, r_bad_mode.text
        assert r_bad_mode.json()["status"] == "Invalid Input"


async def test_2_2_24_openapi_contract_transits_chart_image_and_admin(
    isolated_astrology_test_database: str,
    upgrade_astrology_db: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Case 2.2#24 (REQ-ASTRO-028): responses match astrology-kundli.yaml schemas."""
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_INTERNAL_KEY)
    monkeypatch.setenv("ADMIN_API_KEY", TEST_ADMIN_KEY)
    await _reset_db(isolated_astrology_test_database, upgrade_astrology_db)

    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    schemas = spec["components"]["schemas"]
    valid_statuses = set(schemas["AstrologyStatus"]["enum"])

    app = _build_app(isolated_astrology_test_database)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        knd_id = (
            await client.post(
                "/v1/kundlis", headers=INTERNAL_HEADERS, json=JAIPUR_PAYLOAD
            )
        ).json()["data"]["kundli_id"]

        r_tr = await client.get(
            f"/v1/kundlis/{knd_id}/transits", headers=INTERNAL_HEADERS
        )
        assert r_tr.status_code == 200, r_tr.text
        body_tr = r_tr.json()
        assert body_tr["schema_version"] == "1.0"
        assert body_tr["status"] in valid_statuses
        assert "trace_id" in body_tr
        tr_data = body_tr["data"]
        for req_field in schemas["TransitsData"]["required"]:
            assert req_field in tr_data
        assert set(tr_data["current_transits"].keys()) == {
            "jupiter",
            "saturn",
            "rahu",
            "ketu",
        }
        if tr_data.get("marriage_windows_48m") is not None:
            assert len(tr_data["marriage_windows_48m"]) <= 2

        r_img = await client.post(
            f"/v1/kundlis/{knd_id}/chart-image", headers=INTERNAL_HEADERS, json={}
        )
        assert r_img.status_code == 200, r_img.text
        body_img = r_img.json()
        assert body_img["schema_version"] == "1.0"
        assert body_img["status"] in valid_statuses
        for req_field in schemas["ChartImageData"]["required"]:
            assert req_field in body_img["data"]

        r_cfg = await client.get("/v1/admin/config", headers=ADMIN_HEADERS)
        assert r_cfg.status_code == 200, r_cfg.text
        body_cfg = r_cfg.json()
        assert body_cfg["status"] in valid_statuses
        allowed_cfg_keys = set(schemas["AdminConfigData"]["properties"].keys())
        assert set(body_cfg["data"].keys()) == allowed_cfg_keys

        r_met = await client.get("/v1/admin/metrics", headers=ADMIN_HEADERS)
        assert r_met.status_code == 200, r_met.text
        body_met = r_met.json()
        assert body_met["status"] in valid_statuses
        expected_metric_keys = set(schemas["AdminMetricsData"]["properties"].keys())
        assert expected_metric_keys <= set(body_met["data"].keys())
