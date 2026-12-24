# Media & Storage Service (`media-storage`)
Status: READY

---

## 1. Purpose, and What Is Explicitly Out of Scope

**Purpose:**
`media-storage` is the single durable binary store for the entire Shubhmanglam platform. It stores, organizes, serves via short-lived internal temporary links, and automatically expires all media files across internal microservices (`messaging-gateway`, `voice-speech`, `astrology-kundli`, `conversation-brain`, and future services) through a uniform, channel-neutral, and storage-backend-neutral synchronous REST API (`/v1/...`).

- **Opaque Reference Contract:** Every stored file is referenced externally solely by an opaque `Media ID` (`med_<uuidv7>`). No other service persists binary media or exchanges raw media bytes with peers.
- **Pluggable Storage Backend (`D-004`):** Binary persistence sits behind a `StorageAdapter` protocol. In v1, the active adapter writes to a Local Docker Volume (`/data/media`); migrating to S3, Cloudflare R2, or MinIO later requires adding one adapter class with zero caller or `Media ID` contract changes.
- **Strictly Internal Sliding Temporary Links (`D-004`):** Access to raw bytes is granted via a single active internal temporary link per `Media ID` (5-minute base TTL, +3-minute sliding extension on repeat requests, never shortening an existing longer expiry), stored in PostgreSQL (`db_media`, no Redis in v1). Calling services download bytes into local memory, complete their task, and discard bytes immediately.
- **Zero User PII (`F-023`):** `media-storage` stores zero user identifiers (`user_id`, phone numbers, names, transcripts, or birth data).
- **Standalone Operations (`D-009`):** Runs without an Admin UI using safe local defaults, Postgres-backed `service_config`, `/v1/admin/...` endpoints, and the shared `AlertSink`.

**Explicitly Out of Scope (v1):**
- Per-user ownership or per-user authorization checks (trusted internal services only; callers own user-to-`Media ID` links).
- Exposing raw temporary download links directly to end users (strictly internal service-to-service only; delivery belongs to `messaging-gateway`).
- Legacy or pre-migration WhatsApp audio fetching (greenfield v1, `D-NA-02`).
- Audio/image transcoding, compression, transcription, or rendering (owned by `voice-speech` and `astrology-kundli`).
- Multi-part grouping or conversation ordering (each file receives its own `Media ID`; grouping belongs to `conversation-brain`).
- Enforced upload file-size caps in v1 (unlimited by default; configurable per-category caps are built-in and disabled in v1).

---

## 2. Requirements Covered

Covers **`REQ-MEDIA-001` through `REQ-MEDIA-023`** from [inventory.md](../inventory.md) and [16-media-and-storage-service.md](../../../prds/16-media-and-storage-service.md):

| ID | Summary |
| :--- | :--- |
| `REQ-MEDIA-001` | Uniform sync REST interface with Controller / Caller / Worker layering (`D-006`, `D-011`) |
| `REQ-MEDIA-002` | `Store Media` supporting both direct multipart upload and external temporary source URL (with optional auth header) |
| `REQ-MEDIA-003` | Server-side download of external source URLs so callers never download and re-upload |
| `REQ-MEDIA-004` | Validate non-empty, readable/uncorrupted files; reject empty/invalid files with `Invalid File / Limit Exceeded` |
| `REQ-MEDIA-005` | Consistent internal organization by category and lifecycle metadata (`created_at`, `category`, `file_type`, `size_bytes`, `expires_at`) |
| `REQ-MEDIA-006` | `Retrieve Temporary Access Link` returning internal download URL, expiry timestamp, and file summary |
| `REQ-MEDIA-007` | Single active temporary link per `Media ID`; 5-minute base duration, +3-minute sliding extension (`max(existing, now + 3m)`), no accidental shortening |
| `REQ-MEDIA-008` | Immediate link expiry enforcement and fresh 5-minute re-issue on subsequent request |
| `REQ-MEDIA-009` | Immediate link invalidation upon manual deletion or TTL expiry cleanup |
| `REQ-MEDIA-010` | Strictly internal temporary links (authenticated internal endpoint; never exposed to end users) |
| `REQ-MEDIA-011` | `Check Media Info` lightweight metadata lookup without issuing or extending a temporary link |
| `REQ-MEDIA-012` | Single and batch `Delete Media` removing stored bytes and immediately invalidating active links |
| `REQ-MEDIA-013` | 3 v1 active categories (`user_voice_notes` 30d, `generated_voice_replies` 30d, `chart_images` No Expiry) + config-extensible categories |
| `REQ-MEDIA-014` | Configurable per-category retention (TTL) and optional per-upload TTL override |
| `REQ-MEDIA-015` | Pluggable `StorageAdapter` interface (Local Docker Volume `/data/media` in v1; S3/R2/MinIO-ready with zero caller impact) |
| `REQ-MEDIA-016` | Daily automatic background cleanup worker (`02:00 IST`) permanently deleting expired files and marking records `Expired` |
| `REQ-MEDIA-017` | Unlimited file size in v1 with configurable per-category max size and allowed MIME/format rules ready for future enforcement |
| `REQ-MEDIA-018` | Standardized 7-status vocabulary (`Success`, `Not Found`, `Expired / Deleted`, `Invalid File / Limit Exceeded`, `Source Download Failed`, `Service Disabled`, `Storage Unavailable`) |
| `REQ-MEDIA-019` | Configurable 30-second source-fetch timeout and transient network/5xx retry policy (`Source Download Failed`) |
| `REQ-MEDIA-020` | Storage health & usage metrics (total bytes, counts per category, active links, cleanup counts, storage errors) via `/v1/admin/metrics` |
| `REQ-MEDIA-021` | Capacity warning and storage/cleanup error alerts emitted to pluggable `AlertSink` |
| `REQ-MEDIA-022` | Global maintenance mode and write-pause toggles returning `Service Disabled` |
| `REQ-MEDIA-023` | Standalone safe defaults + Postgres-persisted admin-ready runtime config (`GET/PATCH /v1/admin/config`) |

---

## 3. Stack

Follows [00-baseline.md](../00-baseline.md) with zero unapproved exceptions:

| Layer | Choice | Decision |
| :--- | :--- | :---: |
| Runtime & Web | Python `3.13.x`, `uv`, FastAPI `0.168.x`, Uvicorn, Pydantic `2.14.x`, `pydantic-settings` | `D-002` |
| HTTP Client (Source Fetch) | `httpx` (async, streaming download) | `D-002` |
| Database | PostgreSQL `18` (`db_media`), SQLAlchemy `2.1` async + `asyncpg` + Alembic `1.20` | `D-003` |
| Ephemeral State & Binary Store | **No Redis in v1**: sliding temp links in `db_media` (`temp_access_links`); binary files on Local Docker Volume `/data/media` behind `StorageAdapter` (S3/R2/MinIO-ready) | `D-004` |
| Shared Libs | `libs/shared/` (`envelope`, `ids`, `errors`, `auth`, `logging`, `alerts`, `config_store`) | `D-001`, `D-007`, `D-008`, `D-009` |
| Worker | In-process async `worker/` loop in FastAPI lifespan (daily `02:00 IST` cleanup + expired-link pruning via Postgres `FOR UPDATE SKIP LOCKED`) | `D-015` |
| Quality & Tests | `pytest`, `pytest-asyncio`, `httpx.AsyncClient`, `ruff`, `mypy --strict`, `import-linter` | `D-010`, `D-012` |

**Service Port:** `8007` (internal base URL `http://media-storage:8007`).

---

## 3a. Internal Architecture

Follows [01-code-architecture.md](../01-code-architecture.md) strictly (`api/` & `worker/` → `application/` → `domain/` & `ports/` ← `adapters/`):

```text
services/media-storage/
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 0001_initial_media_tables.py
├── src/media_storage/
│   ├── main.py                              # FastAPI app factory, lifespan (starts worker), global error handler
│   ├── bootstrap.py                         # Composition root wiring settings, DB UoW, StorageAdapter, SourceFetcher, AlertSink, use cases
│   ├── settings.py                          # pydantic-settings env config + safe defaults
│   ├── api/                                 # CONTROLLER LAYER (HTTP only)
│   │   ├── router.py                        # /v1/media, /v1/media/{id}, /v1/media/{id}/temp-link, /v1/media/batch-delete, /v1/internal/download/{token}
│   │   ├── admin_router.py                  # /v1/admin/config, /v1/admin/metrics
│   │   ├── health_router.py                 # /healthz, /readyz
│   │   └── schemas.py                       # Pydantic request/response DTOs (ConfigDict(extra="ignore"))
│   ├── application/                         # CALLER / USE CASE LAYER
│   │   ├── store_media_use_case.py          # Direct upload & source-URL fetch orchestration, idempotency, capacity check
│   │   ├── issue_temp_link_use_case.py      # Single active link + sliding expiry extension
│   │   ├── download_media_use_case.py       # Validate active link token & stream bytes from StorageAdapter
│   │   ├── get_media_info_use_case.py       # Lightweight metadata check
│   │   ├── delete_media_use_case.py         # Single & batch deletion + immediate link invalidation
│   │   ├── cleanup_expired_use_case.py      # Daily TTL expiry cleanup + expired link pruning + capacity/error alerting
│   │   ├── admin_use_case.py                # Config get/patch + metrics aggregation
│   │   └── dto.py                           # Internal command/result dataclasses
│   ├── domain/                              # PURE DOMAIN LAYER (zero I/O)
│   │   ├── entities.py                      # MediaRecord, TempAccessLink, CategoryRule, StorageMetrics
│   │   ├── state_machine.py                 # MediaLifecycleStatus enum & allowed transitions
│   │   ├── rules.py                         # Sliding expiry formula, TTL resolution, category/format/size validation, storage key builder
│   │   └── errors.py                        # DomainError subclasses mapped to the 7 MediaStatus values
│   ├── ports/                               # INTERFACES (Python Protocols)
│   │   ├── repositories.py                  # MediaRepository, TempLinkRepository, CleanupRunRepository, IdempotencyRepository, UnitOfWork
│   │   └── providers.py                     # StorageAdapter, SourceFetcher
│   ├── adapters/                            # CONCRETE INFRASTRUCTURE
│   │   ├── db/
│   │   │   ├── models.py                    # SQLAlchemy 2.1 ORM models
│   │   │   ├── repositories.py              # Async Postgres repository implementations
│   │   │   └── uow.py                       # Async SqlAlchemyUnitOfWork
│   │   └── providers/
│   │       ├── local_volume_storage.py      # LocalVolumeStorageAdapter (/data/media atomic write, stream read, delete, disk usage)
│   │       ├── fake_storage.py              # In-memory FakeStorageAdapter for pytest
│   │       ├── httpx_source_fetcher.py      # Async httpx streaming fetcher (30s budget, transient retry)
│   │       └── fake_source_fetcher.py       # Deterministic FakeSourceFetcher for pytest
│   └── worker/                              # WORKER LAYER
│       ├── runner.py                        # Async scheduler loop (daily 02:00 IST cleanup + periodic expired-link sweep)
│       └── tasks.py                         # Thin task handler invoking CleanupExpiredUseCase
└── tests/
    ├── unit/
    ├── contract/
    └── integration/
```

**Key Interfaces (`ports/providers.py`):**

```python
class StorageAdapter(Protocol):
    async def put_stream(self, storage_key: str, chunks: AsyncIterator[bytes]) -> int:
        """Atomically persist bytes under storage_key and return total size_bytes."""
        ...

    async def open_stream(self, storage_key: str) -> AsyncIterator[bytes]:
        """Yield file chunks for streaming download; raise StorageObjectMissingError if absent."""
        ...

    async def delete(self, storage_key: str) -> None:
        """Idempotently delete object (no error if already absent on disk)."""
        ...

    async def check_health(self) -> StorageHealthInfo:
        """Return availability, total_bytes, used_bytes, free_bytes, used_pct."""
        ...


class SourceFetcher(Protocol):
    async def fetch(
        self,
        source_url: str,
        auth_header: str | None,
        timeout_seconds: float,
        max_retries: int,
    ) -> FetchedSourceStream:
        """Download external temporary URL with transient retry; returns content_type & async byte iterator."""
        ...
```

**Local Volume Storage Adapter (`LocalVolumeStorageAdapter`):**
- Root path: `/data/media` (mounted Docker volume, `MEDIA_STORAGE_ROOT`).
- Storage key format (deterministic, category- and date-organized, `REQ-MEDIA-005`):
  `<category>/<YYYY>/<MM>/<DD>/<media_id>.bin`
- **Atomic writes:** Writes stream to `/data/media/.tmp/<media_id>.<rand>.tmp`, calls `fsync`, validates `size_bytes > 0`, then atomically `os.replace()` into final path so partial/corrupted files are never visible. Deletes temp file on any error or limit violation.
- **Migration readiness (`D-004`, `REQ-MEDIA-015`):** Each `media_records` row persists `storage_backend` (e.g., `"local_volume"`) and `storage_key`, enabling dual-read or background migration when an `S3StorageAdapter` is introduced later.

---

## 3b. Orchestration

Follows [02-orchestration.md](../02-orchestration.md) and [flows.md](../contracts/flows.md):

- **Flows Joined (Synchronous Leaf Service):**
  - **Flow 1 (Inbound Voice Burst):** Called by `messaging-gateway` (`POST /v1/media` with WhatsApp `source_url` and `category="user_voice_notes"`). Time budget: **≤ 30s**.
  - **Flow 2 (Kundli Chart Image):** Called by `astrology-kundli` (`POST /v1/media` direct multipart upload, `category="chart_images"`, No Expiry). Time budget: **≤ 5s**.
  - **Flow 3 (TTS & Outbound Delivery):** Called by `voice-speech` (`POST /v1/media/{id}/temp-link` + download for STT; `POST /v1/media` direct upload for `generated_voice_replies`) and `messaging-gateway` (`POST /v1/media/{id}/temp-link` + download for outbound voice/image delivery). Time budget: **≤ 3s** for link issuance.
- **Flow Coordinated (Background Worker, `D-015`):**
  - **Daily Media TTL Cleanup:** Scheduled in `db_media` (`cleanup_runs`) and executed daily at **`02:00 IST`** (`20:30 UTC`) by `worker/runner.py` using `SELECT ... FOR UPDATE SKIP LOCKED` with a `15m` worker lease (`locked_until`), up to `3` retry attempts, and same-day catch-up if the scheduled slot was missed during downtime. Deletes expired files from `StorageAdapter`, invalidates any active links, marks `media_records.status = 'expired'`, and records cleanup counts.
  - **Expired Temp-Link Hygiene:** Periodic sweep (every 15 minutes) removes expired/invalidated `temp_access_links` rows older than 24h to keep the table compact (expiry itself is enforced immediately at read time via `expires_at > now()`).
- **State Owned:** `media_records`, `temp_access_links`, `idempotency_records`, `cleanup_runs`, `service_config`, and binary files on `/data/media`.
- **Compensation & Single-Layer Retry (`D-014`):**
  - Only `media-storage` retries external source URL downloads (within the 30s timeout budget, transient network/5xx errors only).
  - If DB commit fails after writing a file to `StorageAdapter`, `StoreMediaUseCase` deletes the orphaned object from `StorageAdapter` in a `finally`/compensation block.
  - Callers never blindly retry on `Invalid File / Limit Exceeded`; on `Source Download Failed` or `Storage Unavailable`, callers apply their own UX/fallback (`messaging-gateway` sends rate-limited retry notice; `astrology-kundli` returns `Image Storage Failed` without blocking chart creation).

---

## 4. Data (`db_media`)

All timestamps are `TIMESTAMPTZ` (UTC, `D-008`). Zero cross-DB references and zero user PII (`F-023`). Managed via Alembic in `services/media-storage/alembic/versions/`.

### 4.1 `media_records`
Stores durable metadata for every uploaded or fetched media file.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `media_id` | `VARCHAR(48)` | `PRIMARY KEY` | Prefixed UUIDv7 (`med_<uuidv7>`, `D-008`) |
| `category` | `VARCHAR(64)` | `NOT NULL` | e.g., `user_voice_notes`, `generated_voice_replies`, `chart_images`, or config-added category |
| `status` | `VARCHAR(16)` | `NOT NULL` | `active`, `expired`, `deleted` |
| `file_type` | `VARCHAR(128)` | `NOT NULL` | MIME type (e.g., `audio/ogg`, `audio/mpeg`, `image/png`) |
| `size_bytes` | `BIGINT` | `NOT NULL, CHECK (size_bytes > 0)` | Exact byte size persisted |
| `sha256` | `CHAR(64)` | `NOT NULL` | Content integrity hash computed while streaming |
| `storage_backend` | `VARCHAR(32)` | `NOT NULL` | `local_volume` in v1 (`s3`, `r2`, `minio` future) |
| `storage_key` | `TEXT` | `NOT NULL, UNIQUE` | `<category>/<YYYY>/<MM>/<DD>/<media_id>.bin` |
| `source_mode` | `VARCHAR(16)` | `NOT NULL` | `direct_upload` or `source_url` |
| `ttl_seconds` | `INTEGER` | `NULLABLE, CHECK (ttl_seconds IS NULL OR ttl_seconds > 0)` | Resolved TTL (`NULL` = No Expiry) |
| `expires_at` | `TIMESTAMPTZ` | `NULLABLE` | `created_at + ttl_seconds` (`NULL` = No Expiry) |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | Creation UTC timestamp |
| `deleted_at` | `TIMESTAMPTZ` | `NULLABLE` | Set when `status` transitions to `expired` or `deleted` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | Last state update |

**Indexes:**
- `idx_media_records_cleanup` ON `(status, expires_at)` WHERE `status = 'active' AND expires_at IS NOT NULL` (fast daily cleanup scan).
- `idx_media_records_category_status` ON `(category, status)` (fast `/v1/admin/metrics` aggregation).

### 4.2 `temp_access_links`
Enforces **at most one active temporary link per `Media ID`** (`REQ-MEDIA-007`, `D-004`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `media_id` | `VARCHAR(48)` | `PRIMARY KEY REFERENCES media_records(media_id) ON DELETE CASCADE` | Guarantees 0..1 link row per `Media ID` |
| `token` | `VARCHAR(96)` | `NOT NULL, UNIQUE` | Cryptographically random 256-bit URL-safe token (`secrets.token_urlsafe(32)`) |
| `issued_at` | `TIMESTAMPTZ` | `NOT NULL` | When this active token was minted |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Current sliding expiry timestamp |
| `last_extended_at` | `TIMESTAMPTZ` | `NOT NULL` | Updated on repeat requests |
| `access_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Number of downloads served by this token |

**Indexes:**
- `uq_temp_access_links_token` UNIQUE ON `(token)` (fast O(1) download lookup).
- `idx_temp_access_links_expires_at` ON `(expires_at)` (fast active-link metrics & hygiene sweep).

### 4.3 `idempotency_records`
Ensures at-most-once mutation semantics (`D-006`, `D-008`) for `POST /v1/media` and `DELETE` operations.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `idempotency_key` | `VARCHAR(128)` | `PRIMARY KEY` | From `X-Idempotency-Key` header |
| `operation` | `VARCHAR(32)` | `NOT NULL` | `store_media`, `delete_media`, `batch_delete` |
| `request_hash` | `CHAR(64)` | `NOT NULL` | Hash of non-file parameters to detect conflicting key reuse |
| `http_status` | `INTEGER` | `NOT NULL` | Recorded HTTP status |
| `response_json` | `JSONB` | `NOT NULL` | Recorded `MediaEnvelope` payload |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | Pruned after 7 days by cleanup worker |

### 4.4 `cleanup_runs`
Durable job & audit log for the daily `02:00 IST` cleanup worker (`D-015`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `run_id` | `VARCHAR(48)` | `PRIMARY KEY` | `cln_<uuidv7>` |
| `scheduled_for` | `TIMESTAMPTZ` | `NOT NULL, UNIQUE` | Scheduled UTC timestamp (e.g., `YYYY-MM-DDT20:30:00Z` = `02:00 IST`) |
| `status` | `VARCHAR(16)` | `NOT NULL` | `pending`, `running`, `completed`, `failed` |
| `locked_until` | `TIMESTAMPTZ` | `NULLABLE` | Worker lease for restart recovery |
| `attempts` | `INTEGER` | `NOT NULL DEFAULT 0` | Retry counter |
| `files_deleted` | `INTEGER` | `NOT NULL DEFAULT 0` | Count of expired files removed in this run |
| `bytes_reclaimed` | `BIGINT` | `NOT NULL DEFAULT 0` | Bytes freed in this run |
| `error_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Storage errors encountered in this run |
| `started_at` | `TIMESTAMPTZ` | `NULLABLE` | Actual start |
| `finished_at` | `TIMESTAMPTZ` | `NULLABLE` | Completion timestamp |
| `last_error` | `TEXT` | `NULLABLE` | Sanitized error summary if failed |

### 4.5 `service_config`
Standard runtime configuration table (`D-009`, managed via `libs/shared/config_store.py`, 30s in-memory cache invalidated immediately on `PATCH /v1/admin/config`).

| Column | Type | Constraints |
| :--- | :--- | :--- |
| `key` | `VARCHAR(128)` | `PRIMARY KEY` |
| `value_json` | `JSONB` | `NOT NULL` |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` |
| `updated_by` | `VARCHAR(128)` | `NOT NULL` |

**Retention & Migrations:**
- `media_records` rows with `status IN ('expired', 'deleted')` are retained as lightweight tombstones (zero binary bytes on disk) so repeat lookups return `Expired / Deleted` accurately rather than `Not Found` (`REQ-MEDIA-009`, `REQ-MEDIA-016`, PRD §7 #4).
- Alembic migrations live in `services/media-storage/alembic/versions/` and run automatically on container startup.

---

## 5. API

Authoritative OpenAPI 3.1 contract: [docs/tech/contracts/api/media-storage.yaml](../contracts/api/media-storage.yaml).

**Common Headers:**
- Internal endpoints (`/v1/media...`, `/v1/internal/download/{token}`): `X-Internal-Api-Key`, `X-Caller-Service`, `X-Trace-Id`, optional `X-Turn-Id`, and mandatory `X-Idempotency-Key` on mutations (`POST /v1/media`, `DELETE /v1/media/{media_id}`, `POST /v1/media/batch-delete`).
- Admin endpoints (`/v1/admin/...`): `X-Admin-Api-Key`, `X-Operator-Id`, `X-Trace-Id`.
- Health endpoints (`/healthz`, `/readyz`): Unauthenticated.

**Uniform Response Envelope (`MediaEnvelope`):**
```json
{
  "schema_version": "1.0",
  "status": "Success",
  "data": {},
  "error": null,
  "trace_id": "trc_019..."
}
```

**Exact `MediaStatus` Vocabulary (`REQ-MEDIA-018`) & HTTP Mapping:**
| `MediaStatus` | HTTP Status | Meaning |
| :--- | :-: | :--- |
| `Success` | `200` | Operation succeeded |
| `Not Found` | `404` | `media_id` does not exist (or download token unknown) |
| `Expired / Deleted` | `410` (or `404` on `/v1/internal/download/{token}` per OpenAPI) | `media_id` expired via TTL or was deleted; or download link expired |
| `Invalid File / Limit Exceeded` | `400` / `409` / `422` | Empty/corrupt file (including magic-byte mismatch), unknown/disabled category, disallowed MIME type, invalid `ttl_seconds`, active size limit exceeded, blocked private/non-HTTPS `source_url`, or `409` idempotency `request_hash` mismatch |
| `Source Download Failed` | `502` | External `source_url` unreachable, 4xx/5xx, expired, or timed out (>30s) |
| `Service Disabled` | `503` | Global `maintenance_mode` enabled, or `writes_paused` enabled on store |
| `Storage Unavailable` | `503` | Underlying `StorageAdapter` unreachable, I/O error, or disk full |

### Endpoint Summary

#### 1. `POST /v1/media` — Store Media
- **Auth:** `InternalApiKey` + `X-Caller-Service` + `X-Idempotency-Key`.
- **Content-Type A (`multipart/form-data` — Direct Upload):**
  - `category` (required, string — validated against enabled categories in `service_config`; v1 defaults: `user_voice_notes`, `generated_voice_replies`, `chart_images`)
  - `file` (required, binary stream)
  - `file_type` (optional, MIME string; inferred from multipart `Content-Type` if omitted; defaults to `application/octet-stream` if both absent)
  - `ttl_seconds` (optional, positive integer; if omitted/null, uses category default TTL)
- **Content-Type B (`application/json` — External Source URL Fetch):**
  - `category` (required, string)
  - `source_url` (required, `https://` URI; private/loopback/link-local IPs blocked by default unless `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true`)
  - `source_auth_header` (optional, string — e.g., `Bearer <wa_token>`; **never logged or persisted**)
  - `file_type` (optional, MIME string; falls back to source HTTP `Content-Type`, then `application/octet-stream` if both absent)
  - `ttl_seconds` (optional, positive integer)
- **Response (`200` / `Success`):**
  ```json
  {
    "schema_version": "1.0",
    "status": "Success",
    "data": {
      "media_id": "med_019...",
      "category": "user_voice_notes",
      "file_type": "audio/ogg",
      "size_bytes": 48210,
      "created_at": "2026-12-24T10:00:00Z",
      "expires_at": "2027-01-23T10:00:00Z"
    },
    "error": null,
    "trace_id": "trc_019..."
  }
  ```
- **Errors:** `Invalid File / Limit Exceeded` (`400`/`422`, or `409` on idempotency `request_hash` mismatch), `Source Download Failed` (`502`), `Service Disabled` (`503`), `Storage Unavailable` (`503`).

#### 2. `POST /v1/media/{media_id}/temp-link` — Retrieve Temporary Access Link
- **Auth:** `InternalApiKey` + `X-Caller-Service`.
- **Response (`200` / `Success`):**
  ```json
  {
    "schema_version": "1.0",
    "status": "Success",
    "data": {
      "media_id": "med_019...",
      "download_url": "http://media-storage:8007/v1/internal/download/<token>",
      "expires_at": "2026-12-24T10:05:00Z",
      "file_type": "audio/ogg",
      "size_bytes": 48210
    },
    "error": null,
    "trace_id": "trc_019..."
  }
  ```
- **Errors:** `Not Found` (`404`), `Expired / Deleted` (`410`), `Service Disabled` (`503`), `Storage Unavailable` (`503`).

#### 3. `GET /v1/internal/download/{token}` — Download Raw Media Bytes
- **Auth:** `InternalApiKey` + `X-Caller-Service` (strictly internal; never routed publicly).
- **Response (`200`):** Streaming binary response (`StreamingResponse`) with headers `Content-Type: <file_type>`, `Content-Length: <size_bytes>`, `Cache-Control: no-store`.
- **Errors:** `404` (`MediaEnvelope` with `Expired / Deleted` or `Not Found` if token missing, expired, or underlying media deleted/expired), `503` (`Service Disabled` or `Storage Unavailable`).

#### 4. `GET /v1/media/{media_id}` — Check Media Info
- **Auth:** `InternalApiKey` + `X-Caller-Service`.
- **Behavior:** Lightweight metadata lookup; **never** issues or extends a temporary link (`REQ-MEDIA-011`).
- **Response (`200` / `Success`):**
  ```json
  {
    "schema_version": "1.0",
    "status": "Success",
    "data": {
      "media_id": "med_019...",
      "availability": "Active",
      "category": "chart_images",
      "file_type": "image/png",
      "size_bytes": 214500,
      "created_at": "2026-12-24T10:00:00Z",
      "expires_at": null
    },
    "error": null,
    "trace_id": "trc_019..."
  }
  ```
- **Errors:** `Not Found` (`404`), `Expired / Deleted` (`410`), `Service Disabled` (`503`).

#### 5. `DELETE /v1/media/{media_id}` — Delete Single Media
- **Auth:** `InternalApiKey` + `X-Caller-Service` + `X-Idempotency-Key`.
- **Response (`200` / `Success`):** `{ "media_id": "med_019...", "deleted": true, "link_invalidated": true }`.
- **Errors:** `Not Found` (`404`), `Service Disabled` (`503`), `Storage Unavailable` (`503`). (Deleting an already-deleted/expired record returns `Success` idempotently.)

#### 6. `POST /v1/media/batch-delete` — Batch Delete Media
- **Auth:** `InternalApiKey` + `X-Caller-Service` + `X-Idempotency-Key`.
- **Request:** `{ "media_ids": ["med_019...", "med_019..."] }` (`minItems: 1`, `maxItems: 100`).
- **Response (`200` / `Success`):** Per-ID status array: `{ "results": [{ "media_id": "...", "status": "Success" | "Not Found" | "Storage Unavailable" }] }`.
- **Errors:** `Invalid File / Limit Exceeded` (`422` if empty/exceeds batch max), `Service Disabled` (`503`).

#### 7. Admin & Health Endpoints
- `GET /v1/admin/config` (`AdminApiKey` + `X-Operator-Id`): Returns all current runtime config keys and category definitions.
- `PATCH /v1/admin/config` (`AdminApiKey` + `X-Operator-Id`): Validates and persists partial config updates to `service_config`, records `updated_by = X-Operator-Id`, and invalidates the 30s cache immediately.
- `GET /v1/admin/metrics` (`AdminApiKey` + `X-Operator-Id`): Returns `total_bytes`, `total_active_files`, `by_category` (`count`, `bytes`), `active_temp_links`, `disk_usage` (`total_bytes`, `used_bytes`, `free_bytes`, `used_pct`), `last_cleanup_run`, and `storage_error_count_24h` (process-local in-memory rolling 24h counter; resets on restart).
- `GET /healthz`: Returns `200 {"status": "ok"}`.
- `GET /readyz`: Verifies PostgreSQL connectivity (`SELECT 1`) and `StorageAdapter.check_health()` writability; returns `200` or `503`.

---

## 6. Logic

### 6.1 `StoreMediaUseCase` (`POST /v1/media`)
1. **Guard Check:** Read runtime config (`service_config` cache). If `maintenance_mode == true` or `writes_paused == true`, raise `ServiceDisabledError` (`503`, `Service Disabled`).
2. **Idempotency Check (`D-025`):** Open `uow`, query `idempotency_records` by `X-Idempotency-Key`. If found:
   - If `request_hash` differs from the current request's canonical parameter hash, return `409` with `MediaEnvelope(status="Invalid File / Limit Exceeded")`.
   - Else replay stored `MediaEnvelope` immediately (zero duplicate storage writes).
3. **Rule Validation (`domain/rules.py`):**
   - Validate `category` exists and is enabled in `categories` config.
   - Validate `ttl_seconds` (if provided, must be `> 0`); otherwise resolve default TTL from category config (`2592000` for voice categories, `None` for `chart_images`).
   - Resolve `file_type` from explicit parameter → multipart/HTTP `Content-Type` → default `"application/octet-stream"` if both are absent.
   - If `allowed_mime_types` is configured (non-empty) for the category, verify `file_type` matches; otherwise reject with `Invalid File / Limit Exceeded`.
   - In `source_url` mode, validate `https://` scheme and block private/loopback/link-local IPs (RFC1918, `127.0.0.0/8`, `169.254.0.0/16`, `::1`, `fc00::/7`, `fe80::/10`, including resolved IPs and redirect targets) unless `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true`; reject disallowed URLs with `400 Invalid File / Limit Exceeded`.
4. **Acquire Byte Stream:**
   - **Direct Upload:** `api/router.py` wraps FastAPI's `UploadFile` into a plain `AsyncIterator[bytes]` before calling `StoreMediaUseCase` (keeping `application/` 100% free of `fastapi` imports per `01-code-architecture.md` §3).
   - **Source URL:** Call `SourceFetcher.fetch(source_url, source_auth_header, timeout_seconds=config.source_fetch_timeout_sec, max_retries=config.source_fetch_max_retries)`. On timeout, connection failure, or non-2xx status, raise `SourceDownloadFailedError` (`502`, `Source Download Failed`).
5. **Stream Validation & Atomic Persist:**
   - Generate `media_id = new_id("med")` and `storage_key = build_storage_key(category, now_utc, media_id)`.
   - Wrap chunk iterator to:
     - Validate leading magic-byte header on chunk 1 for known MIME types (`image/png`: `\x89PNG\r\n\x1a\n`; `image/jpeg`: `\xff\xd8\xff`; `audio/ogg`: `OggS`; `audio/mpeg`: `ID3` or `\xff\xfb`/`\xff\xf3`/`\xff\xf2`; `audio/wav`: `RIFF....WAVE`; `application/pdf`: `%PDF-`). On mismatch, abort temp file and raise `InvalidFileError` (`400`, `Invalid File / Limit Exceeded`).
     - Compute `size_bytes`, `sha256`, and enforce `max_size_bytes` (when configured for the category; `None` in v1). If `max_size_bytes` is exceeded mid-stream, abort temp file and raise `InvalidFileError` (`400`, `Invalid File / Limit Exceeded`).
   - Write via `StorageAdapter.put_stream(storage_key, validated_chunks)`. If `size_bytes == 0`, delete temp artifact and raise `InvalidFileError` (`400`, `Invalid File / Limit Exceeded`). On I/O / `ENOSPC` error, emit `ops.alert.emitted` (`storage_write_failed`) and raise `StorageUnavailableError` (`503`, `Storage Unavailable`).
6. **Atomic DB Transaction & Concurrent Duplicate Recovery (`D-025`):**
   - Inside one `async with uow:` transaction: insert `media_records` (`status='active'`, `expires_at = created_at + ttl_seconds` if TTL set else `NULL`) and insert `idempotency_records`.
   - **On `UniqueViolation` on `idempotency_records(idempotency_key)`:** rollback transaction, delete the newly written orphan file (`await storage.delete(storage_key)`), read the winner's `idempotency_records` row, and either return `409` (`Invalid File / Limit Exceeded`) if `request_hash` mismatches or replay the winner's stored `MediaEnvelope`.
   - **Compensation:** If any other DB error occurs on commit, call `await storage.delete(storage_key)` before propagating error.
7. **Post-Write Capacity Check:** Inspect `StorageAdapter.check_health()`; if `used_pct >= capacity_warn_threshold_pct` (or critical), emit rate-limited `ops.alert.emitted` (`storage_capacity_warning` / `storage_capacity_critical`).

### 6.2 `IssueTempLinkUseCase` (`POST /v1/media/{media_id}/temp-link`)
1. **Guard Check:** If `maintenance_mode == true`, raise `ServiceDisabledError` (`503`).
2. **Transaction Boundary (`SELECT ... FOR UPDATE` on `media_records`):**
   - Lock `media_records` row for `media_id`.
   - If not found → raise `MediaNotFoundError` (`404`, `Not Found`).
   - If `status != 'active'` OR (`expires_at is not None` and `expires_at <= now_utc`) → raise `MediaExpiredOrDeletedError` (`410`, `Expired / Deleted`).
   - Query `temp_access_links` for `media_id`.
   - **Sliding Extension Rule (`domain/rules.py`, `REQ-MEDIA-007`):**
     - If an existing link row exists AND `link.expires_at > now_utc`:
       - Compute `candidate_expiry = now_utc + timedelta(seconds=config.temp_link_extend_sec)` (default `+180s`).
       - Set `link.expires_at = max(link.expires_at, candidate_expiry)` (never shortens an existing longer expiry).
       - Set `link.last_extended_at = now_utc`.
       - Reuse the exact same `link.token`.
     - Else (no link or link already expired):
       - Generate fresh `token = secrets.token_urlsafe(32)`.
       - Set `expires_at = now_utc + timedelta(seconds=config.temp_link_base_sec)` (default `+300s`).
       - Upsert `temp_access_links` row (`ON CONFLICT (media_id) DO UPDATE`).
   - Commit `uow`.
3. Return `download_url = f"{settings.internal_base_url}/v1/internal/download/{token}"`, `expires_at`, `file_type`, `size_bytes`.

### 6.3 `DownloadMediaUseCase` (`GET /v1/internal/download/{token}`)
1. If `maintenance_mode == true`, raise `ServiceDisabledError` (`503`).
2. Look up `temp_access_links` joined with `media_records` by `token`.
3. If missing → return `404` (`Not Found`).
4. If `link.expires_at <= now_utc` OR `media.status != 'active'` OR (`media.expires_at is not None` and `media.expires_at <= now_utc`) → return `404` (`Expired / Deleted`).
5. Increment `access_count` atomically and open `StorageAdapter.open_stream(media.storage_key)`. If underlying object is missing or storage errors, emit `ops.alert.emitted` (`storage_read_failed`) and return `503` (`Storage Unavailable`).
6. Stream bytes directly to caller without buffering entire file in RAM.

### 6.4 `GetMediaInfoUseCase` (`GET /v1/media/{media_id}`)
1. If `maintenance_mode == true`, raise `ServiceDisabledError` (`503`).
2. Read-only query on `media_records` (no lock, does **not** touch `temp_access_links`).
3. If missing → `404` (`Not Found`).
4. If `status != 'active'` OR (`expires_at is not None` and `expires_at <= now_utc`) → `410` (`Expired / Deleted`).
5. Return metadata (`availability="Active"`, `category`, `file_type`, `size_bytes`, `created_at`, `expires_at`).

### 6.5 `DeleteMediaUseCase` (`DELETE /v1/media/{media_id}` & `POST /v1/media/batch-delete`)
1. If `maintenance_mode == true`, raise `ServiceDisabledError` (`503`).
2. Check `idempotency_records` for `X-Idempotency-Key`; if found, return `409` (`Invalid File / Limit Exceeded`) on `request_hash` mismatch, else replay stored `MediaEnvelope`.
3. For `batch-delete`, deduplicate `media_ids` while preserving input order (max `100` unique/input items).
4. Process each `media_id` in its own short `UnitOfWork` transaction (so a single item's `Storage Unavailable` never rolls back earlier succeeded items in a batch):
   - Lock `media_records` (`SELECT ... FOR UPDATE`). If missing → `Not Found`.
   - If `media.status in ('deleted', 'expired')`: short-circuit and return `Success` without mutating `status` or `deleted_at` (preserving terminal state invariants).
   - Immediately delete any row in `temp_access_links` for `media_id` (`REQ-MEDIA-009`).
   - Call `await storage.delete(media.storage_key)`. If storage fails, rollback this item's tx (do **not** mark deleted), emit `ops.alert.emitted` (`storage_delete_failed`), and record `Storage Unavailable` for that ID.
   - Update `media_records`: `status = 'deleted'`, `deleted_at = now_utc`, `updated_at = now_utc`, and commit.
5. Persist `idempotency_records` only when no item returned `Storage Unavailable` (so callers can safely retry transient storage failures with the same key).

### 6.6 `CleanupExpiredUseCase` (Daily `02:00 IST` Worker, `D-015`)
1. **Schedule & Same-Day Catch-Up:** On startup and periodic poll, the worker computes today's `02:00 IST` (`20:30 UTC` previous day / `Asia/Kolkata`) slot. If `now_utc >= scheduled_for` and no `cleanup_runs` row exists for today's slot, it inserts a `pending` row (`ON CONFLICT (scheduled_for) DO NOTHING`) for immediate same-day catch-up.
2. **Claim & Lease:** Claims due rows where `(status = 'pending' AND scheduled_for <= now_utc) OR (status = 'running' AND locked_until <= now_utc)` AND `attempts < 3` via `SELECT ... FOR UPDATE SKIP LOCKED`, setting `status = 'running'`, `locked_until = now_utc + interval '15 minutes'`, `attempts = attempts + 1`, `started_at = coalesce(started_at, now_utc)`.
3. Processes expired active records in batches of 100 (`WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= now_utc`), extending `locked_until` per batch:
   - Deletes any active `temp_access_links` row.
   - Deletes binary object via `StorageAdapter.delete(storage_key)`.
   - Marks `media_records.status = 'expired'`, `deleted_at = now_utc`.
   - Tracks `files_deleted`, `bytes_reclaimed`, and `error_count`.
4. Prunes stale `temp_access_links` (`expires_at < now_utc - interval '24 hours'`) and expired `idempotency_records` (`created_at < now_utc - interval '7 days'`).
5. Updates `cleanup_runs` (`status = 'completed'`, `finished_at = now_utc`, `locked_until = NULL`). If an unhandled exception occurs, releases lease (marking `status = 'pending'` if `attempts < 3`, else `status = 'failed'`). If `error_count > 0` or run fails, emits `ops.alert.emitted` (`media_cleanup_error`).

---

## 7. State Machines

### 7.1 `MediaRecord.status`
```mermaid
stateDiagram-v2
    [*] --> active : Store Media succeeds
    active --> deleted : Delete Media (single or batch)
    active --> expired : Daily TTL cleanup worker (expires_at <= now)
    deleted --> [*]
    expired --> [*]
```
- **Invariant:** `deleted` and `expired` are terminal states. Neither can transition back to `active`, and both immediately invalidate any associated `temp_access_links` row.
- **Lazy Expiry Guard:** Even before the `02:00 IST` cleanup runs, any `active` record with `expires_at <= now_utc` is treated as `Expired / Deleted` by `IssueTempLink`, `DownloadMedia`, and `GetMediaInfo`.

### 7.2 `TempAccessLink` Lifecycle (0..1 per `MediaRecord`)
- **Absent / Expired** → (`POST /temp-link`) → **Active** (`expires_at = now + 5m`)
- **Active** → (`POST /temp-link` repeat) → **Active** (same `token`, `expires_at = max(existing, now + 3m)`)
- **Active** → (`now >= expires_at`) → **Expired** (download immediately returns `404 Expired / Deleted`)
- **Active** → (`Delete Media` or `CleanupExpired`) → **Invalidated (Deleted)**

---

## 8. Events Published and Consumed

- **Domain Events Consumed:** None.
- **Domain Events Published:** None.
- **Operational Alerts Published (`ops.alert.emitted` via `libs/shared/alerts.py`, `D-009`):**
  - `storage_capacity_warning` (`warning`, when volume usage ≥ `capacity_warn_threshold_pct`, rate-limited to 1/hour)
  - `storage_capacity_critical` (`critical`, when volume usage ≥ `capacity_critical_threshold_pct`, rate-limited to 1/hour)
  - `storage_write_failed` / `storage_read_failed` / `storage_delete_failed` (`error`)
  - `media_cleanup_error` (`error`, when daily cleanup encounters storage failures)
  - Delivery: Always logged synchronously via `StdoutJsonAlertSink`; best-effort async POST via `WebhookAlertSink` when `ALERT_WEBHOOK_URL` is configured.

---

## 9. Dependencies, Timeouts, Retries, and Fallbacks

| Dependency | Direction | Timeout | Retry Policy | Fallback / Failure Behavior |
| :--- | :--- | :-: | :--- | :--- |
| PostgreSQL (`db_media`) | Outbound | `5s` statement timeout | Pool reconnect (`pool_pre_ping=True`) | `/readyz` returns `503`; API returns `503 Storage Unavailable` |
| Local Docker Volume (`/data/media`) | Outbound | Local fs I/O | None | Emit `ops.alert.emitted`; return `503 Storage Unavailable` |
| External Source URLs (e.g., WhatsApp CDN) | Outbound (`httpx`) | **`30s` total budget** (`10s` connect, `20s` read; configurable) | Up to **2 retries** (`0.5s`, `1.5s` backoff) on `httpx.TransportError` or HTTP `502`/`503`/`504` only; **zero retries** on `4xx` | Abort temp file; return `502 Source Download Failed` (`REQ-MEDIA-019`) |
| `AlertSink` (`WebhookAlertSink`) | Outbound (optional) | `3s` | None (fire-and-forget) | `StdoutJsonAlertSink` always succeeds synchronously |

*`media-storage` has zero outbound dependencies on any other internal microservice.*

---

## 10. Security and Privacy

- **Internal-Only Network & Auth (`D-007`):**
  - All `/v1/media...` and `/v1/internal/download/{token}` routes require valid `X-Internal-Api-Key` and `X-Caller-Service` headers via `libs/shared/auth.py`.
  - `/v1/admin/...` routes require separate `X-Admin-Api-Key` and `X-Operator-Id` (audited in `service_config.updated_by` and `structlog`).
  - `media-storage` is never exposed on a public ingress; raw temporary links are strictly internal (`REQ-MEDIA-010`).
- **Zero User PII (`F-023`):** No `user_id`, phone number, name, transcript, or prompt text is ever accepted, stored, or logged.
- **Credential Hygiene:** `source_auth_header` passed in `POST /v1/media` (JSON mode) is held strictly in memory for the outbound `httpx` request and is **never** written to `db_media`, `idempotency_records`, or `structlog` output.
- **Path Traversal & SSRF Protection:**
  - `storage_key` is generated solely from validated category slugs and `med_<uuidv7>` IDs (never from caller-supplied filenames); `LocalVolumeStorageAdapter` verifies resolved paths remain strictly inside `MEDIA_STORAGE_ROOT`.
  - `source_url` must use `https://` scheme and resolve strictly to public IP addresses (private RFC1918, loopback `127.0.0.0/8`/`::1`, link-local `169.254.0.0/16`/`fe80::/10`, and ULA `fc00::/7` IPs are blocked on both initial host and redirect targets) unless `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true` (local dev/tests only); redirects are capped (`max_redirects=3`).
- **Token Entropy:** Temporary download tokens use 256-bit cryptographically secure randomness (`secrets.token_urlsafe(32)`).

---

## 11. Performance Targets, Caching, and Observability

- **Performance Targets (v1 local Docker scale: ~10 users, 2–3 concurrent chats):**
  - `POST /v1/media/{id}/temp-link` & `GET /v1/media/{id}`: p95 `< 30 ms`.
  - `POST /v1/media` (direct upload ≤ 5 MB): p95 `< 150 ms`.
  - `POST /v1/media` (external source URL): bounded by `30s` total fetch timeout (`REQ-MEDIA-019`).
  - Streaming I/O (`64 KB` chunks) on both upload and download to keep service RSS low regardless of file size.
- **Caching:**
  - `service_config` cached in memory for `30s` via `libs/shared/config_store.py`, invalidated immediately on `PATCH /v1/admin/config` (`D-009`).
  - Zero binary file caching in RAM.
- **Observability (`D-010`):**
  - `structlog` JSON logs to `stdout` with `service="media-storage"`, `trace_id`, `turn_id`, `caller_service`, `media_id`, `category`, `status`, `size_bytes`, `latency_ms`.
  - `GET /healthz`, `GET /readyz`, and `GET /v1/admin/metrics` exposing total volume, active file counts per category, active temporary link count, disk capacity %, last cleanup stats, and `storage_error_count_24h` (process-local in-memory rolling 24h counter) (`REQ-MEDIA-020`).

---

## 12. Configuration and Environment Variables

### 12.1 Environment Variables (`.env`)
| Variable | Default | Required | Description |
| :--- | :--- | :-: | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@postgres:5432/db_media` | Yes | Async Postgres DSN for `db_media` |
| `MEDIA_STORAGE_BACKEND` | `local_volume` | No | Active `StorageAdapter` (`local_volume` in v1; `fake` for tests) |
| `MEDIA_STORAGE_ROOT` | `/data/media` | No | Mounted Docker volume path for `LocalVolumeStorageAdapter` |
| `MEDIA_INTERNAL_BASE_URL` | `http://media-storage:8007` | No | Base URL prefix used when formatting internal temporary download links |
| `MEDIA_ALLOW_PRIVATE_SOURCE_URLS` | `false` | No | When `false` (default), `source_url` requires `https://` and blocks private/loopback/link-local IPs (`D-025`) |
| `INTERNAL_API_KEY` | — | Yes | Shared internal service-to-service API key (`D-007`) |
| `ADMIN_API_KEY` | — | Yes | Admin API key for `/v1/admin/...` (`D-007`) |
| `ALERT_WEBHOOK_URL` | *(unset)* | No | Optional webhook target for `WebhookAlertSink` (`D-009`) |
| `LOG_LEVEL` | `INFO` | No | `structlog` log level |

### 12.2 Runtime `service_config` Keys (Seeded Safe Defaults, `REQ-MEDIA-023`)
| Key | v1 Default | Description |
| :--- | :--- | :--- |
| `maintenance_mode` | `false` | When `true`, all media operations return `503 Service Disabled` |
| `writes_paused` | `false` | When `true`, `POST /v1/media` returns `503 Service Disabled`; reads/deletes continue |
| `temp_link_base_sec` | `300` | Base temporary link validity (5 minutes) |
| `temp_link_extend_sec` | `180` | Sliding extension window on repeat requests (+3 minutes) |
| `source_fetch_timeout_sec` | `30` | Total timeout budget for external `source_url` downloads |
| `source_fetch_max_retries` | `2` | Max transient network/5xx retries within timeout budget |
| `cleanup_schedule_ist` | `"02:00"` | Daily cleanup wall-clock time in `Asia/Kolkata` (`D-015`) |
| `capacity_warn_threshold_pct` | `80` | Disk usage % triggering `warning` alert |
| `capacity_critical_threshold_pct` | `90` | Disk usage % triggering `critical` alert |
| `categories` | `{"user_voice_notes": {"enabled": true, "ttl_seconds": 2592000, "max_size_bytes": null, "allowed_mime_types": []}, "generated_voice_replies": {"enabled": true, "ttl_seconds": 2592000, "max_size_bytes": null, "allowed_mime_types": []}, "chart_images": {"enabled": true, "ttl_seconds": null, "max_size_bytes": null, "allowed_mime_types": []}}` | Per-category enablement, default TTL (`30d` voice, `No Expiry` charts), optional size cap (unlimited in v1), and optional MIME allowlist |

---

## 13. Acceptance Tests (Given / When / Then)

- **AT-MEDIA-001 (`REQ-MEDIA-001`, `REQ-MEDIA-002`, `REQ-MEDIA-005`, `REQ-MEDIA-013`, `REQ-MEDIA-015`):**
  - *Given* `media-storage` is running with `LocalVolumeStorageAdapter` and default config,
  - *When* `astrology-kundli` calls `POST /v1/media` (multipart) with a non-empty PNG and `category="chart_images"`,
  - *Then* the file is written atomically under `/data/media/chart_images/<YYYY>/<MM>/<DD>/med_*.bin`, the response returns `200` with `status="Success"`, a `med_*` ID, `size_bytes > 0`, and `expires_at = null`.

- **AT-MEDIA-002 (`REQ-MEDIA-002`, `REQ-MEDIA-003`, `REQ-MEDIA-014`):**
  - *Given* an external source server serving a 10 KB OGG audio file requiring `Authorization: Bearer secret`,
  - *When* `messaging-gateway` calls `POST /v1/media` (JSON) with `source_url`, `source_auth_header="Bearer secret"`, and `category="user_voice_notes"`,
  - *Then* `media-storage` downloads and stores the file, returns `status="Success"` with `expires_at ≈ created_at + 30 days`, and `source_auth_header` does not appear in DB records or logs.

- **AT-MEDIA-003 (`REQ-MEDIA-004`, `REQ-MEDIA-017`, `REQ-MEDIA-018`):**
  - *Given* a 0-byte file upload (or a file exceeding a newly configured `max_size_bytes` via `PATCH /v1/admin/config`),
  - *When* a caller invokes `POST /v1/media`,
  - *Then* the service rejects it with `status="Invalid File / Limit Exceeded"` and leaves zero orphan files on disk or rows in `db_media`.

- **AT-MEDIA-004 (`REQ-MEDIA-006`, `REQ-MEDIA-007`, `REQ-MEDIA-010`):**
  - *Given* an active `med_1` stored at `T = 0:00`,
  - *When* Service A requests `POST /v1/media/med_1/temp-link` at `T = 0:00` and Service B requests it at `T = 4:00`,
  - *Then* Service A receives Link X expiring at `T = 5:00`, and Service B receives the **exact same Link X** with `expires_at` extended to `T = 7:00`.

- **AT-MEDIA-005 (`REQ-MEDIA-007` — No Accidental Shortening):**
  - *Given* Service A obtained Link X at `T = 0:00` expiring at `T = 5:00`,
  - *When* Service B requests `POST /v1/media/med_1/temp-link` at `T = 0:10`,
  - *Then* Service B receives the same Link X and `expires_at` **remains `T = 5:00`** (not shortened to `T = 3:10`).

- **AT-MEDIA-006 (`REQ-MEDIA-008`, `REQ-MEDIA-010`):**
  - *Given* Link X expired at `T = 5:00`,
  - *When* a caller requests `GET /v1/internal/download/<token>` at `T = 5:01`,
  - *Then* the download is rejected with `404` (`status="Expired / Deleted"`); a subsequent `POST /v1/media/med_1/temp-link` issues a fresh token valid for 5 minutes; and any request without `X-Internal-Api-Key` returns `401`/`403`.

- **AT-MEDIA-007 (`REQ-MEDIA-011`):**
  - *Given* an active `med_1` with no active temporary link,
  - *When* a caller calls `GET /v1/media/med_1`,
  - *Then* it returns `status="Success"` with `availability="Active"`, category, file type, size, and expiry, and `temp_access_links` remains empty.

- **AT-MEDIA-008 (`REQ-MEDIA-009`, `REQ-MEDIA-012`):**
  - *Given* an active `med_1` with an active Link X,
  - *When* a caller calls `DELETE /v1/media/med_1` (or includes `med_1` in `POST /v1/media/batch-delete`),
  - *Then* the binary file is removed from storage, Link X immediately returns `404` (`Expired / Deleted`), and `GET /v1/media/med_1` returns `Expired / Deleted`.

- **AT-MEDIA-009 (`REQ-MEDIA-016`):**
  - *Given* a `user_voice_notes` record whose `expires_at` is in the past and a `chart_images` record with `expires_at = null`,
  - *When* the daily `02:00 IST` cleanup worker runs,
  - *Then* the expired voice note is deleted from `/data/media`, marked `expired` in `db_media`, and recorded in `cleanup_runs`, while the chart image remains `active` and downloadable.

- **AT-MEDIA-010 (`REQ-MEDIA-019`, `REQ-MEDIA-018`):**
  - *Given* an external `source_url` that returns `410 Gone` or hangs past `source_fetch_timeout_sec` (30s),
  - *When* `messaging-gateway` calls `POST /v1/media`,
  - *Then* `media-storage` returns `502` with `status="Source Download Failed"` and saves no record.

- **AT-MEDIA-011 (`REQ-MEDIA-020`, `REQ-MEDIA-021`, `REQ-MEDIA-022`, `REQ-MEDIA-023`):**
  - *Given* an operator updates `writes_paused=true` via `PATCH /v1/admin/config`,
  - *When* a caller calls `POST /v1/media`,
  - *Then* it returns `503` with `status="Service Disabled"`, while `GET /v1/media/{id}` and `GET /v1/admin/metrics` continue succeeding; and when `StorageAdapter` simulates disk-full/I/O failure, `POST /v1/media` returns `503` (`Storage Unavailable`) and emits `ops.alert.emitted` to `AlertSink`.

- **AT-MEDIA-012 (`REQ-MEDIA-013`, `REQ-MEDIA-017` — Config Extensibility):**
  - *Given* an operator adds a new category `paid_reports` (`ttl_seconds: null`, `allowed_mime_types: ["application/pdf"]`) via `PATCH /v1/admin/config`,
  - *When* a caller stores a PDF with `category="paid_reports"`,
  - *Then* `POST /v1/media` succeeds with zero code changes or service restart.

---

## 14. Open Questions

*(None — Status: READY.)*
