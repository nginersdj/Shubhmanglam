"""Integration tests for media-storage cleanup worker & zero orphans (1.2#10-12)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from media_storage.adapters.db.uow import SqlAlchemyMediaUnitOfWork
from media_storage.application.cleanup_expired_use_case import CleanupExpiredUseCase
from media_storage.bootstrap import build_container
from media_storage.main import create_app
from media_storage.settings import MediaStorageSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[4]
SERVICE_DIR = REPO_ROOT / "services" / "media-storage"
VALID_OGG = b"OggS" + b"\x44" * 80
VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x55" * 96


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
        "X-Trace-Id": "trc_integration_12",
    }
    if idem_key is not None:
        hdrs["X-Idempotency-Key"] = idem_key
    return hdrs


def _admin_headers(operator_id: str = "op_12") -> dict[str, str]:
    return {
        "X-Admin-Api-Key": "test-admin-key",
        "X-Operator-Id": operator_id,
        "X-Trace-Id": "trc_integration_12",
    }


async def test_1_2_10_postgres_daily_cleanup_and_end_to_end_api_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.2#10 (AT-MEDIA-009): Postgres + disk cleanup removes expired voice only."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")
    monkeypatch.setenv("ADMIN_API_KEY", "test-admin-key")

    cleanup_now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)  # 09:30 IST (due)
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
        container.clock = lambda: cleanup_now
        await container.config_store.startup_seed()
        app = create_app(container)

        cleanup_uc = CleanupExpiredUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            config_store=container.config_store,
            alert_sink=container.alert_sink,
            clock=container.clock,
            error_counter=container.error_counter,
        )

        base_prefix = f"{settings.media_internal_base_url}/v1/internal/download/"
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # Store user_voice_notes & issue temp link
                r_voice = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-10-voice"),
                    data={"category": "user_voice_notes"},
                    files={"file": ("voice.ogg", VALID_OGG, "audio/ogg")},
                )
                assert r_voice.status_code == 200
                voice_id = r_voice.json()["data"]["media_id"]

                r_vlink = await client.post(
                    f"/v1/media/{voice_id}/temp-link", headers=_internal_headers()
                )
                assert r_vlink.status_code == 200
                voice_token = r_vlink.json()["data"]["download_url"].removeprefix(
                    base_prefix
                )

                # Store chart_images (expires_at = NULL)
                r_chart = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-10-chart"),
                    data={"category": "chart_images"},
                    files={"file": ("chart.png", VALID_PNG, "image/png")},
                )
                assert r_chart.status_code == 200
                chart_id = r_chart.json()["data"]["media_id"]

                # Backdate voice note expires_at to the past
                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "UPDATE media_records SET expires_at = :exp "
                            "WHERE media_id = :mid"
                        ),
                        {
                            "exp": cleanup_now - timedelta(hours=2),
                            "mid": voice_id,
                        },
                    )

                # Run daily cleanup against real Postgres + local disk
                run = await cleanup_uc.run_daily_cleanup(cleanup_now)
                assert run is not None
                assert run.status == "completed"
                assert run.files_deleted == 1
                assert run.bytes_reclaimed == len(VALID_OGG)
                assert run.error_count == 0

                # Disk check: only 1 .bin file remains (chart_images), zero .tmp files
                bin_files = list(tmp_path.rglob("*.bin"))
                tmp_files = [p for p in tmp_path.rglob("*.tmp") if p.is_file()]
                assert len(bin_files) == 1
                assert chart_id in bin_files[0].name
                assert tmp_files == []

                # DB status is expired
                async with engine.connect() as conn:
                    voice_status = await conn.scalar(
                        text("SELECT status FROM media_records WHERE media_id = :mid"),
                        {"mid": voice_id},
                    )
                    assert voice_status == "expired"

                # GET /v1/media/{voice_id} -> 410 Expired / Deleted
                r_vinfo = await client.get(
                    f"/v1/media/{voice_id}", headers=_internal_headers()
                )
                assert r_vinfo.status_code == 410
                assert r_vinfo.json()["status"] == "Expired / Deleted"

                # Old temp-link download -> 404 Not Found (D-034)
                r_vdl = await client.get(
                    f"/v1/internal/download/{voice_token}",
                    headers=_internal_headers(),
                )
                assert r_vdl.status_code == 404
                assert r_vdl.json()["status"] == "Not Found"

                # Chart remains active and downloadable with exact bytes
                r_cinfo = await client.get(
                    f"/v1/media/{chart_id}", headers=_internal_headers()
                )
                assert r_cinfo.status_code == 200
                assert r_cinfo.json()["data"]["availability"] == "Active"

                r_clink = await client.post(
                    f"/v1/media/{chart_id}/temp-link", headers=_internal_headers()
                )
                assert r_clink.status_code == 200
                chart_token = r_clink.json()["data"]["download_url"].removeprefix(
                    base_prefix
                )
                r_cdl = await client.get(
                    f"/v1/internal/download/{chart_token}",
                    headers=_internal_headers(),
                )
                assert r_cdl.status_code == 200
                assert r_cdl.content == VALID_PNG

                # /v1/admin/metrics shows last_cleanup_run and decremented active count
                r_metrics = await client.get(
                    "/v1/admin/metrics", headers=_admin_headers()
                )
                assert r_metrics.status_code == 200
                m = r_metrics.json()["data"]
                assert m["total_active_files"] == 1
                assert m["last_cleanup_run"] is not None
                assert m["last_cleanup_run"]["status"] == "completed"
                assert m["last_cleanup_run"]["files_deleted"] == 1
                assert m["last_cleanup_run"]["bytes_reclaimed"] == len(VALID_OGG)
        finally:
            if container.close_callback is not None:
                await container.close_callback()
    finally:
        await _truncate_all_media_tables(engine)
        await engine.dispose()


async def test_1_2_11_postgres_concurrent_claim_due_run_skip_locked() -> None:
    """1.2#11: Concurrent claim_due_run (FOR UPDATE SKIP LOCKED) claims exactly once."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)

    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
    scheduled_for = datetime(2026, 12, 24, 20, 30, 0, tzinfo=UTC)
    lease_until = now + timedelta(minutes=15)

    engine = create_async_engine(db_url, pool_size=6)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        await _truncate_all_media_tables(engine)
        async with SqlAlchemyMediaUnitOfWork(session_factory) as uow:
            await uow.cleanup_runs.ensure_scheduled_run(
                run_id="cln_concurrent_1",
                scheduled_for=scheduled_for,
            )
            await uow.commit()

        claimed_event = asyncio.Event()
        release_event = asyncio.Event()

        async def _worker_one() -> object:
            async with SqlAlchemyMediaUnitOfWork(session_factory) as uow:
                run = await uow.cleanup_runs.claim_due_run(
                    now_utc=now,
                    lease_until=lease_until,
                )
                claimed_event.set()
                await release_event.wait()
                await uow.commit()
                return run

        async def _worker_two() -> object:
            await claimed_event.wait()
            async with SqlAlchemyMediaUnitOfWork(session_factory) as uow:
                run = await uow.cleanup_runs.claim_due_run(
                    now_utc=now,
                    lease_until=lease_until,
                )
                await uow.commit()
                return run

        t1 = asyncio.create_task(_worker_one())
        t2 = asyncio.create_task(_worker_two())
        res2 = await asyncio.wait_for(t2, timeout=5.0)
        release_event.set()
        res1 = await asyncio.wait_for(t1, timeout=5.0)

        assert res1 is not None
        assert res2 is None
        assert res1.run_id == "cln_concurrent_1"  # type: ignore[attr-defined]
        assert res1.status == "running"  # type: ignore[attr-defined]
        assert res1.attempts == 1  # type: ignore[attr-defined]
        assert res1.locked_until == lease_until  # type: ignore[attr-defined]
    finally:
        await _truncate_all_media_tables(engine)
        await engine.dispose()


async def test_1_2_12_postgres_local_volume_zero_orphan_files_across_all_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.2#12: Zero .bin and zero .tmp files after reject, delete, batch, cleanup."""
    db_url = _db_media_url()
    _run_alembic_upgrade(db_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "test-integration-key")

    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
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
        container.clock = lambda: now
        await container.config_store.startup_seed()
        app = create_app(container)

        cleanup_uc = CleanupExpiredUseCase(
            uow_factory=container.uow_factory,
            storage=container.storage,
            config_store=container.config_store,
            alert_sink=container.alert_sink,
            clock=container.clock,
            error_counter=container.error_counter,
        )

        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                # 1. Rejected 0-byte & corrupt PNG uploads
                r_empty = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-12-empty"),
                    data={"category": "chart_images"},
                    files={"file": ("empty.png", b"", "image/png")},
                )
                assert r_empty.status_code == 400

                r_corrupt = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-12-corrupt"),
                    data={"category": "chart_images"},
                    files={"file": ("bad.png", b"NOT_A_PNG_HEADER", "image/png")},
                )
                assert r_corrupt.status_code == 400

                # 2. Valid upload + manual DELETE
                r_del_up = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-12-del-up"),
                    data={"category": "chart_images"},
                    files={"file": ("c1.png", VALID_PNG, "image/png")},
                )
                assert r_del_up.status_code == 200
                del_id = r_del_up.json()["data"]["media_id"]
                r_del = await client.delete(
                    f"/v1/media/{del_id}",
                    headers=_internal_headers(idem_key="int-12-12-del"),
                )
                assert r_del.status_code == 200

                # 3. Valid upload + batch-delete
                r_b_up = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-12-b-up"),
                    data={"category": "user_voice_notes"},
                    files={"file": ("v1.ogg", VALID_OGG, "audio/ogg")},
                )
                assert r_b_up.status_code == 200
                batch_id = r_b_up.json()["data"]["media_id"]
                r_bdel = await client.post(
                    "/v1/media/batch-delete",
                    headers=_internal_headers(idem_key="int-12-12-bdel"),
                    json={"media_ids": [batch_id]},
                )
                assert r_bdel.status_code == 200

                # 4. Valid upload backdated past TTL + daily cleanup
                r_ttl_up = await client.post(
                    "/v1/media",
                    headers=_internal_headers(idem_key="int-12-12-ttl-up"),
                    data={"category": "user_voice_notes"},
                    files={"file": ("v2.ogg", VALID_OGG, "audio/ogg")},
                )
                assert r_ttl_up.status_code == 200
                ttl_id = r_ttl_up.json()["data"]["media_id"]

                async with engine.begin() as conn:
                    await conn.execute(
                        text(
                            "UPDATE media_records SET expires_at = :exp "
                            "WHERE media_id = :mid"
                        ),
                        {"exp": now - timedelta(hours=1), "mid": ttl_id},
                    )

                run = await cleanup_uc.run_daily_cleanup(now)
                assert run is not None
                assert run.status == "completed"
                assert run.files_deleted == 1

            # Assert ZERO .bin files and ZERO .tmp files anywhere under root
            assert list(tmp_path.rglob("*.bin")) == []
            assert [p for p in tmp_path.rglob("*.tmp") if p.is_file()] == []
        finally:
            if container.close_callback is not None:
                await container.close_callback()
    finally:
        await _truncate_all_media_tables(engine)
        await engine.dispose()
