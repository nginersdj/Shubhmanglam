"""Unit tests for Task 1.2-fix1 hygiene & ID prefix fixes (1.2-fix1#1, 1.2-fix1#4)."""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime, timedelta

import media_storage.application.cleanup_expired_use_case as cleanup_module
import pytest
from media_storage.adapters.db.fake_uow import build_contract_harness
from media_storage.application.cleanup_expired_use_case import CleanupExpiredUseCase
from media_storage.domain.entities import CleanupRun, MediaRecord
from media_storage.domain.state_machine import MediaLifecycleStatus
from media_storage.worker.tasks import (
    run_scheduled_cleanup_task,
    run_temp_link_hygiene_task,
)
from shared.ids import ALLOWED_PREFIXES, generate_id
from shared.logging import configure_logging


async def test_1_2_fix1_1_cln_prefix_and_cleanup_use_case_uses_generate_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1.2-fix1#1: cln_ in ALLOWED_PREFIXES & CleanupExpiredUseCase uses it directly."""
    assert "cln_" in ALLOWED_PREFIXES

    generated = generate_id("cln_")
    assert generated.startswith("cln_")
    parsed = uuid.UUID(generated[len("cln_") :])
    assert parsed.version == 7
    assert str(parsed)[19].lower() in {"8", "9", "a", "b"}

    # Verify CleanupExpiredUseCase calls generate_id("cln_") directly
    called_prefixes: list[str] = []
    real_generate_id = generate_id

    def _spy_generate_id(prefix: str) -> str:
        called_prefixes.append(prefix)
        return real_generate_id(prefix)

    monkeypatch.setattr(cleanup_module, "generate_id", _spy_generate_id)

    now = datetime(2026, 12, 24, 20, 35, tzinfo=UTC)  # 2026-12-25 02:05 IST (due)
    harness = build_contract_harness(now_utc=now)
    expired = MediaRecord(
        media_id="med_expired_fix1",
        category="user_voice_notes",
        status=MediaLifecycleStatus.ACTIVE,
        file_type="audio/ogg",
        size_bytes=16,
        sha256="b" * 64,
        storage_backend="fake",
        storage_key="user_voice_notes/2026/11/01/med_expired_fix1.bin",
        source_mode="direct_upload",
        ttl_seconds=2592000,
        expires_at=now - timedelta(hours=1),
        created_at=now - timedelta(days=31),
        deleted_at=None,
        updated_at=now - timedelta(days=31),
    )
    harness.db.media_records[expired.media_id] = expired
    harness.storage.objects[expired.storage_key] = b"x" * 16

    use_case = CleanupExpiredUseCase(
        uow_factory=harness.container.uow_factory,
        storage=harness.storage,
        config_store=harness.config_store,
        alert_sink=harness.alert_sink,
        clock=harness.container.clock,
        error_counter=harness.container.error_counter,
    )
    run = await use_case.run_daily_cleanup(now)

    assert run is not None
    assert run.run_id.startswith("cln_")
    assert "cln_" in called_prefixes
    assert "med_" not in called_prefixes


async def test_1_2_fix1_4_worker_tasks_sanitize_error_logs() -> None:
    """1.2-fix1#4: Worker task wrappers log error_type only, never raw DSN/text."""
    secret_dsn = "postgresql+asyncpg://postgres:secretpass@postgres:5432/db_media"

    class _FailingCleanupUseCase:
        async def run_daily_cleanup(
            self, now_utc: datetime | None = None
        ) -> CleanupRun | None:
            raise RuntimeError(secret_dsn)

        async def prune_stale_temp_links(self, now_utc: datetime | None = None) -> int:
            raise RuntimeError(secret_dsn)

    buf = io.StringIO()
    configure_logging("media-storage", stream=buf)

    failing = _FailingCleanupUseCase()
    cleanup_result = await run_scheduled_cleanup_task(failing)  # type: ignore[arg-type]
    hygiene_result = await run_temp_link_hygiene_task(failing)  # type: ignore[arg-type]

    assert cleanup_result is None
    assert hygiene_result == 0

    raw_output = buf.getvalue()
    assert "secretpass" not in raw_output
    assert "postgresql+asyncpg" not in raw_output
    assert secret_dsn not in raw_output

    records = [json.loads(line) for line in raw_output.splitlines() if line.strip()]
    assert len(records) >= 2

    cleanup_logs = [r for r in records if r.get("event") == "worker_cleanup_tick_error"]
    hygiene_logs = [
        r for r in records if r.get("event") == "worker_temp_link_hygiene_error"
    ]
    assert len(cleanup_logs) == 1
    assert len(hygiene_logs) == 1

    for entry in (cleanup_logs[0], hygiene_logs[0]):
        assert entry.get("error_type") == "RuntimeError"
        assert "error" not in entry or "secretpass" not in str(entry["error"])
