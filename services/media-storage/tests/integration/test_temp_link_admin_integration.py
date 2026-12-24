"""Integration tests: Postgres 18 + local volume for temp links & admin (1.1b#11-13)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from media_storage.bootstrap import build_container
from media_storage.main import create_app
from media_storage.settings import MediaStorageSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
SERVICE_DIR = REPO_ROOT / "services" / "media-storage"
VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x33" * 64
VALID_PDF = b"%PDF-1.7\n%integration-pdf\n%%EOF"


class _MutableClock:
    def __init__(self, initial: datetime) -> None:
        self.now = initial

    def __call__(self) -> datetime:
        return self.now


def _db_media_url() -> str:
    if "MEDIA_TEST_DATABASE_URL" in os.environ:
        return os.environ["MEDIA_TEST_DATABASE_URL"]
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "5433")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/db_media"


def _run_alembic_upgrade(database_url: str) -> None:
    alembic_ini = SERVICE_DIR / "alembic.ini"
    assert alembic_ini.is_file(), f"Missing {alembic_ini}"
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        ["uv", "run", "--directory", str(SERVICE_DIR), "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        f"alembic upgrade head failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


async def _truncate_all_media_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE temp_access_links, media_records, "
                "idempotency_records, cleanup_runs, service_config "
                "RESTART IDENTITY CASCADE"
            )
        )


def _internal_headers(idem_key: str | None = None) -> dict[str, str]:
    hdrs = {
        "X-Internal-Api-Key": "test-integration-key",
        "X-Caller-Service": "messaging-gateway",
        "X-Trace-Id": "trc_integration_11b",
    }
    if idem_key is not None:
        hdrs["X-Idempotency-Key"] = idem_key
    return hdrs


def _admin_headers(operator_id: str = "op_1") -> dict[str, str]:
    return {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Operator-Id": operator_id,
        "X-Trace-Id": "trc_integration_11b",
    }


async def test_1_1b_11_postgres_temp_link_download_sliding_and_delete_invalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#11: Store -> temp-link (T=0) -> download -> slide -> delete -> 404."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")

    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    clock = _MutableClock(t0)

    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_all_media_tables(engine)
        settings = MediaStorageSettings(
            database_url=db_url,
            media_storage_backend="local_volume",
            media_storage_root=str(tmp_path),
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
        )
        container = build_container(settings)
        container.clock = clock
        app = create_app(container)

        base_prefix = f"{settings.media_internal_base_url}/v1/internal/download/"
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # 1. Store PNG
                r_store = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-11b-11-store"),
                    data={"category": "chart_images"},
                    files={"file": ("chart.png", VALID_PNG, "image/png")},
                )
                assert r_store.status_code == 200
                media_id = r_store.json()["data"]["media_id"]

                # 2. Issue temp link at T=0:00
                r_link0 = await client.post(
                    f"/v1/media/{media_id}/temp-link", headers=_internal_headers()
                )
                assert r_link0.status_code == 200
                url0 = r_link0.json()["data"]["download_url"]
                token = url0.removeprefix(base_prefix)
                assert datetime.fromisoformat(
                    r_link0.json()["data"]["expires_at"]
                ) == t0 + timedelta(minutes=5)

                # 3. Download streams bytes & increments access_count=1 in Postgres
                r_dl = await client.get(
                    f"/v1/internal/download/{token}", headers=_internal_headers()
                )
                assert r_dl.status_code == 200
                assert r_dl.content == VALID_PNG

                async with engine.connect() as conn:
                    access_count = await conn.scalar(
                        text(
                            "SELECT access_count FROM temp_access_links "
                            "WHERE media_id = :mid"
                        ),
                        {"mid": media_id},
                    )
                    assert access_count == 1

                # 4. Repeat temp-link at T=0:10 -> same token, keeps T+5:00
                clock.now = t0 + timedelta(seconds=10)
                r_link10 = await client.post(
                    f"/v1/media/{media_id}/temp-link", headers=_internal_headers()
                )
                assert r_link10.status_code == 200
                assert r_link10.json()["data"]["download_url"] == url0
                assert datetime.fromisoformat(
                    r_link10.json()["data"]["expires_at"]
                ) == t0 + timedelta(minutes=5)

                # 5. Repeat temp-link at T=4:00 -> same token, extends to T+7:00
                clock.now = t0 + timedelta(minutes=4)
                r_link4m = await client.post(
                    f"/v1/media/{media_id}/temp-link", headers=_internal_headers()
                )
                assert r_link4m.status_code == 200
                assert r_link4m.json()["data"]["download_url"] == url0
                assert datetime.fromisoformat(
                    r_link4m.json()["data"]["expires_at"]
                ) == t0 + timedelta(minutes=7)

                # 6. Delete -> download immediately returns 404 Not Found (D-034)
                r_del = await client.delete(
                    f"/v1/media/{media_id}",
                    headers=_internal_headers(idem_key="int-11b-11-del"),
                )
                assert r_del.status_code == 200

                r_dl_after = await client.get(
                    f"/v1/internal/download/{token}", headers=_internal_headers()
                )
                assert r_dl_after.status_code == 404
                assert r_dl_after.json()["status"] == "Not Found"
        finally:
            if container.close_callback is not None:
                await container.close_callback()
    finally:
        await _truncate_all_media_tables(engine)
        await engine.dispose()


async def test_1_1b_12_concurrent_temp_link_single_row_same_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#12: Concurrent POST /v1/media/{id}/temp-link -> same token & 1 DB row."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")

    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_all_media_tables(engine)
        settings = MediaStorageSettings(
            database_url=db_url,
            media_storage_backend="local_volume",
            media_storage_root=str(tmp_path),
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
        )
        container = build_container(settings)
        app = create_app(container)

        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                r_store = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-11b-12-store"),
                    data={"category": "chart_images"},
                    files={"file": ("chart.png", VALID_PNG, "image/png")},
                )
                assert r_store.status_code == 200
                media_id = r_store.json()["data"]["media_id"]

                async def _req_link() -> httpx.Response:
                    return await client.post(
                        f"/v1/media/{media_id}/temp-link",
                        headers=_internal_headers(),
                    )

                r1, r2 = await asyncio.gather(_req_link(), _req_link())

            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["status"] == "Success"
            assert r2.json()["status"] == "Success"
            assert (
                r1.json()["data"]["download_url"] == r2.json()["data"]["download_url"]
            )

            async with engine.connect() as conn:
                count = await conn.scalar(
                    text(
                        "SELECT COUNT(*) FROM temp_access_links WHERE media_id = :mid"
                    ),
                    {"mid": media_id},
                )
                assert count == 1
        finally:
            if container.close_callback is not None:
                await container.close_callback()
    finally:
        await _truncate_all_media_tables(engine)
        await engine.dispose()


async def test_1_1b_13_postgres_admin_config_persistence_and_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1b#13: PATCH paid_reports -> store -> metrics -> fresh app loads config."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")

    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_all_media_tables(engine)
        settings = MediaStorageSettings(
            database_url=db_url,
            media_storage_backend="local_volume",
            media_storage_root=str(tmp_path),
            internal_api_key="test-integration-key",
            admin_api_key="test-admin-key",
        )
        container1 = build_container(settings)
        await container1.config_store.startup_seed()
        app1 = create_app(container1)

        try:
            transport1 = httpx.ASGITransport(app=app1)
            async with httpx.AsyncClient(
                transport=transport1, base_url="http://test"
            ) as client:
                r_cfg = await client.get(
                    "/v1/admin/config", headers=_admin_headers("op_1")
                )
                assert r_cfg.status_code == 200
                cats = dict(r_cfg.json()["data"]["categories"])
                cats["paid_reports"] = {
                    "enabled": True,
                    "ttl_seconds": None,
                    "allowed_mime_types": ["application/pdf"],
                    "max_size_bytes": None,
                }

                r_patch = await client.patch(
                    "/v1/admin/config",
                    headers=_admin_headers("op_1"),
                    json={"categories": cats},
                )
                assert r_patch.status_code == 200

                async with engine.connect() as conn:
                    updated_by = await conn.scalar(
                        text(
                            "SELECT updated_by FROM service_config "
                            "WHERE key = 'categories'"
                        )
                    )
                    assert updated_by == "op_1"

                # Immediate store succeeds (cache invalidated)
                r_pdf = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-11b-13-pdf"),
                    data={"category": "paid_reports"},
                    files={"file": ("report.pdf", VALID_PDF, "application/pdf")},
                )
                assert r_pdf.status_code == 200
                pdf_id = r_pdf.json()["data"]["media_id"]

                # Issue 1 temp link so active_temp_links == 1
                r_link = await client.post(
                    f"/v1/media/{pdf_id}/temp-link", headers=_internal_headers()
                )
                assert r_link.status_code == 200

                # Metrics reflect DB totals, breakdown, active links, real disk usage
                r_metrics = await client.get(
                    "/v1/admin/metrics", headers=_admin_headers("op_1")
                )
                assert r_metrics.status_code == 200
                m = r_metrics.json()["data"]
                assert m["total_active_files"] == 1
                assert m["total_bytes"] == len(VALID_PDF)
                assert m["by_category"]["paid_reports"] == {
                    "count": 1,
                    "bytes": len(VALID_PDF),
                }
                assert m["active_temp_links"] == 1
                assert m["disk_usage"]["total_bytes"] > 0
                assert 0.0 <= m["disk_usage"]["used_pct"] <= 100.0
        finally:
            if container1.close_callback is not None:
                await container1.close_callback()

        # Fresh app instance against same db_media loads persisted paid_reports
        container2 = build_container(settings)
        app2 = create_app(container2)
        try:
            transport2 = httpx.ASGITransport(app=app2)
            async with httpx.AsyncClient(
                transport=transport2, base_url="http://test"
            ) as client2:
                r_cfg2 = await client2.get(
                    "/v1/admin/config", headers=_admin_headers("op_2")
                )
                assert r_cfg2.status_code == 200
                assert "paid_reports" in r_cfg2.json()["data"]["categories"]
        finally:
            if container2.close_callback is not None:
                await container2.close_callback()
    finally:
        await _truncate_all_media_tables(engine)
        await engine.dispose()
