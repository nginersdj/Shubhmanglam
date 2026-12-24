"""Integration tests: Postgres 18 (db_media) + local volume adapter (1.1a#17-18)."""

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
VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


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


async def _truncate_media_tables(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE temp_access_links, media_records, "
                "idempotency_records, cleanup_runs RESTART IDENTITY CASCADE"
            )
        )


def _headers(idem_key: str | None = None) -> dict[str, str]:
    hdrs = {
        "X-Internal-Api-Key": "test-integration-key",
        "X-Caller-Service": "astrology-kundli",
        "X-Trace-Id": "trc_integration_11a",
    }
    if idem_key is not None:
        hdrs["X-Idempotency-Key"] = idem_key
    return hdrs


async def test_1_1a_17_postgres_schema_and_end_to_end_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#17: Alembic 5 tables/indexes; store->info->delete->410 & 0-byte reject."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)

    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    engine = create_async_engine(db_url, pool_size=4)
    try:
        # Verify all 5 tables and expected indexes exist
        async with engine.connect() as conn:
            tables_res = await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            tables = {row[0] for row in tables_res.all()}
            expected_tables = {
                "media_records",
                "temp_access_links",
                "idempotency_records",
                "cleanup_runs",
                "service_config",
            }
            assert expected_tables.issubset(tables), (
                f"Missing tables: {expected_tables - tables}"
            )

            idx_res = await conn.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            )
            indexes = {row[0] for row in idx_res.all()}
            expected_indexes = {
                "idx_media_records_cleanup",
                "idx_media_records_category_status",
                "uq_temp_access_links_token",
                "idx_temp_access_links_expires_at",
            }
            assert expected_indexes.issubset(indexes), (
                f"Missing indexes: {expected_indexes - indexes}"
            )

        await _truncate_media_tables(engine)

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
                # 1. Store PNG chart image
                r_store = await client.post(
                    "/v1/media",
                    headers=_headers(idem_key="int-17-store"),
                    data={"category": "chart_images"},
                    files={"file": ("chart.png", VALID_PNG, "image/png")},
                )
                assert r_store.status_code == 200
                store_data = r_store.json()["data"]
                media_id = store_data["media_id"]
                assert media_id.startswith("med_")

                bin_files = list(tmp_path.glob(f"chart_images/*/*/*/{media_id}.bin"))
                assert len(bin_files) == 1
                assert bin_files[0].read_bytes() == VALID_PNG

                # 2. Info leaves temp_access_links empty
                r_info = await client.get(f"/v1/media/{media_id}", headers=_headers())
                assert r_info.status_code == 200
                assert r_info.json()["data"]["availability"] == "Active"

                async with engine.connect() as conn:
                    link_count = await conn.scalar(
                        text("SELECT COUNT(*) FROM temp_access_links")
                    )
                    assert link_count == 0

                # 3. Seed temp_access_links row directly in Postgres
                now = datetime.now(UTC)
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "INSERT INTO temp_access_links "
                            "(media_id, token, issued_at, expires_at, "
                            "last_extended_at, access_count) "
                            "VALUES (:mid, :tok, :now, :exp, :now, 0)"
                        ),
                        {
                            "mid": media_id,
                            "tok": "tok_int_17_seeded",
                            "now": now,
                            "exp": now + timedelta(minutes=5),
                        },
                    )

                # 4. Delete removes disk file, temp link, and tombstones record
                r_del = await client.delete(
                    f"/v1/media/{media_id}",
                    headers=_headers(idem_key="int-17-del"),
                )
                assert r_del.status_code == 200
                assert r_del.json()["data"]["deleted"] is True
                assert r_del.json()["data"]["link_invalidated"] is True
                assert not bin_files[0].exists()

                async with engine.connect() as conn:
                    link_count_after = await conn.scalar(
                        text(
                            "SELECT COUNT(*) FROM temp_access_links "
                            "WHERE media_id = :mid"
                        ),
                        {"mid": media_id},
                    )
                    status_after = await conn.scalar(
                        text("SELECT status FROM media_records WHERE media_id = :mid"),
                        {"mid": media_id},
                    )
                    assert link_count_after == 0
                    assert status_after == "deleted"

                # 5. Follow-up info returns 410 Expired / Deleted
                r_info_after = await client.get(
                    f"/v1/media/{media_id}", headers=_headers()
                )
                assert r_info_after.status_code == 410
                assert r_info_after.json()["status"] == "Expired / Deleted"

                # 6. 0-byte upload leaves zero disk files and zero new DB rows
                r_empty = await client.post(
                    "/v1/media",
                    headers=_headers(idem_key="int-17-empty"),
                    data={"category": "chart_images"},
                    files={"file": ("empty.png", b"", "image/png")},
                )
                assert r_empty.status_code == 400
                assert r_empty.json()["status"] == "Invalid File / Limit Exceeded"
                remaining_bins = list(tmp_path.rglob("*.bin"))
                assert remaining_bins == []

                async with engine.connect() as conn:
                    total_rows = await conn.scalar(
                        text("SELECT COUNT(*) FROM media_records")
                    )
                    assert total_rows == 1  # Only the tombstoned record from step 1
        finally:
            if container.close_callback is not None:
                await container.close_callback()
    finally:
        await _truncate_media_tables(engine)
        await engine.dispose()


async def test_1_1a_18_concurrent_duplicate_idempotency_key_no_orphan_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.1a#18: Concurrent POST /v1/media with same key yields 1 row & 1 disk file."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)

    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    engine = create_async_engine(db_url, pool_size=4)
    try:
        await _truncate_media_tables(engine)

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

                async def _upload() -> httpx.Response:
                    return await client.post(
                        "/v1/media",
                        headers=_headers(idem_key="int-18-race-key"),
                        data={"category": "chart_images"},
                        files={"file": ("race.png", VALID_PNG, "image/png")},
                    )

                r1, r2 = await asyncio.gather(_upload(), _upload())

            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["status"] == "Success"
            assert r2.json()["status"] == "Success"
            assert r1.json()["data"]["media_id"] == r2.json()["data"]["media_id"]

            bin_files = list(tmp_path.rglob("*.bin"))
            assert len(bin_files) == 1

            async with engine.connect() as conn:
                row_count = await conn.scalar(
                    text("SELECT COUNT(*) FROM media_records")
                )
                assert row_count == 1
        finally:
            if container.close_callback is not None:
                await container.close_callback()
    finally:
        await _truncate_media_tables(engine)
        await engine.dispose()
