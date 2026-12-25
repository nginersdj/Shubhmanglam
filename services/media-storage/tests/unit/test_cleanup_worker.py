"""Unit tests for media-storage daily cleanup worker & compose wiring (1.2#1-9, 13)."""

from __future__ import annotations

import ast
import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from media_storage.adapters.db.fake_uow import build_contract_harness
from media_storage.application.cleanup_expired_use_case import CleanupExpiredUseCase
from media_storage.domain.entities import (
    CleanupRun,
    IdempotencyRecord,
    MediaRecord,
    TempAccessLink,
)
from media_storage.domain.rules import (
    compute_cleanup_schedule_slot,
    parse_cleanup_schedule_ist,
)
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.worker.runner import CleanupWorkerRunner
from shared.errors import DomainError

REPO_ROOT = Path(__file__).resolve().parents[4]
SERVICE_DIR = REPO_ROOT / "services" / "media-storage"


def _make_record(
    media_id: str,
    *,
    category: str = "user_voice_notes",
    status: MediaLifecycleStatus = MediaLifecycleStatus.ACTIVE,
    file_type: str = "audio/ogg",
    size_bytes: int = 64,
    expires_at: datetime | None = None,
    created_at: datetime | None = None,
    deleted_at: datetime | None = None,
) -> MediaRecord:
    ts = created_at or datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    return MediaRecord(
        media_id=media_id,
        category=category,
        status=status,
        file_type=file_type,
        size_bytes=size_bytes,
        sha256="a" * 64,
        storage_backend="fake",
        storage_key=f"{category}/2026/12/01/{media_id}.bin",
        source_mode="direct_upload",
        ttl_seconds=2592000 if expires_at is not None else None,
        expires_at=expires_at,
        created_at=ts,
        deleted_at=deleted_at,
        updated_at=ts,
    )


def _build_use_case(
    *,
    now_utc: datetime,
    batch_size: int = 100,
) -> tuple[CleanupExpiredUseCase, object]:
    harness = build_contract_harness(now_utc=now_utc)
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
        error_counter=harness.container.error_counter,
        batch_size=batch_size,
    )
    return use_case, harness


def test_1_2_1_cleanup_schedule_ist_utc_slot_and_due_flag() -> None:
    """1.2#1: 02:00 IST resolves to 20:30 UTC previous day with same-day catch-up."""
    # 2026-12-25 01:30 IST == 2026-12-24T20:00:00Z -> not due yet
    before = datetime(2026, 12, 24, 20, 0, 0, tzinfo=UTC)
    slot_before = compute_cleanup_schedule_slot(before, "02:00")
    assert slot_before.scheduled_for_utc == datetime(
        2026, 12, 24, 20, 30, 0, tzinfo=UTC
    )
    assert slot_before.is_due is False

    # 2026-12-25 02:00 IST == 2026-12-24T20:30:00Z -> exactly due
    exact = datetime(2026, 12, 24, 20, 30, 0, tzinfo=UTC)
    slot_exact = compute_cleanup_schedule_slot(exact, "02:00")
    assert slot_exact.scheduled_for_utc == datetime(2026, 12, 24, 20, 30, 0, tzinfo=UTC)
    assert slot_exact.is_due is True

    # 2026-12-25 14:00 IST == 2026-12-25T08:30:00Z -> same IST day, catch-up due
    after = datetime(2026, 12, 25, 8, 30, 0, tzinfo=UTC)
    slot_after = compute_cleanup_schedule_slot(after, "02:00")
    assert slot_after.scheduled_for_utc == datetime(2026, 12, 24, 20, 30, 0, tzinfo=UTC)
    assert slot_after.is_due is True


def test_1_2_2_cleanup_schedule_parser_custom_and_invalid() -> None:
    """1.2#2: Valid HH:MM resolves in Asia/Kolkata; invalid raises DomainError."""
    assert parse_cleanup_schedule_ist("03:30") == (3, 30)
    # 2026-12-25 05:30 IST == 2026-12-25T00:00:00Z -> 03:30 IST is 2026-12-24T22:00:00Z
    slot = compute_cleanup_schedule_slot(
        datetime(2026, 12, 25, 0, 0, 0, tzinfo=UTC),
        "03:30",
    )
    assert slot.scheduled_for_utc == datetime(2026, 12, 24, 22, 0, 0, tzinfo=UTC)
    assert slot.is_due is True

    for bad in ("25:00", "bad", "", "12:60", "-01:00", "2:00"):
        with pytest.raises(DomainError):
            parse_cleanup_schedule_ist(bad)


async def test_1_2_3_daily_cleanup_deletes_expired_preserves_active_and_deleted() -> (
    None
):
    """1.2#3 (AT-MEDIA-009): Expired voice deleted; active/chart/deleted preserved."""
    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)  # 09:30 IST (due)
    t0 = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
        error_counter=harness.container.error_counter,
    )

    expired_bytes = b"OggS" + b"\x11" * 60
    active_bytes = b"OggS" + b"\x22" * 40
    chart_bytes = b"\x89PNG\r\n\x1a\n" + b"\x33" * 50

    rec_expired = _make_record(
        "med_exp",
        category="user_voice_notes",
        size_bytes=len(expired_bytes),
        expires_at=now - timedelta(hours=1),
    )
    rec_active = _make_record(
        "med_act",
        category="user_voice_notes",
        size_bytes=len(active_bytes),
        expires_at=now + timedelta(days=10),
    )
    rec_chart = _make_record(
        "med_chart",
        category="chart_images",
        file_type="image/png",
        size_bytes=len(chart_bytes),
        expires_at=None,
    )
    rec_deleted = _make_record(
        "med_del",
        category="user_voice_notes",
        status=MediaLifecycleStatus.DELETED,
        size_bytes=32,
        expires_at=now - timedelta(days=2),
        deleted_at=t0,
    )

    for rec in (rec_expired, rec_active, rec_chart, rec_deleted):
        harness.db.media_records[rec.media_id] = rec
    harness.storage.objects[rec_expired.storage_key] = expired_bytes
    harness.storage.objects[rec_active.storage_key] = active_bytes
    harness.storage.objects[rec_chart.storage_key] = chart_bytes
    harness.db.temp_access_links["med_exp"] = TempAccessLink(
        media_id="med_exp",
        token="tok_expired_voice",
        issued_at=now - timedelta(minutes=2),
        expires_at=now + timedelta(minutes=3),
        last_extended_at=now - timedelta(minutes=2),
    )

    run = await use_case.run_daily_cleanup(now)
    assert run is not None
    assert run.status == "completed"
    assert run.files_deleted == 1
    assert run.bytes_reclaimed == len(expired_bytes)
    assert run.error_count == 0
    assert run.locked_until is None

    # Expired voice note deleted from storage, link removed, status=expired
    assert rec_expired.storage_key not in harness.storage.objects
    assert "med_exp" not in harness.db.temp_access_links
    assert harness.db.media_records["med_exp"].status == MediaLifecycleStatus.EXPIRED
    assert harness.db.media_records["med_exp"].deleted_at == now

    # Active voice note & chart_images remain active and intact
    assert harness.db.media_records["med_act"].status == MediaLifecycleStatus.ACTIVE
    assert harness.storage.objects[rec_active.storage_key] == active_bytes
    assert harness.db.media_records["med_chart"].status == MediaLifecycleStatus.ACTIVE
    assert harness.storage.objects[rec_chart.storage_key] == chart_bytes

    # Already-deleted record untouched
    assert harness.db.media_records["med_del"].status == MediaLifecycleStatus.DELETED
    assert harness.db.media_records["med_del"].deleted_at == t0


async def test_1_2_4_daily_cleanup_batches_of_100_and_extends_lease() -> None:
    """1.2#4: 205 expired records processed in 3 batches of 100 with lease extension."""
    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
        error_counter=harness.container.error_counter,
        batch_size=100,
        lease_minutes=15,
    )

    payload = b"OggS123456"  # 10 bytes
    for idx in range(205):
        mid = f"med_batch_{idx:03d}"
        rec = _make_record(
            mid,
            size_bytes=len(payload),
            expires_at=now - timedelta(minutes=idx + 1),
        )
        harness.db.media_records[mid] = rec
        harness.storage.objects[rec.storage_key] = payload

    run = await use_case.run_daily_cleanup(now)
    assert run is not None
    assert run.status == "completed"
    assert run.files_deleted == 205
    assert run.bytes_reclaimed == 205 * len(payload)
    assert run.error_count == 0
    assert len(harness.storage.objects) == 0
    assert all(
        r.status == MediaLifecycleStatus.EXPIRED
        for r in harness.db.media_records.values()
    )
    # 3 batches (100, 100, 5) -> lease extended per batch
    assert len(harness.db.lease_extension_calls) >= 3
    for _run_id, extended_until in harness.db.lease_extension_calls:
        assert extended_until == now + timedelta(minutes=15)


async def test_1_2_5_daily_cleanup_partial_error_retains_active_and_alerts() -> None:
    """1.2#5: Storage delete failure keeps first active, expires second, emits alert."""
    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
        error_counter=harness.container.error_counter,
    )

    rec1 = _make_record(
        "med_fail_1",
        size_bytes=20,
        expires_at=now - timedelta(hours=2),
    )
    rec2 = _make_record(
        "med_ok_2",
        size_bytes=30,
        expires_at=now - timedelta(hours=1),
    )
    harness.db.media_records[rec1.media_id] = rec1
    harness.db.media_records[rec2.media_id] = rec2
    harness.storage.objects[rec1.storage_key] = b"x" * 20
    harness.storage.objects[rec2.storage_key] = b"y" * 30
    harness.storage.fail_delete_keys.add(rec1.storage_key)

    run = await use_case.run_daily_cleanup(now)
    assert run is not None
    assert run.status == "completed"
    assert run.files_deleted == 1
    assert run.bytes_reclaimed == 30
    assert run.error_count == 1

    # First stays active for next run; second is expired and deleted
    assert harness.db.media_records["med_fail_1"].status == MediaLifecycleStatus.ACTIVE
    assert harness.db.media_records["med_fail_1"].deleted_at is None
    assert harness.db.media_records["med_ok_2"].status == MediaLifecycleStatus.EXPIRED
    assert rec2.storage_key not in harness.storage.objects

    cleanup_alerts = [
        a for a in harness.alert_sink.alerts if a.category == "media_cleanup_error"
    ]
    assert len(cleanup_alerts) >= 1
    assert cleanup_alerts[0].severity == "error"


async def test_1_2_6_daily_cleanup_unhandled_error_retries_up_to_3_then_fails() -> None:
    """1.2#6: Attempts 1-2 reset to pending; attempt 3 marks terminal failed."""
    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    harness.db.fail_list_expired = True
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
        error_counter=harness.container.error_counter,
        max_attempts=3,
    )

    # Attempt 1 -> pending, lease released, alert emitted
    run1 = await use_case.run_daily_cleanup(now)
    assert run1 is not None
    assert run1.status == "pending"
    assert run1.attempts == 1
    assert run1.locked_until is None
    assert run1.last_error is not None and len(run1.last_error) > 0

    # Attempt 2 -> pending, lease released, alert emitted
    run2 = await use_case.run_daily_cleanup(now)
    assert run2 is not None
    assert run2.run_id == run1.run_id
    assert run2.status == "pending"
    assert run2.attempts == 2
    assert run2.locked_until is None

    # Attempt 3 -> terminal failed, lease released, alert emitted
    run3 = await use_case.run_daily_cleanup(now)
    assert run3 is not None
    assert run3.run_id == run1.run_id
    assert run3.status == "failed"
    assert run3.attempts == 3
    assert run3.locked_until is None
    assert run3.last_error is not None

    # Attempt 4 -> never reclaimed again (attempts < 3 guard)
    run4 = await use_case.run_daily_cleanup(now)
    assert run4 is None
    stored = harness.db.cleanup_runs[run1.run_id]
    assert stored.status == "failed"
    assert stored.attempts == 3

    cleanup_alerts = [
        a for a in harness.alert_sink.alerts if a.category == "media_cleanup_error"
    ]
    assert len(cleanup_alerts) == 3
    assert all(a.severity == "error" for a in cleanup_alerts)


async def test_1_2_7_daily_cleanup_and_hygiene_prune_stale_links_and_idempotency() -> (
    None
):
    """1.2#7: Prune links expired >24h and idempotency >7d; keep fresher rows."""
    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
    )

    harness.db.temp_access_links["med_a"] = TempAccessLink(
        media_id="med_a",
        token="tok_active",
        issued_at=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=4),
        last_extended_at=now - timedelta(minutes=1),
    )
    harness.db.temp_access_links["med_b"] = TempAccessLink(
        media_id="med_b",
        token="tok_exp_1h",
        issued_at=now - timedelta(hours=2),
        expires_at=now - timedelta(hours=1),
        last_extended_at=now - timedelta(hours=2),
    )
    harness.db.temp_access_links["med_c"] = TempAccessLink(
        media_id="med_c",
        token="tok_exp_25h",
        issued_at=now - timedelta(hours=26),
        expires_at=now - timedelta(hours=25),
        last_extended_at=now - timedelta(hours=26),
    )

    pruned_links = await use_case.prune_stale_temp_links(now)
    assert pruned_links == 1
    assert set(harness.db.temp_access_links.keys()) == {"med_a", "med_b"}

    # Re-add >24h expired link and seed idempotency records for full daily cleanup
    harness.db.temp_access_links["med_c"] = TempAccessLink(
        media_id="med_c",
        token="tok_exp_25h",
        issued_at=now - timedelta(hours=26),
        expires_at=now - timedelta(hours=25),
        last_extended_at=now - timedelta(hours=26),
    )
    harness.db.idempotency_records["idem_2d"] = IdempotencyRecord(
        idempotency_key="idem_2d",
        operation="store_media",
        request_hash="a" * 64,
        http_status=200,
        response_json={"status": "Success"},
        created_at=now - timedelta(days=2),
    )
    harness.db.idempotency_records["idem_8d"] = IdempotencyRecord(
        idempotency_key="idem_8d",
        operation="store_media",
        request_hash="b" * 64,
        http_status=200,
        response_json={"status": "Success"},
        created_at=now - timedelta(days=8),
    )

    run = await use_case.run_daily_cleanup(now)
    assert run is not None
    assert run.status == "completed"
    assert set(harness.db.temp_access_links.keys()) == {"med_a", "med_b"}
    assert set(harness.db.idempotency_records.keys()) == {"idem_2d"}


async def test_1_2_8_daily_cleanup_reclaims_expired_lease_preserving_started_at() -> (
    None
):
    """1.2#8: Stuck running row with expired lease is reclaimed on restart."""
    now = datetime(2026, 12, 25, 4, 0, 0, tzinfo=UTC)
    original_started_at = datetime(2026, 12, 24, 20, 31, 0, tzinfo=UTC)
    scheduled_for = datetime(2026, 12, 24, 20, 30, 0, tzinfo=UTC)
    harness = build_contract_harness(now_utc=now)
    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
    )

    stuck_run = CleanupRun(
        run_id="cln_stuck_1",
        scheduled_for=scheduled_for,
        status="running",
        locked_until=now - timedelta(minutes=1),
        attempts=1,
        files_deleted=0,
        bytes_reclaimed=0,
        error_count=0,
        started_at=original_started_at,
        finished_at=None,
        last_error=None,
    )
    harness.db.cleanup_runs[stuck_run.run_id] = stuck_run

    rec = _make_record(
        "med_reclaim",
        size_bytes=16,
        expires_at=now - timedelta(hours=1),
    )
    harness.db.media_records[rec.media_id] = rec
    harness.storage.objects[rec.storage_key] = b"z" * 16

    run = await use_case.run_daily_cleanup(now)
    assert run is not None
    assert run.run_id == "cln_stuck_1"
    assert run.started_at == original_started_at
    assert run.attempts == 2
    assert run.status == "completed"
    assert run.files_deleted == 1
    assert run.bytes_reclaimed == 16
    assert run.locked_until is None
    assert len(harness.db.lease_extension_calls) >= 1
    assert harness.db.lease_extension_calls[0][1] == now + timedelta(minutes=15)


async def test_1_2_9_worker_runner_ticks_and_cancels_cleanly() -> None:
    """1.2#9: CleanupWorkerRunner ticks cleanup & link hygiene and stops cleanly."""
    cleanup_event = asyncio.Event()
    hygiene_event = asyncio.Event()

    class _SpyUseCase:
        def __init__(self) -> None:
            self.cleanup_calls = 0
            self.hygiene_calls = 0

        async def run_daily_cleanup(
            self, now_utc: datetime | None = None
        ) -> CleanupRun | None:
            self.cleanup_calls += 1
            cleanup_event.set()
            return None

        async def prune_stale_temp_links(self, now_utc: datetime | None = None) -> int:
            self.hygiene_calls += 1
            hygiene_event.set()
            return 0

    spy = _SpyUseCase()
    runner = CleanupWorkerRunner(
        use_case=spy,  # type: ignore[arg-type]
        cleanup_poll_seconds=0.02,
        link_hygiene_interval_seconds=0.02,
    )
    await runner.start()
    try:
        await asyncio.wait_for(
            asyncio.gather(cleanup_event.wait(), hygiene_event.wait()),
            timeout=2.0,
        )
    finally:
        await runner.stop()

    assert spy.cleanup_calls >= 1
    assert spy.hygiene_calls >= 1


def test_1_2_13_dockerfile_compose_wiring_and_import_linter() -> None:
    """1.2#13: Dockerfile, docker-compose.yml, and import-linter layer boundaries."""
    dockerfile_path = SERVICE_DIR / "Dockerfile"
    assert dockerfile_path.is_file(), f"Missing {dockerfile_path}"
    dockerfile_text = dockerfile_path.read_text(encoding="utf-8")
    assert "3.13" in dockerfile_text
    assert "uv" in dockerfile_text
    assert "alembic" in dockerfile_text
    assert "uvicorn" in dockerfile_text
    assert "8007" in dockerfile_text

    compose_path = REPO_ROOT / "docker-compose.yml"
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose.get("services", {})
    assert "media-storage" in services, "media-storage missing from docker-compose.yml"
    svc = services["media-storage"]

    ports = [str(p) for p in svc.get("ports", [])]
    assert any("8007" in p for p in ports), f"Expected port 8007 in {ports}"

    env = svc.get("environment", {})
    if isinstance(env, list):
        env_text = "\n".join(str(e) for e in env)
    else:
        env_text = "\n".join(f"{k}={v}" for k, v in env.items())
    assert "DATABASE_URL" in env_text and "db_media" in env_text

    volumes = [str(v) for v in svc.get("volumes", [])]
    assert any("/data/media" in v for v in volumes), (
        f"Expected /data/media volume mount in {volumes}"
    )

    depends_on = svc.get("depends_on", {})
    assert "postgres" in depends_on
    if isinstance(depends_on, dict):
        assert depends_on["postgres"].get("condition") == "service_healthy"

    assert "healthcheck" in svc, "media-storage service must define a healthcheck"

    # Verify worker/ modules only depend inward (never adapters/ or api/)
    worker_dir = SERVICE_DIR / "src" / "media_storage" / "worker"
    for py_file in worker_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("media_storage.adapters"), (
                    f"{py_file.name} must not import adapters: {node.module}"
                )
                assert not node.module.startswith("media_storage.api"), (
                    f"{py_file.name} must not import api: {node.module}"
                )

    result = subprocess.run(
        ["uv", "run", "lint-imports"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, (
        f"uv run lint-imports failed (rc={result.returncode}):\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
