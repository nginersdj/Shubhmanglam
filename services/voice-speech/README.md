# `voice-speech` Service

Provider-agnostic Speech-to-Text (STT) and Text-to-Speech (TTS) microservice (`:8002`, `db_voice`) for Shubhmanglam v1. Callers exchange audio strictly via opaque `Media ID`s (`med_*`) backed by `media-storage`; raw audio bytes never cross the caller API boundary.

## Scope (Phase P5 — Tasks `2.3a`, `2.3b`, `2.3c`)

- Alembic schema (`db_voice`, `0001_initial_voice_schema`): `persona_profiles`, `stt_transcript_cache`, `stt_dedup_leases`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config` (plus `uq_persona_single_default` partial unique index and secondary indexes).
- Startup idempotent seeding of `service_config` defaults and default `pandit_ji_v1` persona (`0.85×` pace).
- `POST /v1/stt`: kill-switch check, runtime language validation, `stt_transcript_cache` deduplication (30-day TTL), Postgres `stt_dedup_leases` serialization for concurrent misses, daily STT minute budget enforcement (`429 Budget Exceeded`, cache hits excluded), `media-storage` temp-link fetch + streaming download capped at `stt_max_file_bytes + 1`, in-memory `ffprobe` duration probing (`FfmpegAudioProcessor`), transcript normalization & `Needs Clarification` quality guard, `3,000`-char limit (never cached on overflow), 180s failover loop with circuit-breaker health tracking and exponential backoff (`1s → 2s → 4s → 8s` cap), pinned `Asia/Kolkata` date accounting, failed-attempt cost persistence on retry exhaustion, and atomic single-UoW persist (cache + `daily_voice_counters` + privacy-safe `voice_usage_logs` with `vlg_*` IDs).
- `POST /v1/tts`: kill-switch check, `4,000` standard / `12,000` extended char cap (never truncated), active `PersonaProfile` loading (default `pandit_ji_v1`), pinned `Asia/Kolkata` date upfront char reservation (`SELECT ... FOR UPDATE`) enforcing `tts_daily_char_cap` and `tts_paid_reserve_pct` (`429 Budget Exceeded`, guaranteed refund on pre-commit failure, final delta reconciliation on commit), deterministic non-spoken cleanup (`domain/script_prep.py`), Hinglish→Devanagari rewrite via `llm` `POST /v1/generate` (`task_type="script_rewrite"`, `<=1,200`-char chunks, max 3 concurrent, `HttpLlmClient`), meaning-preservation checks (`domain/meaning_guard.py`) with 1 retry + sentence-split fallback and clean `503` failure on exhaustion, verbalization & persona pronunciation substitutions, pause segmentation (`1.3s` / `1.0s` / `0.8s` / `0.65s` / `0.28s`), 180s failover loop per segment with circuit-breaker health tracking, `ffmpeg` pause stitching to mono OGG/Opus (`audio/ogg; codecs=opus`), `media-storage` multipart upload (`category="generated_voice_replies"`, `tts-upload:<uuidv7>` idempotency key with 1 transient retry), and usage/cost persistence.
- Admin APIs (`/v1/admin/config`, `/v1/admin/personas`, `/v1/admin/metrics`) with immediate 30s `RuntimeConfigStore` cache invalidation, atomic `is_default` persona switching, and `bypassed_providers` sync.
- Daily `02:30 IST` background cleanup loop (`DailyCleanupRunner` / `worker/tasks.py`) deleting expired `stt_transcript_cache` rows (`expires_at <= now()`), `voice_usage_logs` older than `90` days, and `daily_voice_counters` older than `365` days.
- `HttpMediaStorageClient` (temp-link, streaming download, multipart upload; temp-link URLs/tokens redacted from logs), `HttpLlmClient`, and `ProviderRegistry` with per-vendor `real` / `fake` mode switching (`NAVANA_MODE`, `BOLNA_MODE`, `LOCAL_VOICE_MODE`).
- `services/voice-speech/Dockerfile` (Python 3.13 + `uv` + `ffmpeg`/`ffprobe`) and root `docker-compose.yml` service (`voice-speech` on `127.0.0.1:${VOICE_SPEECH_PORT:-8002}:8002`).

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). Admin `/v1/admin/*` routes use `shared.auth.verify_admin_api_key`, which requires `X-Admin-Api-Key` (`401`) and `X-Operator-Id` (`403`). `X-Trace-Id` is optional and echoed on envelopes (a `trc_*` ID is minted if omitted).

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/stt` | Internal | `application/json` (`audio_media_id`, optional `language_hint`, `turn_id`, `part_index`). Returns `ApiResponse[SttData]` (`transcript`, `detected_language`, `audio_duration_sec`, `from_cache`, echoed `turn_id`, `part_index`). |
| `POST /v1/tts` | Internal | `application/json` (`text`, `language="hinglish"`, optional `persona_profile_id`, `priority="free"\|"paid"`, `extended_mode=false`, `include_final_script=false`, `protected_terms=[]`, optional `turn_id`, `part_index`). Returns `ApiResponse[TtsData]` (`audio_media_id`, `audio_duration_sec`, optional `final_spoken_script`, echoed `turn_id`, `part_index`). No raw audio bytes in response. |
| `GET /v1/admin/config` | Admin | Returns non-secret active runtime config (`service_config` merged over defaults). |
| `PATCH /v1/admin/config` | Admin | Validated `VoiceConfigPatch` (`extra="forbid"`); persists changes, syncs `bypassed_providers` in `voice_provider_health`, and invalidates the 30s config cache immediately. |
| `GET /v1/admin/personas` | Admin | Lists all `persona_profiles`. |
| `PUT /v1/admin/personas` | Admin | Upserts `PersonaProfileInput` (`speaking_pace` in `[0.5, 2.0]`); switches `is_default` atomically when `is_default=true`. |
| `GET /v1/admin/metrics` | Admin | Returns today's (`Asia/Kolkata`) `stt_seconds_used`/`remaining`, `tts_chars_used_total`/`paid`/`free`, `tts_free_remaining`, `tts_total_remaining`, `estimated_cost_usd_micros`, `stt_cache_hit_rate`, and `provider_health`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_voice` (`200 {"status": "ready"}` / `503 {"status": "unavailable"}`). |

`VoiceStatus` vocabulary (`envelope.status`): `Success` (`200`), `Needs Clarification` (`200`), `Invalid Input / Limit Exceeded` (`422`), `Budget Exceeded` (`429`), `Service Disabled` (`503`), `Provider Failed / Retry Exhausted` (`503`).

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `SERVICE_NAME` | `voice-speech` | Structured log `service` field and outbound `X-Caller-Service` header |
| `PORT` | `8002` | Reserved in `VoiceSpeechSettings` (`Dockerfile` passes `--port 8002` to `uvicorn`) |
| `VOICE_SPEECH_PORT` | `8002` | Docker Compose only: host port bound on `127.0.0.1` forwarding to container port `8002` |
| `POSTGRES_USER` | `postgres` | Docker Compose / integration tests Postgres user |
| `POSTGRES_PASSWORD` | `postgres` | Docker Compose / integration tests Postgres password |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice` | Async Postgres DSN for `db_voice` (host default per `D-028`) |
| `INTERNAL_API_KEY` | `""` (`change-me-internal-api-key` in Compose) | Shared internal API key (`shared.auth` reads `os.environ["INTERNAL_API_KEY"]`; settings uses it for outbound `media-storage` and `llm` calls) |
| `ADMIN_API_KEY` | `""` (`change-me-admin-api-key` in Compose) | Admin API key for `/v1/admin/*` (`shared.auth` reads `os.environ["ADMIN_API_KEY"]`) |
| `MEDIA_STORAGE_BASE_URL` | `http://media-storage:8007` | Internal `media-storage` base URL |
| `LLM_BASE_URL` | `http://llm:8003` | Internal `llm` base URL for `script_rewrite` (run `llm` with `LLM_PROVIDER_MODE=fake` for local/automated testing) |
| `ALERT_WEBHOOK_URL` | `""` | Optional webhook target for `WebhookAlertSink` (`StdoutJsonAlertSink` is always enabled) |
| `NAVANA_MODE` | `real` | `real` or `fake` (applies to both `navana_stt` and `navana_tts`) |
| `NAVANA_STT_BASE_URL` | `https://stt.navana.ai` | Navana STT base URL (read by `ProviderRegistry.from_settings`) |
| `NAVANA_TTS_BASE_URL` | `https://tts.navana.ai` | Navana TTS base URL (read by `ProviderRegistry.from_settings`) |
| `NAVANA_STT_MODEL` | `hi-banking-v2-8khz` | Navana STT model identifier |
| `NAVANA_API_KEY` | `""` | Navana vendor API key |
| `BOLNA_MODE` | `real` | `real` or `fake` (applies to both `bolna_stt` and `bolna_tts`) |
| `BOLNA_BASE_URL` | `https://api.bolna.ai` | Bolna STT/TTS base URL |
| `BOLNA_API_KEY` | `""` | Bolna vendor API key |
| `LOCAL_VOICE_MODE` | `fake` | `real` or `fake` for local/self-hosted STT and TTS adapters |
| `LOCAL_VOICE_BASE_URL` | `""` | Local/self-hosted STT/TTS server URL |
| `VOICE_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for `db_voice` integration tests (defaults to `POSTGRES_*` on `localhost:5433`) |
| `MEDIA_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for cross-service `media-storage` integration tests (`2.3b#16`) |
| `LLM_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for cross-service `llm` integration tests (`2.3b#17`) |
| `LLM_KEY_ENCRYPTION_KEY` | *(test fallback)* | Fernet key used by the embedded `llm` app in `2.3b#17` |

## Prerequisites

- Python `3.13.x` and `uv`
- `ffmpeg` and `ffprobe` on `PATH`
- PostgreSQL 18 with `db_voice` (plus `db_media` and `db_llm` for cross-service integration tests)

## Migrate

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice \
  uv run --directory services/voice-speech alembic upgrade head

# Check current migration head (DB-free)
uv run --directory services/voice-speech alembic heads
```

## Run

### Local (`uvicorn`)

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice \
MEDIA_STORAGE_BASE_URL=http://localhost:8007 \
LLM_BASE_URL=http://localhost:8003 \
NAVANA_MODE=fake \
BOLNA_MODE=fake \
LOCAL_VOICE_MODE=fake \
  uv run uvicorn --factory voice_speech.main:create_app --host 0.0.0.0 --port 8002
```

### Docker Compose

Builds `services/voice-speech/Dockerfile` (with `ffmpeg`/`ffprobe`), runs `alembic upgrade head` on startup, waits for healthy `postgres`, `media-storage`, and `llm`, and binds `127.0.0.1:${VOICE_SPEECH_PORT:-8002}:8002`:

```bash
docker compose up -d --build postgres media-storage llm voice-speech
docker compose ps voice-speech
curl -sf http://localhost:8002/healthz
curl -sf http://localhost:8002/readyz
docker compose exec voice-speech ffprobe -version
docker compose logs --tail=50 voice-speech
```

## Test & Lint

```bash
# DB-free unit, contract, ffprobe audio-probe, and ffmpeg pause-stitching tests
uv run pytest \
  services/voice-speech/tests/unit \
  services/voice-speech/tests/contract \
  services/voice-speech/tests/integration/test_audio_probe_integration.py \
  services/voice-speech/tests/integration/test_tts_integration.py::test_2_3b_15_ffmpeg_concat_with_pauses_produces_mono_ogg_opus -v

# Coverage gate (>=80% on domain/ and application/)
uv run pytest \
  services/voice-speech/tests/unit \
  services/voice-speech/tests/contract \
  --cov=voice_speech.domain \
  --cov=voice_speech.application \
  --cov-fail-under=80

# Postgres & cross-service integration tests (requires Postgres 18 on POSTGRES_PORT, default 5433)
uv run pytest \
  services/voice-speech/tests/integration/test_postgres_stt_integration.py \
  services/voice-speech/tests/integration/test_budgets_admin_cleanup_integration.py \
  services/voice-speech/tests/integration/test_media_storage_stt_integration.py \
  services/voice-speech/tests/integration/test_tts_integration.py -k "not 2_3b_15" -v

# Ruff lint/format, mypy --strict, and import-linter
uv run ruff check services/voice-speech
uv run ruff format --check services/voice-speech
uv run mypy services/voice-speech/src services/voice-speech/tests
uv run lint-imports
```
