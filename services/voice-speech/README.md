# `voice-speech` Service

Provider-agnostic Speech-to-Text (STT) and Text-to-Speech (TTS) microservice (`:8002`, `db_voice`) for Shubhmanglam v1. Callers exchange audio strictly via opaque `Media ID`s (`med_*`) backed by `media-storage`; raw audio bytes never cross the caller API boundary.

## Scope (Phase P5 — Tasks `2.3a` & `2.3b`; `2.3c` Pending)

Implemented in `2.3a`–`2.3b`:
- Alembic schema (`db_voice`): `persona_profiles`, `stt_transcript_cache`, `stt_dedup_leases`, `daily_voice_counters`, `voice_usage_logs`, `voice_provider_health`, `service_config` (plus `uq_persona_single_default` partial unique index and secondary indexes).
- Startup idempotent seeding of `service_config` defaults and default `pandit_ji_v1` persona (`0.85×` pace).
- `POST /v1/stt`: runtime language validation, `stt_transcript_cache` deduplication (30-day TTL), Postgres `stt_dedup_leases` serialization for concurrent misses, `media-storage` temp-link fetch + streaming download capped at `stt_max_file_bytes + 1`, in-memory `ffprobe` duration probing (`FfmpegAudioProcessor`, with packet-level fallback for non-seekable OGG/Opus stdin streams), transcript normalization & `Needs Clarification` quality guard, `3,000`-char limit (never cached on overflow), retry loop across registered STT providers (`navana_stt`, `bolna_stt`, `local_stt`), atomic single-UoW persist (cache + `daily_voice_counters` + privacy-safe `voice_usage_logs` with `vlg_*` IDs).
- `POST /v1/tts`: kill-switch check, `4,000` standard / `12,000` extended char cap (never truncated), active `PersonaProfile` loading (default `pandit_ji_v1`), deterministic non-spoken cleanup (`domain/script_prep.py`), Hinglish→Devanagari rewrite via `llm` `POST /v1/generate` (`task_type="script_rewrite"`, `<=1,200`-char chunks, max 3 concurrent, `HttpLlmClient`), meaning-preservation checks (`domain/meaning_guard.py`: exact digits, negations, uncertainty, `protected_terms`, `?`) with 1 retry + sentence-split fallback and clean `503` failure on LLM exhaustion, verbalization & persona pronunciation substitutions, pause segmentation (`1.3s` / `1.0s` / `0.8s` / `0.65s` / `0.28s`), TTS synthesis (`navana_tts`, `bolna_tts`, `local_tts`) with `ffmpeg` pause stitching to mono OGG/Opus (`audio/ogg; codecs=opus`), `media-storage` multipart upload (`category="generated_voice_replies"`, `tts-upload:<uuidv7>` idempotency key), and `daily_voice_counters` + privacy-safe `voice_usage_logs` persistence.
- `HttpMediaStorageClient` (temp-link, streaming byte download, and multipart `POST /v1/media` upload; temp-link URLs/tokens redacted from logs) and `HttpLlmClient` (`POST /v1/generate`, `custom_time_limit_sec <= 45`).
- `ProviderRegistry` with `real` / `fake` mode switching per vendor (`navana_mode`, `bolna_mode`, `local_voice_mode`) for both STT and TTS.

Deferred to `2.3c`:
- Full 180s multi-provider TTS failover with `voice_provider_health` circuit-breaker persistence.
- Daily STT minute cap and TTS char cap / 30% Paid-Priority Reserve enforcement (`429 Budget Exceeded`).
- `/v1/admin/config`, `/v1/admin/personas`, `/v1/admin/metrics` endpoints.
- `02:30 IST` cleanup `worker/` loop, `Dockerfile`, and `docker-compose.yml` wiring.

## Endpoints

Internal `/v1/...` routes require `X-Internal-Api-Key` (`401` on missing/invalid key) and `X-Caller-Service` (`403` on missing caller). `X-Trace-Id` is optional and echoed on envelopes (a `trc_*` ID is minted if omitted).

| Method & Path | Auth | Input / Notes |
| :--- | :--- | :--- |
| `POST /v1/stt` | Internal | `application/json` (`audio_media_id`, optional `language_hint`, `turn_id`, `part_index`). Returns `ApiResponse[SttData]` (`transcript`, `detected_language`, `audio_duration_sec`, `from_cache`, echoed `turn_id`, `part_index`). |
| `POST /v1/tts` | Internal | `application/json` (`text`, `language="hinglish"`, optional `persona_profile_id`, `priority="free"\|"paid"`, `extended_mode=false`, `include_final_script=false`, `protected_terms=[]`, optional `turn_id`, `part_index`). Returns `ApiResponse[TtsData]` (`audio_media_id`, `audio_duration_sec`, optional `final_spoken_script`, echoed `turn_id`, `part_index`). No raw audio bytes in response. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_voice` (`200 {"status": "ready"}` / `503 {"status": "unavailable"}`). |

`VoiceStatus` vocabulary (`envelope.status`): `Success` (`200`), `Needs Clarification` (`200`), `Invalid Input / Limit Exceeded` (`422`), `Budget Exceeded` (`429`, enforced in `2.3c`), `Service Disabled` (`503`), `Provider Failed / Retry Exhausted` (`503`).

## Environment Variables

| Variable | Default | Notes |
| :--- | :--- | :--- |
| `SERVICE_NAME` | `voice-speech` | Structured log `service` field and outbound `X-Caller-Service` header |
| `PORT` | `8002` | HTTP listen port |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice` | Async Postgres DSN for `db_voice` (host default per `D-028`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (`shared.auth` reads `os.environ["INTERNAL_API_KEY"]` for inbound auth; `VoiceSpeechSettings` uses it for outbound `media-storage` and `llm` calls) |
| `ADMIN_API_KEY` | `""` | Reserved for `/v1/admin/*` (`2.3c`) |
| `MEDIA_STORAGE_BASE_URL` | `http://media-storage:8007` | Internal `media-storage` base URL |
| `LLM_BASE_URL` | `http://llm:8003` | Internal `llm` base URL for `script_rewrite` (run `llm` with `LLM_PROVIDER_MODE=fake` for local/automated testing) |
| `ALERT_WEBHOOK_URL` | `""` | Optional webhook target for `WebhookAlertSink` (`StdoutJsonAlertSink` is always enabled) |
| `NAVANA_MODE` | `real` | `real` or `fake` (applies to both `navana_stt` and `navana_tts`) |
| `NAVANA_BASE_URL` | `https://api.navana.ai` | Navana STT/TTS base URL |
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

> Note: `.env.example` currently contains a generic `VOICE_PROVIDER_MODE` placeholder; this service reads `NAVANA_MODE`, `BOLNA_MODE`, and `LOCAL_VOICE_MODE`.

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

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice \
MEDIA_STORAGE_BASE_URL=http://localhost:8007 \
LLM_BASE_URL=http://localhost:8003 \
NAVANA_MODE=fake \
BOLNA_MODE=fake \
LOCAL_VOICE_MODE=fake \
  uv run uvicorn --factory voice_speech.main:create_app --host 0.0.0.0 --port 8002
```

## Test & Lint

```bash
# DB-free unit, contract, ffprobe audio-probe, and ffmpeg pause-stitching tests
uv run pytest \
  services/voice-speech/tests/unit \
  services/voice-speech/tests/contract \
  services/voice-speech/tests/integration/test_audio_probe_integration.py \
  services/voice-speech/tests/integration/test_tts_integration.py::test_2_3b_15_ffmpeg_concat_with_pauses_produces_mono_ogg_opus -v

# Coverage check (>=80% on domain/ and application/)
uv run pytest \
  services/voice-speech/tests/unit \
  services/voice-speech/tests/contract \
  --cov=voice_speech.domain \
  --cov=voice_speech.application \
  --cov-fail-under=80

# Postgres & cross-service integration tests (requires Postgres 18 on POSTGRES_PORT, default 5433)
uv run pytest \
  services/voice-speech/tests/integration/test_postgres_stt_integration.py \
  services/voice-speech/tests/integration/test_media_storage_stt_integration.py \
  services/voice-speech/tests/integration/test_tts_integration.py -k "not 2_3b_15" -v

# Ruff lint/format, mypy --strict, and import-linter
uv run ruff check services/voice-speech
uv run ruff format --check services/voice-speech
uv run mypy services/voice-speech/src services/voice-speech/tests
uv run lint-imports
```
