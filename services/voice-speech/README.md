# `voice-speech` Service

Provider-agnostic Speech-to-Text (STT) and Text-to-Speech (TTS) microservice (`:8002`, `db_voice`) for Shubhmanglam v1. Callers exchange audio strictly via opaque `Media ID`s (`med_*`) backed by `media-storage`; raw audio bytes never cross the caller API boundary.

## Scope (Phase P5 — Task 2.3a; `2.3b` & `2.3c` Pending)

Implemented in `2.3a`:
- Alembic schema (`db_voice`): `persona_profiles`, `stt_transcript_cache`, `stt_dedup_leases`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config` (plus `uq_persona_single_default` partial unique index and secondary indexes).
- Startup idempotent seeding of `service_config` defaults and default `pandit_ji_v1` persona (`0.85×` pace).
- `POST /v1/stt`: runtime language validation, `stt_transcript_cache` deduplication (30-day TTL), Postgres `stt_dedup_leases` serialization for concurrent misses, `media-storage` temp-link fetch + streaming download capped at `stt_max_file_bytes + 1`, in-memory `ffprobe` duration probing (`FfmpegAudioProcessor`, with packet-level fallback for non-seekable OGG/Opus stdin streams), transcript normalization & `Needs Clarification` quality guard, `3,000`-char limit (never cached on overflow), retry loop across registered STT providers (`navana_stt`, `bolna_stt`, `local_stt`), atomic single-UoW persist (cache + `daily_voice_counters` + privacy-safe `voice_usage_logs` with `vlg_*` IDs).
- `HttpMediaStorageClient` (10s temp-link timeout, 30s streaming download timeout, 1 immediate retry on transient network/5xx, temp-link URLs/tokens redacted from logs).
- `ProviderRegistry` with `real` / `fake` mode switching per provider (`navana_mode`, `bolna_mode`, `local_voice_mode`).

Deferred to `2.3b` / `2.3c`:
- `2.3b`: `POST /v1/tts`, script preparation, Hinglish→Devanagari rewrite (`llm`), `meaning_guard`, pause stitching (`concat_with_pauses`), TTS provider adapters.
- `2.3c`: Full 180s multi-provider failover with `voice_provider_health` circuit-breaker persistence, daily STT/TTS budget cap enforcement (`429 Budget Exceeded`), `/v1/admin/*` endpoints, `worker/` cleanup loop, `Dockerfile`, and `docker-compose.yml` wiring.

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). `X-Trace-Id` is optional and echoed on envelopes (a `trc_*` ID is minted if omitted).

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/stt` | Internal | `application/json` (`audio_media_id`, optional `language_hint`, `turn_id`, `part_index`). Returns `ApiResponse[SttData]` with `transcript`, `detected_language`, `audio_duration_sec`, `from_cache`, echoed `turn_id`, `part_index`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_voice` (`200 {"status": "ready"}` / `503 {"status": "unavailable"}`). |

`VoiceStatus` vocabulary (`envelope.status`): `Success` (`200`), `Needs Clarification` (`200`), `Invalid Input / Limit Exceeded` (`422`), `Budget Exceeded` (`429`, enforced in `2.3c`), `Service Disabled` (`503`), `Provider Failed / Retry Exhausted` (`503`).

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `SERVICE_NAME` | `voice-speech` | Structured log `service` field and outbound `X-Caller-Service` header |
| `PORT` | `8002` | HTTP listen port |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice` | Async Postgres DSN for `db_voice` (host default per `D-028`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (`shared.auth` reads `os.environ["INTERNAL_API_KEY"]` for inbound auth; `VoiceSpeechSettings` uses it for outbound `media-storage` calls) |
| `ADMIN_API_KEY` | `""` | Reserved for `/v1/admin/*` (`2.3c`) |
| `MEDIA_STORAGE_BASE_URL` | `http://media-storage:8007` | Internal `media-storage` base URL |
| `LLM_BASE_URL` | `http://llm:8003` | Internal `llm` base URL (used in `2.3b`) |
| `ALERT_WEBHOOK_URL` | `""` | Optional webhook target for `WebhookAlertSink` (`StdoutJsonAlertSink` is always enabled) |
| `NAVANA_MODE` | `real` | `real` or `fake` |
| `NAVANA_BASE_URL` | `https://api.navana.ai` | Navana STT/TTS base URL |
| `NAVANA_API_KEY` | `""` | Navana vendor API key |
| `BOLNA_MODE` | `real` | `real` or `fake` |
| `BOLNA_BASE_URL` | `https://api.bolna.ai` | Bolna STT/TTS base URL |
| `BOLNA_API_KEY` | `""` | Bolna vendor API key |
| `LOCAL_VOICE_MODE` | `fake` | `real` or `fake` for local/self-hosted STT adapter |
| `LOCAL_VOICE_BASE_URL` | `""` | Local/self-hosted STT server URL |
| `VOICE_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for Postgres integration tests (defaults to `POSTGRES_*` on `localhost:5433`) |

> Note: `.env.example` currently contains a generic `VOICE_PROVIDER_MODE` placeholder; this service reads `NAVANA_MODE`, `BOLNA_MODE`, and `LOCAL_VOICE_MODE`.

## Prerequisites

- Python `3.13.x` and `uv`
- `ffmpeg` and `ffprobe` on `PATH`
- PostgreSQL 18 with `db_voice` created

## Migrate

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice \
  uv run --directory services/voice-speech alembic upgrade head

# Check current migration head (DB-free)
uv run --directory services/voice-speech alembic heads
```

## Run

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice \
MEDIA_STORAGE_BASE_URL=http://localhost:8007 \
NAVANA_MODE=fake \
BOLNA_MODE=fake \
LOCAL_VOICE_MODE=fake \
  uv run uvicorn --factory voice_speech.main:create_app --host 0.0.0.0 --port 8002
```

## Test & Lint

```bash
# DB-free unit, contract, and ffprobe audio-probe tests
uv run pytest \
  services/voice-speech/tests/unit \
  services/voice-speech/tests/contract \
  services/voice-speech/tests/integration/test_audio_probe_integration.py -v

# Coverage check (>=80% on domain/ and application/)
uv run pytest \
  services/voice-speech/tests/unit \
  services/voice-speech/tests/contract \
  --cov=voice_speech.domain \
  --cov=voice_speech.application \
  --cov-fail-under=80

# Postgres & cross-service media-storage integration tests (requires Postgres 18 on POSTGRES_PORT, default 5433)
uv run pytest \
  services/voice-speech/tests/integration/test_postgres_stt_integration.py \
  services/voice-speech/tests/integration/test_media_storage_stt_integration.py -v

# Ruff lint/format, mypy --strict, and import-linter
uv run ruff check services/voice-speech
uv run ruff format --check services/voice-speech
uv run mypy services/voice-speech/src
uv run lint-imports
```
