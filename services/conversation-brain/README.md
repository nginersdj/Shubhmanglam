# `conversation-brain` Service

Channel-neutral central conversation orchestrator and sole user-facing speaker (`:8004`, `db_brain`) for Shubhmanglam v1 (`REQ-CONV-001`, `D-001`, `D-003`, `D-013`). Owns canonical `user_id` (`usr_*`) mapping, consent/opt-out/abuse state, user preferences, birth profiles, conversation state, per-user turn queue, long-term memory, chat history, shadow logs, hold-settlement outbox, and 30-minute self-harm care check-ins.

## Scope

### Implemented (`3.1a` — Phase P6 Part 1)
- **Alembic schema (`db_brain`, `0001_initial_brain_schema.py`):** creates all 14 tables upfront (`user_accounts`, `birth_profiles`, `conversation_states`, `turn_queue_items`, `user_long_term_memories`, `chat_messages`, `compacted_summaries`, `shadow_trial_logs`, `crisis_checkin_jobs`, `delayed_flow_jobs`, `processed_events`, `hold_settlement_outbox`, `notified_released_holds`, `service_config`), unique constraints (`uq_user_accounts_channel_user`, `uq_hold_settlement_outbox_idem`), FK `ON DELETE CASCADE` to `user_accounts`, and partial indexes on active queues/jobs. The 4 columns holding 5-char-prefix UUIDv7s (`cmsg_`, `csum_`, `djob_`, 41 chars) use `VARCHAR(48)`.
- **Pure deterministic Crisis Gate (`domain/crisis_gate.py`):** zero-LLM, zero-I/O regex/keyword classifier with Unicode NFC, zero-width stripping, spaced-letter collapse, and leetspeak normalization covering English, Hinglish, and Devanagari self-harm (`14416`) and domestic violence (`112`/`181`) triggers using runtime `crisis_helplines` defaults.
- **Turn ingress & pre-queue bypass (`application/receive_turn_use_case.py`, `api/router.py`):**
  - Deduplicates by `turn_id` PK (`200 Duplicate Turn`, `disposition="deduplicated"`).
  - Lazily provisions `user_accounts` (`usr_*`), `conversation_states`, and `user_long_term_memories`.
  - Runs the pre-queue Crisis Gate overriding `is_opted_out`, `abuse_paused`, `is_underage_blocked`, and `consent_status` (`D-018`): enqueues `hold_settlement_outbox(action="release", idempotency_key="release:crisis:<turn_id>", reason="safety_turn")`, clears `active_hold_id`, sets `suppress_delivery=True`, inserts `turn_queue_items(status="crisis_bypassed")`, schedules a 30m `crisis_checkin_jobs` row for `self_harm`, logs inbound/outbound `chat_messages`, commits, sends helpline text via `messaging-gateway` (0 credits), and emits a `critical` alert.
  - On normal turns: inserts `turn_queue_items(status="queued")`, cancels pending `delayed_flow_jobs`, and sends at most one 5m rate-limited wait notice when `active_turn_id` is set with `active_turn_is_paid=True`.
- **In-process background workers (`worker/runner.py`, `worker/tasks.py`):** started on lifespan when `ENABLE_WORKERS=true` (`BrainSettings.enable_workers` currently defaults to `False`):
  - **Turn queue (`1s` poll, `120s` lease, max `3` attempts):** `SELECT ... FOR UPDATE OF cs, t SKIP LOCKED` serializing at most one active turn per user while allowing different users concurrently, with stale-lease recovery and terminal error alerting (`ProcessTurnUseCase`).
  - **Hold-settlement outbox (`5s` poll, `60s` lease, max `20` attempts):** retries `commit`/`release` calls to `orders-payments` with exponential backoff (`5s * 2^(attempts-1)`, capped at `300s`); HTTP `404`/`400` (and other non-429 `4xx`) transitions immediately to `dead_letter` with a `critical` alert (`HoldSettlementOutboxUseCase`).
  - **30m crisis check-in (`30s` poll, `60s` lease):** skips opted-out or unreachable users (`skipped_unreachable`), checks `messaging-gateway` reachability, and sends a warm care check-in message (0 credits) (`CrisisCheckInUseCase`).
- **HTTP clients & fakes (`adapters/clients/`):** `HttpMessagingGatewayClient`, `HttpOrdersClient`, and deterministic fakes (`Fake*`, `InMemoryBrainUnitOfWork`, `InMemoryConfigRepository`).
- **Probes, logging & architecture gates:** `/healthz`, `/readyz` (`SELECT 1` on `db_brain`), `structlog` JSON logs omitting raw phone numbers and message text at `INFO`, and `import-linter` contracts protecting `conversation_brain.domain` and `conversation_brain.application`.

### Deferred to Subsequent Tasks
- **Task `3.1b`:** Priority gates (2-strike abuse, opt-out/auto-resume, reply-mode, sexual advances, hard refusals), consent & age guards, `/v1/admin/*` endpoints.
- **Tasks `3.2a`–`3.2c`:** Birth collection, family profiles, language switching, chart reuse, compaction, probing, reading/hold orchestrator, TTS split/fallback, paywall/UTR, `/v1/callbacks/*`, `delayed_flow_jobs` worker execution.
- **Task `3.3`:** Legacy, Conversational v2, and Agent Trial/Shadow flows, plus `docker-compose.yml` service entry.

## Endpoints

- **Internal** `/v1/...` routes require `X-Internal-Api-Key` (`401` if missing/invalid) and `X-Caller-Service` (`403` if missing/blank). Keys are read directly from `os.environ` by `shared.auth`.
- `X-Trace-Id` is optional (overrides `signal.trace_id` when present). Request/response DTOs use `ConfigDict(extra="ignore")` and the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`).

| Method & Path | Auth | Request / Notes |
| :--- | :--- | :--- |
| `POST /v1/turns` | Internal | `SignalEnvelope` (`TurnReceivedSignal`). Returns `200` with `status: "Success" \| "Duplicate Turn"` and `data: {turn_id, disposition: "queued" \| "crisis_bypassed" \| "deduplicated"}`. Returns `401`/`403` on auth failure and `422` (without raw input PII) on invalid payload. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_brain` (`200 {"status": "ready"}` or `503 {"status": "unavailable"}`). |

## Environment Variables

| Variable | Default (`BrainSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain` | Async Postgres DSN for `db_brain` (also read by `alembic/env.py`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `ADMIN_API_KEY` | `""` | Reserved for `/v1/admin/*` endpoints (Task `3.1b`) |
| `MESSAGING_GATEWAY_URL` | `http://messaging-gateway:8001` | Base URL for `HttpMessagingGatewayClient` |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Base URL for future `voice-speech` TTS client |
| `LLM_SERVICE_URL` | `http://llm:8003` | Base URL for future `llm` client |
| `ASTROLOGY_KUNDLI_URL` | `http://astrology-kundli:8005` | Base URL for future `astrology-kundli` client |
| `ORDERS_PAYMENTS_URL` | `http://orders-payments:8006` | Base URL for `HttpOrdersClient` |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Base URL for future `media-storage` client |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Configured on `BrainSettings` |
| `ENABLE_WORKERS` | `false` | Set `ENABLE_WORKERS=true` when running the service so background loops start on boot |
| `BRAIN_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for integration tests (default creates/drops an isolated `db_brain_test_*` DB; refuses live `db_brain` unless `ALLOW_LIVE_DB_BRAIN_TESTS=1`) |

Runtime configuration defaults live in `settings.py` (`DEFAULT_RUNTIME_CONFIG`) and are seeded idempotently into `service_config` on startup via `RuntimeConfigStore` (30s in-memory cache).

## Migrate

Requires PostgreSQL 18 with `db_brain` created (e.g., `docker compose up -d postgres`).

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
  uv run --directory services/conversation-brain alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run (Local `uvicorn` & Docker Image)

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
ENABLE_WORKERS=true \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
MESSAGING_GATEWAY_URL=http://localhost:8001 \
ORDERS_PAYMENTS_URL=http://localhost:8006 \
  uv run uvicorn --factory conversation_brain.main:create_app --host 0.0.0.0 --port 8004
```

`services/conversation-brain/Dockerfile` runs `alembic upgrade head` before starting `uvicorn` on port `8004` (pass `-e ENABLE_WORKERS=true` when running the container directly until `docker-compose.yml` is wired in Task `3.3`).

## Test & Lint

Run from the monorepo root:

```bash
# Unit & contract tests with >=80% coverage gate on domain/ and application/
uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v \
  --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80

# Postgres 18 integration tests (requires Postgres 18 on port 5433; uses isolated db_brain_test_* DB)
uv run pytest services/conversation-brain/tests/integration -v

# Ruff lint/format, mypy --strict, and import-linter boundary checks
make lint
```
