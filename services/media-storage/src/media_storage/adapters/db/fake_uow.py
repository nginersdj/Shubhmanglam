"""In-memory test doubles and harness for media-storage contract tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Self

from shared.alerts import AlertPayload
from shared.config_store import ConfigEntry, RuntimeConfigStore

from media_storage.adapters.providers.fake_source_fetcher import FakeSourceFetcher
from media_storage.adapters.providers.fake_storage import FakeStorageAdapter
from media_storage.bootstrap import MediaStorageContainer
from media_storage.domain.entities import (
    CategoryUsage,
    CleanupRun,
    CleanupRunSummary,
    IdempotencyRecord,
    MediaRecord,
    TempAccessLink,
)
from media_storage.domain.rules import default_runtime_config
from media_storage.domain.state_machine import (
    MediaLifecycleStatus,
    is_effectively_expired,
)
from media_storage.ports.repositories import (
    CleanupRunRepository,
    DuplicateIdempotencyKeyError,
    IdempotencyRepository,
    MediaRepository,
    TempLinkRepository,
)
from media_storage.settings import MediaStorageSettings

DEFAULT_RUNTIME_CONFIG: dict[str, Any] = default_runtime_config()


@dataclass
class InMemoryDatabase:
    """In-memory backing store for MediaUnitOfWork with commit/rollback semantics."""

    media_records: dict[str, MediaRecord] = field(default_factory=dict)
    temp_access_links: dict[str, TempAccessLink] = field(default_factory=dict)
    idempotency_records: dict[str, IdempotencyRecord] = field(default_factory=dict)
    cleanup_runs: dict[str, CleanupRun] = field(default_factory=dict)
    lease_extension_calls: list[tuple[str, datetime]] = field(default_factory=list)
    fail_next_commit: bool = False
    fail_list_expired: bool = False


class _InMemoryMediaRepo:
    def __init__(
        self,
        staged: dict[str, MediaRecord],
        db: InMemoryDatabase,
    ) -> None:
        self._staged = staged
        self._db = db

    async def add(self, record: MediaRecord) -> None:
        self._staged[record.media_id] = record

    async def get(self, media_id: str) -> MediaRecord | None:
        return self._staged.get(media_id)

    async def get_for_update(self, media_id: str) -> MediaRecord | None:
        return self._staged.get(media_id)

    async def update_status(
        self,
        media_id: str,
        *,
        status: MediaLifecycleStatus,
        deleted_at: datetime,
        updated_at: datetime,
    ) -> None:
        existing = self._staged.get(media_id)
        if existing is not None:
            self._staged[media_id] = replace(
                existing,
                status=status,
                deleted_at=deleted_at,
                updated_at=updated_at,
            )

    async def get_active_usage_by_category(
        self,
        now_utc: datetime,
    ) -> dict[str, CategoryUsage]:
        counts: dict[str, list[int]] = {}
        for rec in self._staged.values():
            if is_effectively_expired(rec.status, rec.expires_at, now_utc):
                continue
            bucket = counts.setdefault(rec.category, [0, 0])
            bucket[0] += 1
            bucket[1] += rec.size_bytes
        return {
            cat: CategoryUsage(count=vals[0], bytes=vals[1])
            for cat, vals in counts.items()
        }

    async def list_expired_active(
        self,
        now_utc: datetime,
        *,
        limit: int = 100,
        exclude_ids: frozenset[str] = frozenset(),
    ) -> list[MediaRecord]:
        if self._db.fail_list_expired:
            raise RuntimeError("Simulated DB query failure during cleanup")
        expired = [
            rec
            for rec in self._staged.values()
            if rec.status == MediaLifecycleStatus.ACTIVE
            and rec.expires_at is not None
            and rec.expires_at <= now_utc
            and rec.media_id not in exclude_ids
        ]
        expired.sort(key=lambda r: (r.expires_at or now_utc, r.media_id))
        return expired[:limit]


class _InMemoryTempLinkRepo:
    def __init__(
        self,
        staged: dict[str, TempAccessLink],
        media_staged: dict[str, MediaRecord],
    ) -> None:
        self._staged = staged
        self._media_staged = media_staged

    async def get_by_media_id(self, media_id: str) -> TempAccessLink | None:
        return self._staged.get(media_id)

    async def upsert(self, link: TempAccessLink) -> None:
        self._staged[link.media_id] = link

    async def get_with_media_by_token(
        self,
        token: str,
    ) -> tuple[TempAccessLink, MediaRecord] | None:
        for link in self._staged.values():
            if link.token == token:
                media = self._media_staged.get(link.media_id)
                if media is None:
                    return None
                return link, media
        return None

    async def increment_access_count(self, media_id: str) -> None:
        existing = self._staged.get(media_id)
        if existing is not None:
            self._staged[media_id] = replace(
                existing,
                access_count=existing.access_count + 1,
            )

    async def count_active(self, now_utc: datetime) -> int:
        return sum(1 for link in self._staged.values() if link.expires_at > now_utc)

    async def delete_by_media_id(self, media_id: str) -> bool:
        return self._staged.pop(media_id, None) is not None

    async def delete_expired_before(self, cutoff_utc: datetime) -> int:
        to_remove = [
            mid for mid, link in self._staged.items() if link.expires_at < cutoff_utc
        ]
        for mid in to_remove:
            del self._staged[mid]
        return len(to_remove)


class _InMemoryCleanupRunRepo:
    def __init__(
        self,
        staged: dict[str, CleanupRun],
        db: InMemoryDatabase,
    ) -> None:
        self._staged = staged
        self._db = db

    async def get_latest(self) -> CleanupRunSummary | None:
        if not self._staged:
            return None
        latest = max(self._staged.values(), key=lambda r: r.scheduled_for)
        return CleanupRunSummary(
            run_id=latest.run_id,
            scheduled_for=latest.scheduled_for,
            status=latest.status,
            files_deleted=latest.files_deleted,
            bytes_reclaimed=latest.bytes_reclaimed,
            error_count=latest.error_count,
            started_at=latest.started_at,
            finished_at=latest.finished_at,
            last_error=latest.last_error,
        )

    async def get_by_id(self, run_id: str) -> CleanupRun | None:
        return self._staged.get(run_id)

    async def ensure_scheduled_run(
        self,
        *,
        run_id: str,
        scheduled_for: datetime,
    ) -> CleanupRun | None:
        for existing in self._staged.values():
            if existing.scheduled_for == scheduled_for:
                return None
        run = CleanupRun(
            run_id=run_id,
            scheduled_for=scheduled_for,
            status="pending",
            locked_until=None,
            attempts=0,
            files_deleted=0,
            bytes_reclaimed=0,
            error_count=0,
            started_at=None,
            finished_at=None,
            last_error=None,
        )
        self._staged[run_id] = run
        return run

    async def claim_due_run(
        self,
        *,
        now_utc: datetime,
        lease_until: datetime,
        max_attempts: int = 3,
    ) -> CleanupRun | None:
        candidates = [
            r
            for r in self._staged.values()
            if r.attempts < max_attempts
            and (
                (r.status == "pending" and r.scheduled_for <= now_utc)
                or (
                    r.status == "running"
                    and r.locked_until is not None
                    and r.locked_until <= now_utc
                )
            )
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda r: r.scheduled_for)
        chosen = candidates[0]
        claimed = replace(
            chosen,
            status="running",
            locked_until=lease_until,
            attempts=chosen.attempts + 1,
            started_at=chosen.started_at or now_utc,
        )
        self._staged[claimed.run_id] = claimed
        return claimed

    async def extend_lease(
        self,
        run_id: str,
        *,
        locked_until: datetime,
    ) -> None:
        existing = self._staged.get(run_id)
        if existing is not None:
            self._staged[run_id] = replace(existing, locked_until=locked_until)
            self._db.lease_extension_calls.append((run_id, locked_until))

    async def mark_completed(
        self,
        run_id: str,
        *,
        files_deleted: int,
        bytes_reclaimed: int,
        error_count: int,
        finished_at: datetime,
    ) -> None:
        existing = self._staged.get(run_id)
        if existing is not None:
            self._staged[run_id] = replace(
                existing,
                status="completed",
                locked_until=None,
                files_deleted=files_deleted,
                bytes_reclaimed=bytes_reclaimed,
                error_count=error_count,
                finished_at=finished_at,
            )

    async def mark_failed_attempt(
        self,
        run_id: str,
        *,
        status: str,
        last_error: str,
        finished_at: datetime | None = None,
        files_deleted: int | None = None,
        bytes_reclaimed: int | None = None,
        error_count: int | None = None,
    ) -> None:
        existing = self._staged.get(run_id)
        if existing is not None:
            self._staged[run_id] = replace(
                existing,
                status=status,
                locked_until=None,
                last_error=last_error,
                finished_at=finished_at,
                files_deleted=(
                    files_deleted
                    if files_deleted is not None
                    else existing.files_deleted
                ),
                bytes_reclaimed=(
                    bytes_reclaimed
                    if bytes_reclaimed is not None
                    else existing.bytes_reclaimed
                ),
                error_count=(
                    error_count if error_count is not None else existing.error_count
                ),
            )


class _InMemoryIdempotencyRepo:
    def __init__(self, staged: dict[str, IdempotencyRecord]) -> None:
        self._staged = staged

    async def get(self, idempotency_key: str) -> IdempotencyRecord | None:
        return self._staged.get(idempotency_key)

    async def add(self, record: IdempotencyRecord) -> None:
        if record.idempotency_key in self._staged:
            raise DuplicateIdempotencyKeyError(record.idempotency_key)
        self._staged[record.idempotency_key] = record

    async def delete_created_before(self, cutoff_utc: datetime) -> int:
        to_remove = [
            key for key, rec in self._staged.items() if rec.created_at < cutoff_utc
        ]
        for key in to_remove:
            del self._staged[key]
        return len(to_remove)


class InMemoryMediaUnitOfWork:
    """Transactional in-memory UnitOfWork for contract tests."""

    def __init__(self, db: InMemoryDatabase) -> None:
        self._db = db
        self._media_staged: dict[str, MediaRecord] = {}
        self._links_staged: dict[str, TempAccessLink] = {}
        self._idem_staged: dict[str, IdempotencyRecord] = {}
        self._runs_staged: dict[str, CleanupRun] = {}
        self.media: MediaRepository = _InMemoryMediaRepo(self._media_staged, db)
        self.temp_links: TempLinkRepository = _InMemoryTempLinkRepo(
            self._links_staged, self._media_staged
        )
        self.idempotency: IdempotencyRepository = _InMemoryIdempotencyRepo(
            self._idem_staged
        )
        self.cleanup_runs: CleanupRunRepository = _InMemoryCleanupRunRepo(
            self._runs_staged, db
        )

    async def __aenter__(self) -> Self:
        self._media_staged = dict(self._db.media_records)
        self._links_staged = dict(self._db.temp_access_links)
        self._idem_staged = dict(self._db.idempotency_records)
        self._runs_staged = dict(self._db.cleanup_runs)
        self.media = _InMemoryMediaRepo(self._media_staged, self._db)
        self.temp_links = _InMemoryTempLinkRepo(self._links_staged, self._media_staged)
        self.idempotency = _InMemoryIdempotencyRepo(self._idem_staged)
        self.cleanup_runs = _InMemoryCleanupRunRepo(self._runs_staged, self._db)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        if self._db.fail_next_commit:
            self._db.fail_next_commit = False
            raise RuntimeError("Simulated DB commit failure")
        self._db.media_records = dict(self._media_staged)
        self._db.temp_access_links = dict(self._links_staged)
        self._db.idempotency_records = dict(self._idem_staged)
        self._db.cleanup_runs = dict(self._runs_staged)

    async def rollback(self) -> None:
        self._media_staged = dict(self._db.media_records)
        self._links_staged = dict(self._db.temp_access_links)
        self._idem_staged = dict(self._db.idempotency_records)
        self._runs_staged = dict(self._db.cleanup_runs)


class InMemoryConfigRepository:
    """In-memory ConfigRepository for RuntimeConfigStore."""

    def __init__(self) -> None:
        self._entries: dict[str, ConfigEntry] = {}

    async def get_all(self) -> dict[str, ConfigEntry]:
        return dict(self._entries)

    async def seed_missing(
        self,
        defaults: dict[str, Any],
        *,
        updated_by: str = "system",
    ) -> None:
        now = datetime.now(UTC)
        for key, value in defaults.items():
            if key not in self._entries:
                self._entries[key] = ConfigEntry(
                    key=key,
                    value=value,
                    updated_at=now,
                    updated_by=updated_by,
                )

    async def upsert(
        self,
        key: str,
        value: Any,
        *,
        updated_by: str,
    ) -> ConfigEntry:
        entry = ConfigEntry(
            key=key,
            value=value,
            updated_at=datetime.now(UTC),
            updated_by=updated_by,
        )
        self._entries[key] = entry
        return entry


class CapturingAlertSink:
    """AlertSink that records emitted alerts in memory."""

    def __init__(self) -> None:
        self.alerts: list[AlertPayload] = []

    async def emit(self, alert: AlertPayload) -> None:
        self.alerts.append(alert)


@dataclass
class ContractTestHarness:
    """Bundle of fakes and container for media-storage contract tests."""

    db: InMemoryDatabase
    storage: FakeStorageAdapter
    source_fetcher: FakeSourceFetcher
    config_store: RuntimeConfigStore
    alert_sink: CapturingAlertSink
    container: MediaStorageContainer
    db_healthy: bool = True


def build_contract_harness(
    *,
    now_utc: datetime | None = None,
    allow_private_source_urls: bool = False,
) -> ContractTestHarness:
    """Build a fully wired MediaStorageContainer backed by in-memory fakes."""
    db = InMemoryDatabase()
    storage = FakeStorageAdapter()
    source_fetcher = FakeSourceFetcher()
    config_repo = InMemoryConfigRepository()
    config_store = RuntimeConfigStore(
        repo=config_repo,
        defaults=default_runtime_config(),
    )
    alert_sink = CapturingAlertSink()
    fixed_clock = (
        (lambda: now_utc) if now_utc is not None else (lambda: datetime.now(UTC))
    )
    settings = MediaStorageSettings(
        media_storage_backend="fake",
        media_allow_private_source_urls=allow_private_source_urls,
        internal_api_key="test-internal-key",
        admin_api_key="test-admin-key",
    )

    harness: ContractTestHarness

    async def _db_health() -> bool:
        return harness.db_healthy

    container = MediaStorageContainer(
        settings=settings,
        uow_factory=lambda: InMemoryMediaUnitOfWork(db),
        storage=storage,
        source_fetcher=source_fetcher,
        config_store=config_store,
        alert_sink=alert_sink,
        db_health_check=_db_health,
        clock=fixed_clock,
    )
    harness = ContractTestHarness(
        db=db,
        storage=storage,
        source_fetcher=source_fetcher,
        config_store=config_store,
        alert_sink=alert_sink,
        container=container,
    )
    return harness
