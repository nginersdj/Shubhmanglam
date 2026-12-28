---
doc: modules/media-storage-domain
title: Media Storage Domain and Ports
kind: module
covers:
  - services/media-storage/src/*/domain/**
  - services/media-storage/src/*/ports/**
verified: true
---

# Media Storage Domain and Ports

## 1. Purpose
This area defines the pure domain layer (entities, error hierarchy, lifecycle state machine, and validation/policy rules) for the media-storage service (zero I/O). [services/media-storage/src/media_storage/domain/__init__.py:1-1]
It also defines the port protocols (StorageAdapter, SourceFetcher, repositories, and MediaUnitOfWork) for media-storage. [services/media-storage/src/media_storage/ports/__init__.py:1-1]

## 2. Responsibilities and behaviour
- The module defines frozen domain dataclasses for category rules, media records, temporary access links, idempotency records, storage health, category usage, cleanup runs, and storage metrics. [services/media-storage/src/media_storage/domain/entities.py:12-127]
- The module defines 7 service-specific error classes inheriting from `DomainError` (6 direct, plus `StorageObjectMissingError` subclassing `StorageUnavailableError`) with fixed `domain_status` and `code` values and default `http_status` values (`MediaExpiredOrDeletedError` and `InvalidFileError` allow overriding `http_status`). [services/media-storage/src/media_storage/domain/errors.py:10-123]
- The module enforces a one-way `MediaLifecycleStatus` state machine allowing transitions only from `ACTIVE` to `DELETED` or `EXPIRED`. [services/media-storage/src/media_storage/domain/state_machine.py:9-31]
- The module treats non-`ACTIVE` records and `ACTIVE` records with `expires_at <= now_utc` as effectively expired (lazy expiry). [services/media-storage/src/media_storage/domain/state_machine.py:39-47]
- The module builds deterministic storage keys in the format `<category>/<YYYY>/<MM>/<DD>/<media_id>.bin` after validating `_CATEGORY_SLUG_RE` and `_MEDIA_ID_RE`. [services/media-storage/src/media_storage/domain/rules.py:117-124]
- The module validates media category existence, enabled status, and optional positive `ttl_override` before returning effective TTL seconds (`None` means no expiry). [services/media-storage/src/media_storage/domain/rules.py:127-142]
- The module resolves MIME types from `explicit_file_type` then `content_type` (stripping parameters and lowercasing), falling back to application/octet-stream. [services/media-storage/src/media_storage/domain/rules.py:145-155]
- The module validates MIME types against `rule.allowed_mime_types` when non-empty. [services/media-storage/src/media_storage/domain/rules.py:158-167]
- The module checks leading magic bytes for image/png, image/jpeg, audio/ogg, audio/mpeg, audio/wav, and application/pdf. [services/media-storage/src/media_storage/domain/rules.py:170-197]
- The module rejects payloads whose `total_bytes` exceed `rule.max_size_bytes` when configured. [services/media-storage/src/media_storage/domain/rules.py:200-205]
- The module blocks non-`https` URLs, `localhost` variants, and private/loopback/link-local/multicast/reserved/unspecified IP literals or resolved IPs (including IPv4-mapped IPv6) unless `allow_private_urls` is `True`. [services/media-storage/src/media_storage/domain/rules.py:208-264]
- The module computes canonical SHA-256 request hashes over sorted, compact JSON containing `operation` and `payload`. [services/media-storage/src/media_storage/domain/rules.py:267-275]
- The module reuses an existing `TempAccessLink` token when `existing.expires_at > now_utc`, extending `expires_at` to `max(existing.expires_at, candidate)` where `candidate = now_utc + timedelta(seconds=extend_sec)`; otherwise it mints a new token expiring after `base_sec`. [services/media-storage/src/media_storage/domain/rules.py:301-325]
- The module validates partial admin config patches against `_ALLOWED_CONFIG_KEYS`, enforces strict numeric/boolean/regex types, validates `categories` via `_validate_categories_map`, and requires `warn_pct <= critical_pct`. [services/media-storage/src/media_storage/domain/rules.py:387-450]
- The module rate-limits `storage_capacity_warning` and `storage_capacity_critical` alerts per level using a configurable cooldown defaulting to `3600` seconds. [services/media-storage/src/media_storage/domain/rules.py:453-483]
- The module tracks process-local storage error timestamps in a rolling window defaulting to `86400` seconds. [services/media-storage/src/media_storage/domain/rules.py:486-505]
- The module converts an HH:MM IST (Asia/Kolkata) cleanup schedule string into today's UTC slot and flags `is_due`. [services/media-storage/src/media_storage/domain/rules.py:516-539]
- The module declares structural `Protocol` interfaces for binary storage (`StorageAdapter`, with async `put_stream`/`delete`/`check_health` and sync `open_stream` returning `AsyncIterator[bytes]`) and external source fetching (`SourceFetcher`, with async `fetch`). [services/media-storage/src/media_storage/ports/providers.py:20-57]
- The module defines `MediaRepository`, `TempLinkRepository`, `IdempotencyRepository`, `CleanupRunRepository`, `MediaUnitOfWork`, and `DuplicateIdempotencyKeyError`. [services/media-storage/src/media_storage/ports/repositories.py:20-158]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `CategoryRule` | dataclass | `(enabled=True, ttl_seconds=None, max_size_bytes=None, allowed_mime_types=())` | Frozen per-category retention and validation policy | [services/media-storage/src/media_storage/domain/entities.py:12-19] |
| `MediaRecord` | dataclass | `(media_id, category, status, file_type, size_bytes, sha256, storage_backend, storage_key, source_mode, ttl_seconds, expires_at, created_at, deleted_at, updated_at)` | Frozen metadata record for a stored binary object | [services/media-storage/src/media_storage/domain/entities.py:22-39] |
| `TempAccessLink` | dataclass | `(media_id, token, issued_at, expires_at, last_extended_at, access_count=0)` | Frozen temporary internal download link record | [services/media-storage/src/media_storage/domain/entities.py:42-51] |
| `IdempotencyRecord` | dataclass | `(idempotency_key, operation, request_hash, http_status, response_json, created_at)` | Frozen stored mutation response for replay | [services/media-storage/src/media_storage/domain/entities.py:54-63] |
| `StorageHealthInfo` | dataclass | `(available, total_bytes, used_bytes, free_bytes, used_pct)` | Frozen storage availability and disk capacity snapshot | [services/media-storage/src/media_storage/domain/entities.py:66-74] |
| `CategoryUsage` | dataclass | `(count, bytes)` | Frozen active file count and byte usage for one category | [services/media-storage/src/media_storage/domain/entities.py:77-82] |
| `CleanupRunSummary` | dataclass | `(run_id, scheduled_for, status, files_deleted, bytes_reclaimed, error_count, started_at, finished_at, last_error)` | Frozen summary of a daily TTL cleanup run | [services/media-storage/src/media_storage/domain/entities.py:85-97] |
| `CleanupRun` | dataclass | `(run_id, scheduled_for, status, locked_until, attempts, files_deleted, bytes_reclaimed, error_count, started_at, finished_at, last_error)` | Frozen cleanup_runs row with lease and retry metadata | [services/media-storage/src/media_storage/domain/entities.py:100-114] |
| `StorageMetrics` | dataclass | `(total_bytes, total_active_files, by_category, active_temp_links, disk_usage, last_cleanup_run, storage_error_count_24h)` | Frozen aggregated storage usage and health metrics | [services/media-storage/src/media_storage/domain/entities.py:117-127] |
| `MediaNotFoundError` | class | `(message="Media not found", details=None)` | `DomainError` with `http_status=404`, `code="NOT_FOUND"` | [services/media-storage/src/media_storage/domain/errors.py:10-24] |
| `MediaExpiredOrDeletedError` | class | `(message="Media has expired or been deleted", details=None, *, http_status=410)` | `DomainError` with `code="EXPIRED_OR_DELETED"`, default `http_status=410` | [services/media-storage/src/media_storage/domain/errors.py:27-43] |
| `InvalidFileError` | class | `(message="Invalid file or limit exceeded", details=None, *, http_status=400)` | `DomainError` with `code="INVALID_FILE_OR_LIMIT"`, default `http_status=400` | [services/media-storage/src/media_storage/domain/errors.py:46-62] |
| `SourceDownloadFailedError` | class | `(message="Failed to download external media source", details=None)` | `DomainError` with `http_status=502`, `code="SOURCE_DOWNLOAD_FAILED"` | [services/media-storage/src/media_storage/domain/errors.py:65-79] |
| `ServiceDisabledError` | class | `(message="Media storage service is temporarily disabled", details=None)` | `DomainError` with `http_status=503`, `code="SERVICE_DISABLED"` | [services/media-storage/src/media_storage/domain/errors.py:82-96] |
| `StorageUnavailableError` | class | `(message="Underlying media storage is unavailable", details=None)` | `DomainError` with `http_status=503`, `code="STORAGE_UNAVAILABLE"` | [services/media-storage/src/media_storage/domain/errors.py:99-113] |
| `StorageObjectMissingError` | class | `(storage_key)` | Subclass of `StorageUnavailableError` recording `details={"storage_key": storage_key}` | [services/media-storage/src/media_storage/domain/errors.py:116-123] |
| `MediaLifecycleStatus` | StrEnum | `ACTIVE`, `DELETED`, `EXPIRED` | String enum of lifecycle states (`"active"`, `"deleted"`, `"expired"`) | [services/media-storage/src/media_storage/domain/state_machine.py:9-14] |
| `can_transition` | function | `(current, target) -> bool` | Returns `True` iff `current -> target` is in `_ALLOWED_TRANSITIONS` | [services/media-storage/src/media_storage/domain/state_machine.py:26-31] |
| `is_terminal` | function | `(status) -> bool` | Returns `True` for `DELETED` or `EXPIRED` | [services/media-storage/src/media_storage/domain/state_machine.py:34-36] |
| `is_effectively_expired` | function | `(status, expires_at, now_utc) -> bool` | Returns `True` if non-`ACTIVE` or `expires_at <= now_utc` | [services/media-storage/src/media_storage/domain/state_machine.py:39-47] |
| `default_runtime_config` | function | `() -> dict[str, Any]` | Returns seeded default runtime config dict | [services/media-storage/src/media_storage/domain/rules.py:71-92] |
| `parse_category_rules` | function | `(raw) -> dict[str, CategoryRule]` | Converts raw categories mapping into typed `CategoryRule` dict | [services/media-storage/src/media_storage/domain/rules.py:95-114] |
| `build_storage_key` | function | `(category, now_utc, media_id) -> str` | Builds `<category>/<YYYY>/<MM>/<DD>/<media_id>.bin` | [services/media-storage/src/media_storage/domain/rules.py:117-124] |
| `resolve_ttl_seconds` | function | `(category, categories, ttl_override=None) -> int \| None` | Validates category and resolves effective TTL | [services/media-storage/src/media_storage/domain/rules.py:127-142] |
| `resolve_file_type` | function | `(explicit_file_type, content_type) -> str` | Normalizes MIME type or falls back to application/octet-stream | [services/media-storage/src/media_storage/domain/rules.py:145-155] |
| `validate_mime_type` | function | `(file_type, rule) -> None` | Rejects MIME type not in `rule.allowed_mime_types` when non-empty | [services/media-storage/src/media_storage/domain/rules.py:158-167] |
| `validate_magic_bytes` | function | `(file_type, first_chunk) -> None` | Validates leading bytes for 6 known MIME types | [services/media-storage/src/media_storage/domain/rules.py:170-197] |
| `validate_size_limit` | function | `(total_bytes, rule) -> None` | Raises `InvalidFileError` if `total_bytes > rule.max_size_bytes` | [services/media-storage/src/media_storage/domain/rules.py:200-205] |
| `is_blocked_ip` | function | `(ip_str) -> bool` | Checks private, loopback, link-local, multicast, reserved, unspecified | [services/media-storage/src/media_storage/domain/rules.py:208-220] |
| `validate_source_url` | function | `(url, *, allow_private_urls=False, resolved_ips=None) -> None` | Enforces URL scheme and blocks internal/private hosts and IPs | [services/media-storage/src/media_storage/domain/rules.py:223-264] |
| `compute_request_hash` | function | `(operation, payload) -> str` | Returns canonical SHA-256 hex digest | [services/media-storage/src/media_storage/domain/rules.py:267-275] |
| `TempLinkDecision` | dataclass | `(token, issued_at, expires_at, last_extended_at, reused)` | Frozen result of sliding temp-link evaluation | [services/media-storage/src/media_storage/domain/rules.py:278-286] |
| `compute_temp_link_decision` | function | `(existing, *, now_utc, base_sec, extend_sec, token_factory) -> TempLinkDecision` | Reuses and extends active link or mints new token | [services/media-storage/src/media_storage/domain/rules.py:301-325] |
| `validate_admin_config_patch` | function | `(patch, current_config) -> dict[str, Any]` | Validates and normalizes partial runtime config patch | [services/media-storage/src/media_storage/domain/rules.py:387-450] |
| `CapacityAlertEvaluator` | class | `(cooldown_seconds=3600)` with `evaluate(...)` | Evaluates warn/critical capacity alerts with per-level cooldown | [services/media-storage/src/media_storage/domain/rules.py:453-483] |
| `RollingErrorCounter` | class | `(window_seconds=86400)` with `record(now)`, `count_24h(now)` | Process-local rolling 24h storage error counter | [services/media-storage/src/media_storage/domain/rules.py:486-505] |
| `CleanupScheduleSlot` | dataclass | `(scheduled_for_utc, is_due)` | Frozen resolved daily cleanup slot in UTC | [services/media-storage/src/media_storage/domain/rules.py:508-513] |
| `parse_cleanup_schedule_ist` | function | `(schedule_ist) -> tuple[int, int]` | Parses and validates `HH:MM` 24-hour string | [services/media-storage/src/media_storage/domain/rules.py:516-523] |
| `compute_cleanup_schedule_slot` | function | `(now_utc, schedule_ist="02:00") -> CleanupScheduleSlot` | Computes today's IST cleanup slot in UTC and `is_due` | [services/media-storage/src/media_storage/domain/rules.py:526-539] |
| `FetchedSourceStream` | dataclass | `(content_type, chunks)` | Result returned by `SourceFetcher.fetch()` | [services/media-storage/src/media_storage/ports/providers.py:12-17] |
| `StorageAdapter` | Protocol | `backend_name`, `put_stream`, `open_stream`, `delete`, `check_health` | Pluggable binary storage backend interface | [services/media-storage/src/media_storage/ports/providers.py:20-43] |
| `SourceFetcher` | Protocol | `fetch(source_url, auth_header, timeout_seconds, max_retries)` | External source URL downloader protocol | [services/media-storage/src/media_storage/ports/providers.py:46-57] |
| `DuplicateIdempotencyKeyError` | Exception | `()` | Raised on concurrent duplicate `idempotency_key` insert | [services/media-storage/src/media_storage/ports/repositories.py:20-21] |
| `MediaRepository` | Protocol | `add`, `get`, `get_for_update`, `update_status`, `get_active_usage_by_category`, `list_expired_active` | Persistence protocol for `media_records` | [services/media-storage/src/media_storage/ports/repositories.py:24-53] |
| `TempLinkRepository` | Protocol | `get_by_media_id`, `upsert`, `get_with_media_by_token`, `increment_access_count`, `count_active`, `delete_by_media_id`, `delete_expired_before` | Persistence protocol for `temp_access_links` | [services/media-storage/src/media_storage/ports/repositories.py:56-74] |
| `IdempotencyRepository` | Protocol | `get`, `add`, `delete_created_before` | Persistence protocol for `idempotency_records` | [services/media-storage/src/media_storage/ports/repositories.py:77-84] |
| `CleanupRunRepository` | Protocol | `get_latest`, `get_by_id`, `ensure_scheduled_run`, `claim_due_run`, `extend_lease`, `mark_completed`, `mark_failed_attempt` | Persistence protocol for `cleanup_runs` job table | [services/media-storage/src/media_storage/ports/repositories.py:87-136] |
| `MediaUnitOfWork` | Protocol | `media`, `temp_links`, `idempotency`, `cleanup_runs`, `__aenter__`, `__aexit__`, `commit`, `rollback` | Async transactional unit of work protocol | [services/media-storage/src/media_storage/ports/repositories.py:139-158] |

## 4. Data and state
- All 9 domain entities are `@dataclass(frozen=True)` value objects. [services/media-storage/src/media_storage/domain/entities.py:12-127]
- `MediaLifecycleStatus` defines three states: `ACTIVE = "active"`, `DELETED = "deleted"`, and `EXPIRED = "expired"`. [services/media-storage/src/media_storage/domain/state_machine.py:9-14]
- `_ALLOWED_TRANSITIONS` allows `ACTIVE -> {DELETED, EXPIRED}`; `DELETED` and `EXPIRED` have empty transition sets. [services/media-storage/src/media_storage/domain/state_machine.py:17-23]
- `DEFAULT_CATEGORIES` defines `user_voice_notes` (`ttl_seconds=2592000`), `generated_voice_replies` (`ttl_seconds=2592000`), and `chart_images` (`ttl_seconds=None`), all enabled with `max_size_bytes=None` and `allowed_mime_types=()`. [services/media-storage/src/media_storage/domain/rules.py:27-46]
- `CapacityAlertEvaluator._last_emitted_at` holds in-memory per-category timestamps for rate limiting. [services/media-storage/src/media_storage/domain/rules.py:456-458]
- `RollingErrorCounter._timestamps` holds in-memory error timestamps pruned on `record()` and `count_24h()`. [services/media-storage/src/media_storage/domain/rules.py:489-505]
- Module constants define `IST_ZONE = ZoneInfo("Asia/Kolkata")`, `CLEANUP_BATCH_SIZE = 100`, `CLEANUP_LEASE_MINUTES = 15`, `CLEANUP_MAX_ATTEMPTS = 3`, `STALE_TEMP_LINK_RETENTION_HOURS = 24`, and `IDEMPOTENCY_RETENTION_DAYS = 7`. [services/media-storage/src/media_storage/domain/rules.py:20-25]
- NOT_IN_CODE: no database, filesystem, or HTTP client usage in this shard. searched: grep "httpx|sqlalchemy|asyncpg|boto3|pathlib" --path services/media-storage/src/media_storage/domain and --path services/media-storage/src/media_storage/ports

## 5. Key flows
### Source URL SSRF validation (`validate_source_url`)
1. Splits `url` with `urlsplit` and rejects missing `hostname` with `InvalidFileError`. [services/media-storage/src/media_storage/domain/rules.py:230-234]
2. If `allow_private_urls` is `True`, allows only `http` or `https` and returns immediately without IP checks. [services/media-storage/src/media_storage/domain/rules.py:236-239]
3. Otherwise rejects any scheme other than `https`. [services/media-storage/src/media_storage/domain/rules.py:241-242]
4. Rejects `localhost`, `localhost.localdomain`, and `.localhost` suffixes. [services/media-storage/src/media_storage/domain/rules.py:244-248]
5. If `hostname` parses as an IP literal and `is_blocked_ip(hostname)` is `True`, raises `InvalidFileError`. [services/media-storage/src/media_storage/domain/rules.py:250-254]
6. If `resolved_ips` is provided, rejects any entry that is blocked or fails IP parsing with `InvalidFileError`. [services/media-storage/src/media_storage/domain/rules.py:256-264]

### Sliding temp-link decision (`compute_temp_link_decision`)
1. If `existing` is not `None` and `existing.expires_at > now_utc`, computes `candidate = now_utc + timedelta(seconds=extend_sec)` and returns `reused=True` with `expires_at=max(existing.expires_at, candidate)`. [services/media-storage/src/media_storage/domain/rules.py:310-318]
2. Otherwise calls `token_factory()` and returns `reused=False` with `issued_at=now_utc` and `expires_at=now_utc + timedelta(seconds=base_sec)`. [services/media-storage/src/media_storage/domain/rules.py:319-325]

### Daily cleanup schedule slot (`compute_cleanup_schedule_slot`)
1. Parses `schedule_ist` as 24-hour `HH:MM` via `parse_cleanup_schedule_ist`. [services/media-storage/src/media_storage/domain/rules.py:516-531]
2. Treats naive `now_utc` as UTC, converts to `IST_ZONE`, replaces hour/minute with zero seconds/microseconds, and converts back to UTC. [services/media-storage/src/media_storage/domain/rules.py:532-535]
3. Returns `CleanupScheduleSlot(scheduled_for_utc=slot_utc, is_due=aware_utc >= slot_utc)`. [services/media-storage/src/media_storage/domain/rules.py:536-539]

## 6. Dependencies
- Internal: error classes import `DomainError` from `shared.errors`. [services/media-storage/src/media_storage/domain/errors.py:7-7]
- Internal: entities import `MediaLifecycleStatus` from `media_storage.domain.state_machine`. [services/media-storage/src/media_storage/domain/entities.py:9-9]
- Internal: rules import `CategoryRule`, `TempAccessLink`, and `InvalidFileError`. [services/media-storage/src/media_storage/domain/rules.py:17-18]
- Internal: provider protocols import `StorageHealthInfo` from `media_storage.domain.entities`. [services/media-storage/src/media_storage/ports/providers.py:9-9]
- Internal: repository protocols import entity dataclasses and `MediaLifecycleStatus`. [services/media-storage/src/media_storage/ports/repositories.py:9-17]
- External: Python standard library only (`collections.abc`, `dataclasses`, `datetime`, `hashlib`, `ipaddress`, `json`, `math`, `re`, `typing`, `urllib.parse`, `zoneinfo`). [services/media-storage/src/media_storage/domain/rules.py:5-15]

## 7. Configuration
- `default_runtime_config()` returns defaults: `maintenance_mode=False`, `writes_paused=False`, `temp_link_base_sec=300`, `temp_link_extend_sec=180`, `source_fetch_timeout_sec=30`, `source_fetch_max_retries=2`, `cleanup_schedule_ist="02:00"`, `capacity_warn_threshold_pct=80`, `capacity_critical_threshold_pct=90`, and `categories` from `DEFAULT_CATEGORIES`. [services/media-storage/src/media_storage/domain/rules.py:71-92]
- NOT_IN_CODE: no environment variables or settings objects are read in this shard. searched: grep "os\.getenv|os\.environ|settings|ENV" --path services/media-storage/src/media_storage/domain and --path services/media-storage/src/media_storage/ports

## 8. Errors and edge cases handled
- `build_storage_key` raises `InvalidFileError` if `category` fails `_CATEGORY_SLUG_RE` or `media_id` fails `_MEDIA_ID_RE`. [services/media-storage/src/media_storage/domain/rules.py:119-122]
- `resolve_ttl_seconds` raises `InvalidFileError` for unknown category, disabled category, or non-positive `ttl_override`. [services/media-storage/src/media_storage/domain/rules.py:134-140]
- `validate_magic_bytes` checks `len(first_chunk) >= 12` for audio/wav (`RIFF` at `0:4`, `WAVE` at `8:12`), and accepts `ID3` or `\xff\xfb`/`\xff\xf3`/`\xff\xf2` for audio/mpeg. [services/media-storage/src/media_storage/domain/rules.py:182-195]
- `validate_magic_bytes` performs no check for MIME types other than the 6 listed (image/png, image/jpeg, audio/ogg, audio/mpeg, audio/wav, application/pdf). [services/media-storage/src/media_storage/domain/rules.py:170-197]
- `_is_strict_int` and `_is_strict_number` reject booleans (via `not isinstance(value, bool)`) and non-finite floats (via `math.isfinite`). [services/media-storage/src/media_storage/domain/rules.py:289-298]
- `validate_admin_config_patch` rejects `capacity_warn_threshold_pct > capacity_critical_threshold_pct` using patched values falling back to `current_config` (defaults `80` and `90`). [services/media-storage/src/media_storage/domain/rules.py:433-448]
- `parse_category_rules` silently skips entries whose value is not a `Mapping`. [services/media-storage/src/media_storage/domain/rules.py:98-100]
- `StorageObjectMissingError` subclasses `StorageUnavailableError` and records `details={"storage_key": storage_key}`. [services/media-storage/src/media_storage/domain/errors.py:116-123]

## 9. Tests
- `services/media-storage/tests/unit/test_domain_rules.py`: tests storage key and TTL resolution (`test_1_1a_1_storage_key_and_ttl_resolution`), MIME/magic-bytes/size (`test_1_1a_2_magic_bytes_mime_and_size_validation`), SSRF URL validation (`test_1_1a_3_ssrf_source_url_validation`), and lifecycle state machine (`test_1_1a_4_media_lifecycle_state_machine`). [services/media-storage/tests/unit/test_domain_rules.py:27-156]
- `services/media-storage/tests/unit/test_temp_link_and_admin_rules.py`: tests sliding temp-link expiry (`test_1_1b_1_sliding_temp_link_expiry_rules`), admin config validation and capacity thresholds (`test_1_1b_2_admin_config_validation_and_capacity_thresholds`), and rolling 24h error counter (`test_1_1b_3_rolling_24h_storage_error_counter`). [services/media-storage/tests/unit/test_temp_link_and_admin_rules.py:19-19] [services/media-storage/tests/unit/test_temp_link_and_admin_rules.py:137-137] [services/media-storage/tests/unit/test_temp_link_and_admin_rules.py:263-263]
- Contract tests import `MediaRecord`, `TempAccessLink`, `MediaLifecycleStatus`, and `SourceDownloadFailedError`; `services/media-storage/tests/integration/test_import_linter_contract.py` checks import-linter contracts for `media_storage.domain`. [services/media-storage/tests/contract/test_admin_controls_contract.py:10-11] [services/media-storage/tests/contract/test_store_media_contract.py:16-16] [services/media-storage/tests/integration/test_import_linter_contract.py:25-31]

## 10. Unknowns and gaps
- UNKNOWN: `DomainError` base class fields and serialization behaviour are defined in `libs/shared/src/shared/errors.py`, which is outside this shard. [services/media-storage/src/media_storage/domain/errors.py:7-7]
- UNKNOWN: Actual persistence semantics (locking, conflict handling, cascade deletes) for `MediaRepository`, `TempLinkRepository`, `IdempotencyRepository`, `CleanupRunRepository`, and `MediaUnitOfWork` are implemented in adapters outside this shard. [services/media-storage/src/media_storage/ports/repositories.py:24-158]
- UNKNOWN: Actual DNS resolution timing, retry backoff, and atomic write guarantees for `SourceFetcher` and `StorageAdapter` are implemented in adapters outside this shard. [services/media-storage/src/media_storage/ports/providers.py:20-57]
- UNKNOWN: `validate_magic_bytes` does not verify magic headers for MIME types outside the 6 explicitly handled ones; whether other MIME types are allowed relies on runtime `categories` config outside this shard. [services/media-storage/src/media_storage/domain/rules.py:170-197]
