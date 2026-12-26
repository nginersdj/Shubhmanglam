# Implementation Plan — Task 2.3a (`voice-speech` Schema, Provider Registry, Audio Probe & STT Core)

**Phase:** P5 (`voice-speech` Service)
**Task:** `2.3a` — `voice-speech Schema, Provider Registry, Audio Probe & STT Core`
**Contracts:** [voice-speech.yaml](../../../../tech/contracts/api/voice-speech.yaml), [media-storage.yaml](../../../../tech/contracts/api/media-storage.yaml), [ownership.md](../../../../tech/contracts/ownership.md)

---

## 1. Files to Create / Change (by Layer)

### Workspace & Shared Wiring
- `pyproject.toml`: add `voice-speech` to `[dependency-groups] dev` and `[tool.uv.sources]`, add `services/voice-speech/src` to `[tool.mypy] mypy_path`, add `voice_speech` to `[tool.importlinter] root_packages` with domain-purity and application-boundary contracts.
- `uv.lock`: updated by `uv sync` when adding workspace member `services/voice-speech` (covered by `D-041`).
- `libs/shared/`: `"vlg_"` is already present in `ALLOWED_PREFIXES` via `D-041` merged from `main` — do not edit `libs/shared/`.

### Service Root & Migrations (`services/voice-speech/`)
- `services/voice-speech/pyproject.toml`: package `voice-speech` (`voice_speech`), dependencies (`fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `httpx`, `sqlalchemy[asyncio]`, `asyncpg`, `alembic`, `shared`).
- `services/voice-speech/alembic.ini`, `services/voice-speech/alembic/env.py`, `services/voice-speech/alembic/versions/0001_initial_voice_schema.py`: creates all 7 `db_voice` tables (`persona_profiles`, `stt_transcript_cache`, `stt_dedup_leases`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config`) plus partial unique index `uq_persona_single_default` and secondary indexes (`idx_stt_cache_expires_at`, `idx_voice_usage_created_op`, `idx_voice_usage_trace`).
- `services/voice-speech/src/voice_speech/__init__.py`
- `services/voice-speech/src/voice_speech/settings.py`: `VoiceSettings(BaseSettings)` for `SERVICE_NAME`, `PORT` (`8002`), `DATABASE_URL`, `INTERNAL_API_KEY`, `ADMIN_API_KEY`, `MEDIA_STORAGE_BASE_URL`, `LLM_BASE_URL`, `ALERT_WEBHOOK_URL`, `NAVANA_MODE`/`BASE_URL`/`API_KEY`, `BOLNA_MODE`/`BASE_URL`/`API_KEY`, `LOCAL_VOICE_MODE`/`BASE_URL`.
- `services/voice-speech/src/voice_speech/bootstrap.py`: composition root wiring async SQLAlchemy engine/sessionmaker, `RuntimeConfigStore` (with all §12.2 safe defaults), `AlertSink`, `HttpMediaStorageClient`, `FfmpegAudioProcessor`, `ProviderRegistry`, `SystemClock`, `SqlAlchemyVoiceUnitOfWork`, and `TranscribeVoiceUseCase`, plus idempotent startup seed (`pandit_ji_v1` default persona + `service_config`).
- `services/voice-speech/src/voice_speech/main.py`: FastAPI app factory, lifespan (runs startup seed, closes HTTP client & DB engine on shutdown), registers `shared.errors.register_exception_handlers` + `RequestValidationError` override with `VoiceStatus.INVALID_INPUT` (`"Invalid Input / Limit Exceeded"`), trace/turn logging middleware, mounts `health_router` and `router`.

### `domain/` (Pure Python — zero I/O, zero FastAPI/SQLAlchemy/httpx)
- `src/voice_speech/domain/state_machine.py`: `VoiceStatus` 6-value enum, `ProviderHealthState` enum (`healthy`, `unhealthy`, `manually_bypassed`), allowed transition helpers.
- `src/voice_speech/domain/entities.py`: pure dataclasses (`PersonaProfile`, `SttCacheEntry`, `DailyVoiceCounter`, `VoiceUsageLog`, `VoiceProviderHealth`, `ProviderSttOutput`, `ProviderTtsOutput`, `DEFAULT_PANDIT_JI_PERSONA`, `DEFAULT_VOICE_CONFIG`).
- `src/voice_speech/domain/transcript_rules.py`: whitespace normalization, `<2`-char / empty / pure-noise / hallucinated-repetition detection → `Needs Clarification`, and `>3,000`-char limit validation.
- `src/voice_speech/domain/errors.py`: `DomainError` subclasses mapping to exact `VoiceStatus` & HTTP status (`422 Invalid Input / Limit Exceeded`, `429 Budget Exceeded`, `503 Service Disabled`, `503 Provider Failed / Retry Exhausted`).

### `ports/` (Protocols only)
- `src/voice_speech/ports/clock.py`: `Clock` protocol (`now_utc()`, `today_ist()`, `monotonic()`).
- `src/voice_speech/ports/providers.py`: `SttProvider`, `TtsProvider`, `AudioProcessor` protocols.
- `src/voice_speech/ports/clients.py`: `MediaStorageClient` protocol (`get_temp_link`, `download_bytes`, `store_media`, `MediaTempLink`, `MediaClientError`), `LlmClient` protocol stub for `2.3b`.
- `src/voice_speech/ports/repositories.py`: `PersonaRepository`, `SttCacheRepository`, `SttDedupLeaseRepository`, `DailyCounterRepository`, `UsageLogRepository`, `ProviderHealthRepository`, `VoiceUnitOfWork` protocols.

### `application/` (Use Cases — zero FastAPI/SQLAlchemy/httpx)
- `src/voice_speech/application/dto.py`: `TranscribeVoiceCommand`, `TranscribeVoiceResult`.
- `src/voice_speech/application/provider_registry.py`: extensible `ProviderRegistry` registering/resolving `SttProvider` & `TtsProvider` adapters by `provider_id` (`D-016`).
- `src/voice_speech/application/transcribe_voice_use_case.py`: implements `voice-speech.md` §6.1 core flow:
  - Pin `ist_date = clock.today_ist()`, validate `audio_media_id` and `language_hint` against `supported_languages`.
  - Check `stt_transcript_cache` (`expires_at > now()`); on hit, record `voice_usage_logs` (`from_cache=True`, `cost=0`) and return immediately without touching providers or `daily_voice_counters`.
  - On miss, acquire `stt_dedup_leases` (`200s` TTL); if held, poll `stt_transcript_cache` + lease expiry every `500ms` (configurable for fast tests) until cached or expired; release lease in `finally`.
  - Fetch temp link from `MediaStorageClient` (`file_type` fallback `application/octet-stream`), map `media-storage` errors (`Not Found`/`Expired / Deleted` → `422`, `Service Disabled` → `503` + alert, `Storage Unavailable`/network → `503` + alert), download into memory with `stt_max_file_bytes + 1` guard, clear `audio_bytes` in `finally`.
  - Check 0-byte (`Needs Clarification`), `> stt_max_file_bytes` (`422`), `probe_duration_sec` `None` or `> stt_max_duration_sec` (`422`).
  - Invoke configured primary STT provider (`noise_filter=True`) — full 180s multi-provider failover/cooldown & kill-switch/budget enforcement are completed in `2.3c` (with clean hooks/config reads already in place).
  - Run `transcript_rules` (`Needs Clarification` vs `>3,000` chars `422` without caching vs `Success`).
  - Single-UoW atomic commit: upsert `stt_transcript_cache` (`ON CONFLICT DO NOTHING`, 30d TTL), increment `daily_voice_counters`, insert `voice_usage_logs` (`vlg_*`, zero PII).

### `adapters/` (Concrete Infrastructure)
- `src/voice_speech/adapters/clock.py`: `SystemClock` (`UTC` + `ZoneInfo("Asia/Kolkata")` + `time.monotonic`).
- `src/voice_speech/adapters/db/models.py`: SQLAlchemy 2.1 ORM models for all 7 `db_voice` tables.
- `src/voice_speech/adapters/db/repositories.py`: async Postgres repos including atomic `stt_dedup_leases` acquire/release (`INSERT ... ON CONFLICT DO UPDATE ... WHERE expires_at <= now()`), `stt_transcript_cache` `ON CONFLICT DO NOTHING`, and atomic `daily_voice_counters` upsert/increment.
- `src/voice_speech/adapters/db/uow.py`: `SqlAlchemyVoiceUnitOfWork`.
- `src/voice_speech/adapters/clients/media_storage_client.py`: `HttpMediaStorageClient` (`SharedHttpClient` + streaming download guard `max_bytes + 1`, 10s temp-link timeout, 30s download timeout, 1 immediate retry on transient network/5xx, never logs temp URL/token).
- `src/voice_speech/adapters/providers/audio_processor.py`: `FfmpegAudioProcessor` implementing `probe_duration_sec` via `ffprobe` (`asyncio`/subprocess stdin pipe, returns `float | None`, never writes raw audio to disk).
- `src/voice_speech/adapters/providers/navana_stt.py`, `bolna_stt.py`, `local_stt.py`: real HTTP STT adapters behind `SttProvider`.
- `src/voice_speech/adapters/providers/fake_stt.py`: deterministic fake STT adapter for `pytest` and `*_MODE=fake`.

### `api/` (Controller Layer — HTTP validation, auth, envelope only)
- `src/voice_speech/api/schemas.py`: Pydantic v2 DTOs (`ConfigDict(extra="ignore")`) for `SttRequest`, `SttData`.
- `src/voice_speech/api/health_router.py`: `GET /healthz` (`200`), `GET /readyz` (`SELECT 1` on `db_voice`, `200`/`503`).
- `src/voice_speech/api/router.py`: `POST /v1/stt` (`verify_internal_api_key`, calls `TranscribeVoiceUseCase`, returns `ApiResponse[SttData]`).

---

## 2. Contracts, Tables & Migrations Involved
- **Contracts:** `docs/tech/contracts/api/voice-speech.yaml` (`POST /v1/stt`, `/healthz`, `/readyz`, `SttEnvelope`, `VoiceStatus`), `docs/tech/contracts/api/media-storage.yaml` (`POST /v1/media/{id}/temp-link`, `GET /v1/internal/download/{token}`).
- **Tables (`db_voice`):** `persona_profiles`, `stt_transcript_cache`, `stt_dedup_leases`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config`.
- **Migration:** `services/voice-speech/alembic/versions/0001_initial_voice_schema.py` (single initial migration for the full `db_voice` schema so `2.3b` and `2.3c` need no extra schema migrations).

---

## 3. Order of Work
1. Update workspace wiring (`pyproject.toml`, `libs/shared/src/shared/ids.py`, `services/voice-speech/pyproject.toml`, `uv sync`).
2. Implement `domain/` (`state_machine`, `entities`, `transcript_rules`, `errors`) and `ports/` (`clock`, `providers`, `clients`, `repositories`).
3. Implement `adapters/db/` (`models`, `repositories`, `uow`) and Alembic `0001_initial_voice_schema.py`.
4. Implement `adapters/clients/media_storage_client.py`, `adapters/providers/` (`audio_processor.py`, `navana_stt.py`, `bolna_stt.py`, `local_stt.py`, `fake_stt.py`), and `application/provider_registry.py`.
5. Implement `application/transcribe_voice_use_case.py`, `api/` (`schemas`, `health_router`, `router`), `settings.py`, `bootstrap.py`, `main.py`.
6. Run `make lint` (`ruff`, `mypy --strict`, `import-linter`) and test loop via `test-runner`.

---

## 4. Resolved Questions
- **Q1 (`vlg_` ID Prefix & Workspace `uv.lock` Scope):** Resolved via **Option A (`D-041`)**, already applied on `main` and merged into this worktree (`vlg_` is already in `libs/shared/src/shared/ids.py` and `uv.lock` is in `2.3a.folders`). Do not edit `libs/shared/`, `DECISIONS.md`, or `dag.json`.

---

## 5. Deliberately Not Done in `2.3a`
- `POST /v1/tts`, `script_prep.py`, `meaning_guard.py`, `HttpLlmClient`, TTS pause stitching (`concat_with_pauses`), and TTS provider adapters (`2.3b`).
- Full 180s multi-provider failover/cooldown loop, daily STT/TTS budget cap enforcement (429), independent kill-switch toggle enforcement (503), `/v1/admin/*` endpoints, `worker/` 02:30 IST cleanup loop, `Dockerfile`, and `docker-compose.yml` wiring (`2.3c`).
