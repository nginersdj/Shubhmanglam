# Phase P1 — `media-storage` Service

## Scope
- Complete `services/media-storage/` (`:8007`, `db_media`): Alembic migrations, `LocalVolumeStorageAdapter` (atomic writes under `/data/media`), `HttpxSourceFetcher` (30s timeout + SSRF guard + magic-byte validation), Store/Info/Delete/Batch-Delete APIs, sliding temp links (5m base / +3m extension) & internal download, `/v1/admin/*`, daily `02:00 IST` TTL cleanup worker, `Dockerfile` & Docker Compose wiring.

## Out of Scope
- S3/R2/MinIO adapter implementation (interface only in v1), end-user link exposure, audio/image transcoding.

## Tasks (in order)
1. **1.1a** — `media-storage` Schema, Local Volume Adapter & Store/Info/Delete APIs
2. **1.1b** — `media-storage` Sliding Temp Links, Internal Download & Admin Controls
3. **1.2** — `media-storage` Daily Cleanup Worker & Integration Tests

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`).
- **Produced:** `docs/tech/contracts/api/media-storage.yaml` (`/v1/media`, `/v1/media/{id}`, `/v1/media/batch-delete`, `/v1/media/{id}/temp-link`, `/v1/internal/download/{token}`, `/v1/admin/*`, `/healthz`, `/readyz`).

## Test Strategy
- **Unit:** Domain TTL/extension/validation rules, magic-byte & SSRF checks, idempotency conflict handling.
- **Contract:** OpenAPI response/error envelope checks for all 7 `MediaStatus` codes (`AT-MEDIA-001`–`AT-MEDIA-012`).
- **Integration:** Real Postgres (`db_media`) + local temp volume proving zero orphan files on disk after rejection, deletion, and daily cleanup (`AT-MEDIA-009`).
- **Human:** None.

## Integration Points with Earlier Phases
- Uses `P0` Postgres `db_media`, `/data/media` volume, and `libs/shared/` auth/config/alert/envelope utilities.

## Done Criteria
- `1.1a`, `1.1b`, `1.2` committed and `done`.
- `AT-MEDIA-001` through `AT-MEDIA-012` passing with ≥80% domain/application coverage and zero orphan files.
- `media-storage` container boots healthy in Docker Compose (`/healthz`, `/readyz`).
