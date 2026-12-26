# `conversation-brain` Service

Channel-neutral central conversation orchestrator and sole user-facing speaker (`:8004`, `db_brain`) for Shubhmanglam v1 (`REQ-CONV-001`, `D-001`, `D-003`, `D-013`). Owns canonical `user_id` (`usr_*`) mapping, consent/opt-out/abuse state, user preferences, birth profiles, conversation state, per-user turn queue, long-term memory, chat history, compacted summaries, shadow logs, hold-settlement outbox, and 30-minute self-harm care check-ins.

## Scope

### Implemented (`3.1a` + `3.1b` — Phase P6; `3.2a` — Phase P7)
- **Alembic schema (`db_brain`, `0001_initial_brain_schema.py`):** creates all 14 tables upfront (`user_accounts`, `birth_profiles`, `conversation_states`, `turn_queue_items`, `user_long_term_memories`, `chat_messages`, `compacted_summaries`, `shadow_trial_logs`, `crisis_checkin_jobs`, `delayed_flow_jobs`, `processed_events`, `hold_settlement_outbox`, `notified_released_holds`, `service_config`), unique constraints (`uq_user_accounts_channel_user`, `uq_hold_settlement_outbox_idem`), FK `ON DELETE CASCADE` to `user_accounts`, and partial indexes on active queues/jobs. The 4 columns holding 5-char-prefix UUIDv7s (`cmsg_`, `csum_`, `djob_`, 41 chars) use `VARCHAR(48)`.
- **Pure deterministic Crisis Gate (`domain/crisis_gate.py`):** zero-LLM, zero-I/O regex/keyword classifier with Unicode NFC, zero-width stripping, spaced-letter collapse, and leetspeak normalization covering English, Hinglish, and Devanagari self-harm (`14416`) and domestic violence (`112`/`181`) triggers using runtime `crisis_helplines` defaults.
- **Turn ingress & pre-queue bypass (`application/receive_turn_use_case.py`, `api/router.py`):**
  - Deduplicates by `turn_id` PK (`200 Duplicate Turn`, `disposition="deduplicated"`).
  - Lazily provisions `user_accounts` (`usr_*`), `conversation_states`, and `user_long_term_memories`.
  - Runs the pre-queue Crisis Gate overriding `is_opted_out`, `abuse_paused`, `is_underage_blocked`, and `consent_status` (`D-018`): enqueues `hold_settlement_outbox(action="release", idempotency_key="release:crisis:<turn_id>", reason="safety_turn")`, clears `active_hold_id`, sets `suppress_delivery=True`, inserts `turn_queue_items(status="crisis_bypassed")`, schedules a 30m `crisis_checkin_jobs` row for `self_harm`, logs inbound/outbound `chat_messages`, commits, sends helpline text via `messaging-gateway` (0 credits), and emits a `critical` alert.
  - On normal turns: inserts `turn_queue_items(status="queued")`, cancels pending `delayed_flow_jobs`, and sends at most one 5m rate-limited wait notice when `active_turn_id` is set with `active_turn_is_paid=True`.
- **Priority gates, consent & age-guard rules (`domain/priority_gates.py`, `domain/birth_rules.py`, `application/process_turn_use_case.py`):**
  - Strict §6.2 gate order: `abuse_paused` silent drop → polite human-help request (6h alert cooldown, no pause) → opt-out keywords & same-turn auto-resume → reply-mode commands (`text`/`voice`/`both`) → 2-strike abuse within 24h (no auto-decay on normal turns) → sexual advances → hard refusals (death prediction, pre-natal sex determination, black magic, gambling/crypto tips, medical advice, credential requests) → explicit consent gate (holds `held_first_message` without overwrite, replays on accept, re-prompts after decline) → underage block guard.
  - Pure `resolve_effective_flow` (`user.flow_override > tester_flow_overrides[tester_group] > default_flow`, `D-025`) and `domain/birth_rules.py` age-guard/child-safe topic helpers.
- **Birth collection, family profiles & post-confirm edits (`domain/birth_rules.py`, `application/birth_collection_service.py`):**
  - Extracts birth details from free text or WhatsApp in-chat interactive forms (`flow_response`), applies the 5 configurable uncertainty rules (`service_config.birth_uncertainty_defaults`: dayparts, unknown time, month+year, year-only, multi-turn partial DOB stitching in `partial_dob_json`), rejects DOB `< 1900-01-01` or future dates, and enforces 18+ / `<10` / `<12` age guards.
  - Resolves Indian birthplaces via `astrology-kundli` `POST /v1/locations/resolve`, handles `ambiguous` city disambiguation (`max_city_disambiguation_attempts=2`, auto-picks top candidate after max attempts), and handles `422` location errors with 0 credits charged.
  - Runs read-back confirmation (supports Fix/correction including birthplace re-resolution, auto-confirms after `auto_confirm_readback_count=2`), creates charts via `POST /v1/kundlis` (+ best-effort chart image), and keeps `boundary_caution` strictly internal.
  - Supports free vs paid `post_confirm_edit` (precautionary Confirm/Cancel prompt before spend; computes Kundli *before* `POST /v1/credits/spend` per `D-022`), free creation of family `birth_profiles`, and atomic `profile_unlock_and_reading` hold reservation (`deep_question` once unlocked).
- **Smart language switching (`domain/language_rules.py`):** defaults to `hinglish`, tracks consecutive non-Hinglish (`english` or Devanagari `hindi`) streaks, resets on Hinglish turns, appends interactive switch buttons at `language_auto_switch_streak=2`, and immediately locks language on explicit switch request or switch-button tap.
- **Reusable Kundli chart image lifecycle (`application/chart_reuse_service.py`):** checks `chart_media_id` liveness via `media-storage` `GET /v1/media/{media_id}`; reuses active media directly, regenerates once with `force_regenerate=True` on `404`/`410` and updates `birth_profiles.chart_media_id`, or sends a warm apology and emits an ops alert on failure (0 credits).
- **Context compaction & 14-fact long-term memory (`domain/compaction_rules.py`, `application/compaction_service.py`):** estimates message tokens, triggers compaction at `>= context_compaction_threshold_pct` (default `60%` of `DEFAULT_CONTEXT_WINDOW_TOKENS = 16_000`), calls `llm` (`task_type="context_empathy"`, `plain_text`) to write `compacted_summaries` (`csum_*`) and mark older `chat_messages.is_compacted=True` while preserving recent turns, degrades gracefully on LLM failure, and deduplicates/caps `user_long_term_memories.facts_json` at `<= 14`.
- **Operator admin controls (`api/admin_router.py`, `application/admin_user_use_case.py`, `domain/config_rules.py`):**
  - `POST /v1/admin/users/{user_id}/resume`: clears `abuse_paused`, `abuse_strike_count=0`, and `is_underage_blocked`.
  - `PATCH /v1/admin/users/{user_id}/routing`: updates `tester_group` and/or `flow_override` (`legacy`, `conv_v2`, `agent_trial`, or `null`).
  - `DELETE /v1/admin/users/{user_id}`: deletes `db_brain` user row (cascading child tables) and calls `media-storage` `POST /v1/media/batch-delete` (`X-Idempotency-Key: del-user:<user_id>`) strictly for distinct user-private `audio_media_id`s (never shared `chart_media_id`s; skipped when empty; best-effort with ops alert on failure).
  - `GET/PATCH /v1/admin/config` (validates keys/types/enums and immediately invalidates the 30s cache) and `GET /v1/admin/metrics` (turn queue & crisis check-in job counts by status).
- **In-process background workers (`worker/runner.py`, `worker/tasks.py`):** started on lifespan when `ENABLE_WORKERS=true` (`BrainSettings.enable_workers` defaults to `False`):
  - **Turn queue (`1s` poll, `120s` lease, max `3` attempts):** `SELECT ... FOR UPDATE OF cs, t SKIP LOCKED` serializing at most one active turn per user while allowing different users concurrently, with stale-lease recovery and terminal error alerting (`ProcessTurnUseCase`).
  - **Hold-settlement outbox (`5s` poll, `60s` lease, max `20` attempts):** retries `commit`/`release` calls to `orders-payments` with exponential backoff (`5s * 2^(attempts-1)`, capped at `300s`); HTTP `404`/`400` (and other non-429 `4xx`) transitions immediately to `dead_letter` with a `critical` alert (`HoldSettlementOutboxUseCase`).
  - **30m crisis check-in (`30s` poll, `60s` lease):** skips opted-out or unreachable users (`skipped_unreachable`), checks `messaging-gateway` reachability, and sends a warm care check-in message (0 credits) (`CrisisCheckInUseCase`).
- **HTTP clients & fakes (`adapters/clients/`):** `HttpMessagingGatewayClient`, `HttpOrdersClient`, `HttpMediaClient`, `HttpAstrologyClient`, `HttpLlmClient`, and deterministic fakes (`Fake*`, `InMemoryBrainUnitOfWork`, `InMemoryConfigRepository`).
- **Probes, logging & architecture gates:** `/healthz`, `/readyz` (`SELECT 1` on `db_brain`), `structlog` JSON logs omitting raw phone numbers, display names, and message text at `INFO`, and `import-linter` contracts protecting `conversation_brain.domain` and `conversation_brain.application`.

### Deferred to Subsequent Tasks
- **Tasks `3.2b`–`3.2c` (P7):** Probing, reading/hold orchestrator (60s heartbeat + 15m ceiling), TTS split/fallback, paywall/UTR side-flow, `/v1/callbacks/*`, `delayed_flow_jobs` worker execution.
- **Task `3.3` (P8):** Legacy, Conversational v2, and Agent Trial/Shadow flows, plus `docker-compose.yml` service entry.

## Endpoints

- **Internal** `/v1/...` routes require `X-Internal-Api-Key` (`401` if missing/invalid) and `X-Caller-Service` (`403` if missing/blank).
- **Admin** `/v1/admin/...` routes use `shared.auth.verify_admin_api_key`, requiring `X-Admin-Api-Key` (`401` if missing/invalid) and `X-Operator-Id` (`403` if missing/blank). Keys are read directly from `os.environ` by `shared.auth`.
- `X-Trace-Id` is optional (generated when omitted on admin routes; overrides `signal.trace_id` on `POST /v1/turns`). All responses use the uniform `ApiResponse` envelope (`schema_version`, `status`, `data`, `error`, `trace_id`).

| Method & Path | Auth | Request / Notes |
| :--- | :--- | :--- |
| `POST /v1/turns` | Internal | `SignalEnvelope` (`TurnReceivedSignal`). Returns `200` with `status: "Success" \| "Duplicate Turn"` and `data: {turn_id, disposition: "queued" \| "crisis_bypassed" \| "deduplicated"}`. Returns `401`/`403` on auth failure and `422` (without raw input PII) on invalid payload. |
| `POST /v1/admin/users/{user_id}/resume` | Admin | Clears `abuse_paused`, `abuse_strike_count=0`, and `is_underage_blocked`. Returns `200 {user_id, abuse_paused, is_underage_blocked}` or `404`. |
| `PATCH /v1/admin/users/{user_id}/routing` | Admin | Body `{tester_group?, flow_override?}` (`legacy` \| `conv_v2` \| `agent_trial` \| `null`). Returns `200 {user_id, tester_group, flow_override}`, `404`, or `422`. |
| `DELETE /v1/admin/users/{user_id}` | Admin | Cascades `db_brain` user deletion + best-effort `media-storage` batch delete of user-private `audio_media_id`s only. Returns `200 {user_id, media_deleted_count}` or `404`. |
| `GET /v1/admin/config` | Admin | Returns active merged `service_config` values (defaults + DB overrides). |
| `PATCH /v1/admin/config` | Admin | Validates partial config patch (`422` on unknown key, invalid type/enum/bound), persists to `service_config`, and immediately invalidates the 30s cache. |
| `GET /v1/admin/metrics` | Admin | Returns `{turn_queue: {<status>: <count>}, crisis_checkin_jobs: {<status>: <count>}}`. |
| `GET /healthz` | None | Liveness probe (`200 {"status": "ok"}`). |
| `GET /readyz` | None | Readiness probe executing `SELECT 1` on `db_brain` (`200 {"status": "ready"}` or `503 {"status": "unavailable"}`). |

## Environment Variables

| Variable | Default (`BrainSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain` | Async Postgres DSN for `db_brain` (also read by `alembic/env.py`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `ADMIN_API_KEY` | `""` | Admin API key for `/v1/admin/*` endpoints (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `MESSAGING_GATEWAY_URL` | `http://messaging-gateway:8001` | Base URL for `HttpMessagingGatewayClient` |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Base URL for future `voice-speech` TTS client |
| `LLM_SERVICE_URL` | `http://llm:8003` | Base URL for `HttpLlmClient` (`POST /v1/generate`, used by context compaction) |
| `ASTROLOGY_KUNDLI_URL` | `http://astrology-kundli:8005` | Base URL for `HttpAstrologyClient` (`/v1/locations/resolve`, `/v1/kundlis`, `/v1/kundlis/{id}/chart-image`) |
| `ORDERS_PAYMENTS_URL` | `http://orders-payments:8006` | Base URL for `HttpOrdersClient` (`/v1/entitlements/check`, `/v1/credits/spend`, `/v1/holds`, commit/release) |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Base URL for `HttpMediaClient` (`GET /v1/media/{id}`, `POST /v1/media/batch-delete`) |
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
LLM_SERVICE_URL=http://localhost:8003 \
ASTROLOGY_KUNDLI_URL=http://localhost:8005 \
ORDERS_PAYMENTS_URL=http://localhost:8006 \
MEDIA_STORAGE_URL=http://localhost:8007 \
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
