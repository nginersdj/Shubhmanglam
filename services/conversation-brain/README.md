# `conversation-brain` Service

Channel-neutral central conversation orchestrator and sole user-facing speaker (`:8004`, `db_brain`) for Shubhmanglam v1 (`REQ-CONV-001`, `D-001`, `D-003`, `D-013`). Owns canonical `user_id` (`usr_*`) mapping, consent/opt-out/abuse state, user preferences, birth profiles, conversation state, per-user turn queue, long-term memory, chat history, compacted summaries, shadow logs, hold-settlement outbox, outbound notification outbox, notified released holds, processed callback events, delayed flow jobs, and 30-minute self-harm care check-ins.

## Endpoints

| Method | Path | Auth / Caller | Purpose |
| :--- | :--- | :--- | :--- |
| `GET` | `/healthz` | None | Liveness probe |
| `GET` | `/readyz` | None | Readiness probe (DB connectivity) |
| `POST` | `/v1/turns` | `X-Internal-Api-Key` | Receive normalized inbound turn (`TurnReceivedSignal`) via `InboundEvent` DTO |
| `POST` | `/v1/callbacks/delivery-status` | `X-Internal-Api-Key` (`messaging-gateway` only) | Monotonic delivery status updates (`Pending -> Accepted -> Delivered -> Read`, plus `Failed`) |
| `POST` | `/v1/callbacks/payment-confirmed` | `X-Internal-Api-Key` (`orders-payments` only) | Atomic `processed_events` + `outbound_notifications` (`ntf_*`) + `post_payment_settle` job |
| `POST` | `/v1/callbacks/credits-released` | `X-Internal-Api-Key` (`orders-payments` only) | Atomic `processed_events` + duplicate suppression (`D-056`) + `outbound_notifications` (`ntf_*`) |
| `POST` | `/v1/admin/users/{user_id}/resume` | `X-Admin-Api-Key` | Clear `abuse_paused` / `is_underage_blocked` |
| `PATCH` | `/v1/admin/users/{user_id}/routing` | `X-Admin-Api-Key` | Update `tester_group` and/or `flow_override` |
| `DELETE` | `/v1/admin/users/{user_id}` | `X-Admin-Api-Key` | Delete user and associated media |
| `GET` | `/v1/admin/config` | `X-Admin-Api-Key` | Read runtime config from `service_config` |
| `PATCH` | `/v1/admin/config` | `X-Admin-Api-Key` | Patch runtime config values |
| `GET` | `/v1/admin/metrics` | `X-Admin-Api-Key` | Return operational metrics |

## Scope

### Implemented (`3.1a` + `3.1b` — Phase P6; `3.2a` + `3.2b` + `3.2c` + `3.2c-fix1` + `3.2c-fix2` — Phase P7; `3.3` + `3.3-fix1` + `3.3-fix2` + `3.3-fix3` — Phase P8; `C2.1` + `C2.2` + `C2.3a` + `C2.3b` + `C2.4` + `C2.3b-fix1` + `C2.3a-fix1` + `C2.4-fix1` — Phase C2; `C3.1` + `C3.2` + `C3.3` + `C3.4` + `C3.4-fix1` + `C3.4-fix2` — Phase C3)
- **Alembic schema (`db_brain`, `0001_initial_brain_schema.py`):** creates all 15 tables upfront (`user_accounts`, `birth_profiles`, `conversation_states`, `turn_queue_items`, `user_long_term_memories`, `chat_messages`, `compacted_summaries`, `shadow_trial_logs`, `crisis_checkin_jobs`, `delayed_flow_jobs`, `processed_events`, `hold_settlement_outbox`, `notified_released_holds`, `outbound_notifications`, `service_config`), unique constraints (`uq_user_accounts_channel_user`, `uq_hold_settlement_outbox_idem`, `uq_outbound_notifications_idem`), FK `ON DELETE CASCADE` to `user_accounts`, and partial indexes on active queues/jobs (including `ix_outbound_notifications_pending` on `(status, run_at) WHERE status = 'pending'`). `outbound_notifications` (`ntf_*`, `VARCHAR(40)`) is folded directly into the fresh initial schema (`D-082`, `D-083`). The 4 columns holding 5-char-prefix UUIDv7s (`cmsg_`, `csum_`, `djob_`, 41 chars) use `VARCHAR(48)`.
- **Centralized LLM prompt registry (`domain/prompts/`, `C2.1` / `C2.3b` / `REQ-CONV-027` / `D-082` / `D-083`):** pure-domain registry (`PromptKey`, `PromptSpec`, `render_prompt`) loading 12 versioned Markdown templates under `domain/prompts/templates/*.md` via `importlib.resources` (`conv_v2_agent`, `free_reading`, `paid_reading`, `reading_saar`, `followup_classifier`, `followup_chat`, `probing_companion`, `compaction`, `shadow_live_agent`, `shadow_quality_judge`, `scripture_remedy`, `goal_guided_responder`) with centralized JSON output schemas in `domain/prompts/schemas.py`. Every caller emits structured `llm_prompt_invoked` logs via `PromptSpec.log_fields()` (`prompt_id`, `prompt_version`, `task_type`, `trace_id`, `turn_id`; no raw instructions or user PII).
- **Centralized static copy & JSON-driven interactive buttons (`domain/copy/`, `C2.2` / `C3.1` / `C3.2` / `C3.4-fix1` / `REQ-CONV-028` / `REQ-CONV-033` / `REQ-CONV-034` / `D-082` / `D-083` / `D-085`):** pure-domain catalog (`MessageKey`, `ReplySpec`, `render_reply`, `render_buttons`, `validate_button_definitions`, `ALLOWED_BUTTON_MEANINGS`) loading 4 packaged JSON template files under `domain/copy/templates/{gates,birth,payments,probing}.json` via `importlib.resources` with Hinglish-first resolution and automatic fallback for `hindi`, `english`, and unknown/empty language tags. Template entries support optional `"buttons"` metadata validated at load time (unique `id` <= 256 chars, closed-set `meaning`, non-empty `hinglish` fallback, 1..3 buttons, 1..20 char titles); legacy `gates.button.*` keys remain for backward compatibility. Interactive button builders live in `domain/copy/buttons.py` (including `consent_buttons()`), and `gates.consent.prompt` references the buttons directly (`"neeche diye buttons mein se chunein"`) and sends Hinglish interactive buttons (`"Haan, sahmat hoon"` / `"Nahi"`) across all flows via `GateDecision.interactive`. `birth.json` includes `birth.guided_readback.summary`, `birth.guided_confirm.worry_ack_fallback`, `birth.guided_confirm.confirmed_with_worry` (asks whether to add more detail or start the reading), `birth.guided_confirm.confirmed_ask_worry` (asks for the worry when only a topic is saved, `D-090`), and `birth.guided_collect.ask_name` for `goal_guided` collection, read-back, and confirmation.
- **Deterministic `goal_guided` birth read-back & `PENDING_CONFIRM` interception (`C3.2` / `C3.4-fix1` / `REQ-CONV-034` / `D-085`):** when all required birth slots (`display_name`, `birth_date`, `birth_time`, `raw_birthplace`, geocoded `latitude`/`longitude`) are complete in `goal_guided`, the orchestrator deterministically sets `confirmation_status = pending_confirm`, `readback_count = 1`, and sends Name, DOB (`DD/MM/YYYY`), 12h AM/PM time (never exposing `boundary_caution`), and Place with both `[Confirm]` (`birth_confirm`) and `[Fix]` (`birth_fix`) buttons (never filtered by LLM `selected_buttons`). Editing `raw_birthplace` via `_apply_verified_conv_v2_fields` clears `resolved_city`, `resolved_state`, `latitude`, and `longitude`, and resets `timezone` to `"Asia/Kolkata"`. While in `PENDING_CONFIRM`, fix/confirm buttons or text (`is_birth_fix_intent`, `is_birth_confirm_intent`) are intercepted before `GoalGuidedResponder` (fix resets to `collecting`; confirm runs age guards, creates Kundli + best-effort chart image via `BirthCollectionService.confirm_profile`, flips `pending_confirm -> confirmed -> probing` on the same turn, and when a topic or worry is saved invokes `_maybe_trigger_goal_guided_reading` before falling back to a continuation reply). A bare confirmation (button tap, or confirm phrases, filler words and emoji) is never stored or passed on as the worry, whether or not it is read as confirming (`worry_text_from_confirmation`, `D-089`/`D-091`/`D-092`). A worry stated while confirming is used even when no topic or worry was saved. If no reading is triggered, the reply is `birth.collect.confirmed_ask_topic` when neither topic nor worry is saved and the message is a bare confirmation, `birth.guided_confirm.confirmed_ask_worry` when a topic is saved, no worry is saved and the message is a bare confirmation (`D-090`), and `birth.guided_confirm.confirmed_with_worry` otherwise (a worry is saved, or the confirming message states one). `confirm_profile` catches only `AstrologyError` and `BrainError` around chart creation; other exceptions propagate to the turn queue (`turn_processing_error`, retried, max `3` attempts). Non-confirm/non-fix messages persist substantive worry text (never a bare confirmation), request a warm 1-line LLM acknowledgement (with `require_cta=True` and fixed template fallback), and deterministically append the exact guided read-back summary + both buttons. Non-`goal_guided` flows retain `auto_confirm_readback_count = 2` and the legacy 24h `format_readback_summary`.
- **Hard `goal_guided` probing cap & deterministic free-reading trigger (`C3.3` / `C3.4-fix1` / `REQ-CONV-035` / `D-085`):** in `goal_guided` `PROBING`, `evaluate_goal_guided_probing_turn` (`domain/probing_rules.py`) checks `probing_state_json["probe_count"]` **before** incrementing (capping probing at `max_free_probes`, default `2`, clamped to `0..3`) and deterministically routes to `ReadingOrchestrator.handle_probing_turn(..., force_reading=True, ...)` (`initial_overview`, keeping non-self entitlement checks) when: `probe_count >= effective_max`, the user expresses hurry/impatience/irritation via word-boundary regex `_GOAL_GUIDED_HURRIED_RE` (`is_hurried_or_irritated`, excluding polite `"bataiye"`/`"bata do"`) with a worry or after at least 1 probe, a worry is already captured and the user sends a short affirmative (`is_short_affirmative`), or the user sends a detailed worry (`is_detailed_worry`). Legacy `is_hurried_or_detailed` uses `_LEGACY_HURRIED_MARKERS` independently so non-`goal_guided` probing stays isolated. When probing continues, `process_turn_use_case.py` commits `pending_probing_state` and increments `probe_count` by 1 only on handled `goal_guided` replies (0 credit holds; fallback leaves `probing_state_json` untouched so `_node_probing` does not merge the worry twice). `ready_for_reading` stays removed from `GOAL_GUIDED_OUTPUT_SCHEMA` and `VALID_GOAL_SIGNALS`, and non-`goal_guided` / `POST_OVERVIEW` flows keep existing behaviour.
- **Topic lock (`must_ask_for`), no-repeat memory & dead-end reply guardrail (`C3.4` / `C3.4-fix1` / `REQ-CONV-036` / `D-085`):** `TurnBrief` (`domain/flows/goal_guided_flow.py`) adds `active_topic` (saved non-general `probing_state_json["topic"]`, else `detect_topic(text)`, else `"general"`), `current_step` (`current_goal`), and `must_ask_for` (`missing_slots[0]` for `collect_birth_details`, `"confirm_birth_details"` for confirmation, `"worry"` for `probe_worry` when no `worry` is saved — aligned with `compute_missing_slots` — else `None`), while `goal_guided_responder.md` instructs the LLM to ask only for `must_ask_for`, avoid re-asking answered slots/worry, and keep multi-slot extraction enabled. `evaluate_draft` (`domain/persona_guardrails.py`) accepts optional `current_goal` and `require_cta` (defaulting so legacy callers remain unchanged); on `INPUT_EXPECTING_GOALS` (`collect_birth_details`, `confirm_birth_details`, `probe_worry`), empty replies or Hinglish/Hindi/English teaser-only dead ends fail with `teaser_dead_end` and replies lacking `?` or a tightened CTA (`tap confirm|fix|cancel`, `confirm kar dein|dijiye`, etc.) fail with `missing_question_or_cta`, logging `goal_guided_guardrail_rejected` and falling back to `domain/copy/` while preserving saved slots. When `guardrail_rejected` occurs in `BIRTH_COLLECTION` with `missing_slots == ("display_name",)`, the orchestrator replies with `birth.guided_collect.ask_name` instead of falling through. `post_overview_chat` is exempt, `_handle_goal_guided_pending_confirm` passes `require_cta=True`, and `GoalGuidedResponder.respond()` skips `require_cta` only when `goal_signal == "ready_for_confirm"` on birth goals **and** `will_guided_readback_fire(...)` is true, or when `location_result.match_type == "ambiguous"`.
- **Declarative flow graph & stage transition guard (`domain/flows/`, `C2.3a` + `C2.3b` + `C2.3b-fix1` / `REQ-CONV-029` / `REQ-CONV-030` / `D-082` / `D-083`):** `engine.py`, `graph_default.py`, and 14 focused node definitions under `domain/flows/nodes/` (including opt-in `GoalGuidedNode`) define `FlowNode`, `HandlerFlowNode`, `FlowRunner`, `NodeOutcome`, `NodeResult`, `NodeTrace`, `TurnContext`, `build_default_flow()`, and `export_mermaid()`. `transitions.py` centralizes `ALLOWED_STAGE_TRANSITIONS` and `StageTransitionGuard` (`STRICT_STAGE_TRANSITIONS` toggle).
- **Split reading modules (`C2.3a` / `REQ-CONV-031` / `D-082`):** follow-up classification/chat extracted to `application/followup_service.py` (`FollowUpService`), entitlement/paywall/precautionary staging extracted to `application/entitlement_service.py` (`EntitlementService`), and `application/reading_orchestrator.py` focuses on hold reserve/heartbeat/chart/LLM/TTS/commit/release orchestration (wrapped by `ReadingBulkhead` when wired in `bootstrap.py`).
- **Transport-agnostic `InboundEvent` DTO (`application/dto.py`, `api/router.py`, `C2.4` / `REQ-CONV-031`):** defines the frozen `InboundEvent` dataclass constructed at REST ingress (`/v1/turns`, `/v1/callbacks/delivery-status`, `/v1/callbacks/payment-confirmed`, `/v1/callbacks/credits-released`) before delegating to the intake use cases.
- **Async callbacks & atomic `outbound_notifications` (`api/router.py`, `application/delivery_status_use_case.py`, `application/payment_confirmed_use_case.py`, `application/credits_released_use_case.py`, `application/outbound_notification_use_case.py`, `C2.4` / `C2.4-fix1` / `REQ-CONV-032`):**
  - `delivery-status` (`messaging-gateway` only): deduplicates by `event_id` in `processed_events`, applies monotonic updates (`Pending -> Accepted -> Delivered -> Read`), records `Failed` even after `Accepted`/`Delivered`/`Read`, and emits a warning ops alert on post-`Accepted` failure.
  - `payment-confirmed` (`orders-payments` only): in **one** DB transaction records `processed_events`, enqueues `outbound_notifications(id="ntf_*", notification_type="payment_confirmed", idempotency_key="msg:payconfirm:<order_id>:a1")`, and inserts `delayed_flow_jobs(job_type="post_payment_settle", payload_json={..., "pre_payment_confirmed": False}, run_at=now + post_payment_settle_sec)` with **zero** inline gateway sends (`D-082`).
  - `credits-released` (`orders-payments` only): in **one** DB transaction records `processed_events`, suppresses duplicate `caller_release` and `timeout_auto_release` notices found in `notified_released_holds` (`D-056`), records `hold_id` in `notified_released_holds` for both `caller_release` and `timeout_auto_release` (`C2.4-fix1#3`, `D-056`/`D-057`/`D-083`), and enqueues `outbound_notifications(id="ntf_*", notification_type="credits_released", idempotency_key="msg:credrel:<event_id>:a1")` with **zero** inline gateway sends.
  - `OutboundNotificationUseCase`: drains pending rows (`FOR UPDATE SKIP LOCKED`, `60s` lease), skips opted-out or unreachable users (`skipped_unreachable`), forwards `user.language` (defaulting to `"hinglish"`) via `render_reply(..., lang=...)`, marks `Accepted` as `delivered`, marks racing terminal send statuses (`Window Closed`, `Blocked`, `Disallowed`) and gateway `error_code` (`Blocked`, `Disallowed`) as `skipped_unreachable` without retry (`C2.4-fix1#1`), marks `Uncertain` as `delivered` + warning Ops alert with **0 retries** (`D-014`/`REQ-MSG-025`), and retries transient errors / `Failed` with exponential backoff (`5s` -> `300s`, max `10` attempts -> `dead_letter` + error Ops alert with phone-redacted `last_error`).
- **Dedicated concurrent background workers (`worker_main.py`, `worker/runner.py`, `worker/tasks.py`, `C2.4` / `REQ-CONV-032` / `D-082` / `D-083`):** run in `conversation-brain-worker` (`python -m conversation_brain.worker_main`; no Alembic, no HTTP server) while the API container runs `ENABLE_WORKERS=false`:
  - **Turn queue (`TURN_WORKER_CONCURRENCY=20`, adaptive `0.1s`->`1.0s` idle backoff, zero-delay drain when busy, `120s` lease, max `3` attempts):** `SELECT ... FOR UPDATE OF cs, t SKIP LOCKED` serializes at most one active turn per user while processing distinct users concurrently. Heavy `ReadingOrchestrator` executions are isolated behind `ReadingBulkhead` (`READING_CONCURRENCY=5`). On `SIGTERM`/`SIGINT`, `BrainWorkerRunner.stop()` stops claiming new work, gives loops a short grace wait before cancelling, waits up to `WORKER_SHUTDOWN_DRAIN_SEC` (default `30s`) for in-flight turns, cancels timed-out turns, and calls `release_lease` (`status='queued'`, `locked_until=NULL`, `attempts` preserved, `active_hold_id` untouched).
  - **Outbound notifications (`2s` poll, `60s` lease, max `10` attempts):** drains `outbound_notifications` (`OutboundNotificationUseCase`).
  - **Hold-settlement outbox (`5s` poll, `60s` lease, max `20` attempts):** retries `commit`/`release` calls to `orders-payments` with shared `compute_backoff_seconds` (`5s` -> `300s`).
  - **Delayed flow jobs (`15s` poll, `120s` lease, max `3` attempts):** claims due `post_payment_settle` and `paid_probe_timeout` jobs (`DelayedFlowUseCase`).
  - **30m crisis check-in (`30s` poll, `60s` lease):** sends warm care check-in messages (`CrisisCheckInUseCase`).
  - **DB connection pool (`bootstrap.py`):** `create_async_engine(..., pool_size=DB_POOL_SIZE, max_overflow=DB_MAX_OVERFLOW, pool_pre_ping=True)`.
- **Docker Compose wiring (`docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`):** defines `conversation-brain` (`:8004`, `db_brain`, `ENABLE_WORKERS: "false"`, API pool `${API_DB_POOL_SIZE:-5}` / `${API_DB_MAX_OVERFLOW:-5}` in `docker-compose.yml`, `/readyz` healthcheck) and `conversation-brain-worker` (`python -m conversation_brain.worker_main`, pool `${DB_POOL_SIZE:-20}` / `${DB_MAX_OVERFLOW:-10}`, `stop_grace_period: 40s`, `depends_on: conversation-brain (service_healthy)`).

## Environment Variables

| Variable | Default (`BrainSettings`) | Notes |
| :--- | :--- | :--- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain` | Async Postgres DSN for `db_brain` (also read by `alembic/env.py`) |
| `INTERNAL_API_KEY` | `""` | Shared internal API key (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `ADMIN_API_KEY` | `""` | Admin API key for `/v1/admin/*` endpoints (read from `os.environ` by `shared.auth`; fails closed with `401` when empty) |
| `MESSAGING_GATEWAY_URL` | `http://messaging-gateway:8001` | Base URL for `HttpMessagingGatewayClient` |
| `VOICE_SPEECH_URL` | `http://voice-speech:8002` | Base URL for `HttpVoiceSpeechClient` (`185s` timeout) |
| `LLM_SERVICE_URL` | `http://llm:8003` | Base URL for `HttpLlmClient` (`130s` timeout) |
| `ASTROLOGY_KUNDLI_URL` | `http://astrology-kundli:8005` | Base URL for `HttpAstrologyClient` (`25s` timeout) |
| `ORDERS_PAYMENTS_URL` | `http://orders-payments:8006` | Base URL for `HttpOrdersClient` |
| `MEDIA_STORAGE_URL` | `http://media-storage:8007` | Base URL for `HttpMediaClient` |
| `ALERT_WEBHOOK_URL` | `""` | Optional ops alert webhook (`StdoutJsonAlertSink` is always enabled) |
| `LOG_LEVEL` | `INFO` | Configured on `BrainSettings` |
| `ENABLE_WORKERS` | `false` | API container runs `false`; background loops run in `conversation-brain-worker` (`python -m conversation_brain.worker_main`, `D-082`) |
| `TURN_WORKER_CONCURRENCY` | `20` | Max concurrent user turns per worker process (`asyncio.Semaphore`) |
| `READING_CONCURRENCY` | `5` | Max concurrent heavy `ReadingOrchestrator` runs per worker process (`ReadingBulkhead`) |
| `DB_POOL_SIZE` | `20` | SQLAlchemy async connection pool size (used by `conversation-brain-worker` in `docker-compose.yml`) |
| `DB_MAX_OVERFLOW` | `10` | SQLAlchemy async pool max overflow (`pool_pre_ping=True`; worker in `docker-compose.yml`) |
| `API_DB_POOL_SIZE` | `5` (`docker-compose.yml` only) | Mapped to `DB_POOL_SIZE` on the `conversation-brain` API container in `docker-compose.yml` |
| `API_DB_MAX_OVERFLOW` | `5` (`docker-compose.yml` only) | Mapped to `DB_MAX_OVERFLOW` on the `conversation-brain` API container in `docker-compose.yml` |
| `WORKER_SHUTDOWN_DRAIN_SEC` | `30` | Graceful `SIGTERM`/`SIGINT` drain timeout before cancelling timed-out turns and releasing leases |
| `STRICT_STAGE_TRANSITIONS` | `false` | Set `true` (e.g., in tests) to raise `InvalidStageTransitionError` on disallowed `FlowStage` transitions; `false` logs + alerts and applies (`D-083`) |
| `BRAIN_TEST_DATABASE_URL` | *(unset)* | Optional override DSN for integration tests (default creates/drops an isolated `db_brain_test_*` DB; refuses live `db_brain` unless `ALLOW_LIVE_DB_BRAIN_TESTS=1`) |

## Migrate

Requires PostgreSQL 18 with `db_brain` created (e.g., `docker compose up -d postgres`). Because `outbound_notifications` was folded into `0001_initial_brain_schema.py` (`D-082`), reset any pre-`C2.4` local volume once (`docker compose down -v`).

```bash
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
  uv run --directory services/conversation-brain alembic upgrade head
```

Or migrate all services from the repo root:

```bash
make migrate
```

## Run (Local Split API + Worker & Docker Compose)

API process (`ENABLE_WORKERS=false`, right-sized pool matching `docker-compose.yml`):

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
ENABLE_WORKERS=false \
DB_POOL_SIZE=5 \
DB_MAX_OVERFLOW=5 \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
MESSAGING_GATEWAY_URL=http://localhost:8001 \
VOICE_SPEECH_URL=http://localhost:8002 \
LLM_SERVICE_URL=http://localhost:8003 \
ASTROLOGY_KUNDLI_URL=http://localhost:8005 \
ORDERS_PAYMENTS_URL=http://localhost:8006 \
MEDIA_STORAGE_URL=http://localhost:8007 \
  uv run uvicorn --factory conversation_brain.main:create_app --host 0.0.0.0 --port 8004
```

Dedicated worker process (run after migrations are applied; does not run Alembic or bind a port):

```bash
INTERNAL_API_KEY=change-me-internal-api-key \
ADMIN_API_KEY=change-me-admin-api-key \
TURN_WORKER_CONCURRENCY=20 \
READING_CONCURRENCY=5 \
DB_POOL_SIZE=20 \
DB_MAX_OVERFLOW=10 \
WORKER_SHUTDOWN_DRAIN_SEC=30 \
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain \
MESSAGING_GATEWAY_URL=http://localhost:8001 \
VOICE_SPEECH_URL=http://localhost:8002 \
LLM_SERVICE_URL=http://localhost:8003 \
ASTROLOGY_KUNDLI_URL=http://localhost:8005 \
ORDERS_PAYMENTS_URL=http://localhost:8006 \
MEDIA_STORAGE_URL=http://localhost:8007 \
  uv run python -m conversation_brain.worker_main
```

`services/conversation-brain/Dockerfile` defaults to running `alembic upgrade head` followed by `uvicorn` on port `8004` (`ENABLE_WORKERS=false`, `API_DB_POOL_SIZE=5`, `API_DB_MAX_OVERFLOW=5` in `docker-compose.yml`). `conversation-brain-worker` reuses the same image with `command: ["python", "-m", "conversation_brain.worker_main"]`, `DB_POOL_SIZE=20`, `DB_MAX_OVERFLOW=10`, `stop_grace_period: 40s`, and `depends_on: conversation-brain (service_healthy)`.

## Test & Lint

Run from the monorepo root:

```bash
# Unit & contract tests with >=80% coverage gate on domain/ and application/
uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract -v \
  --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80

# Postgres 18 integration tests (requires Postgres 18 reachable on port 5433; uses isolated db_brain_test_* DB)
uv run pytest services/conversation-brain/tests/integration -v

# Service-scoped lint, format, strict typing, and import-linter boundary checks
uv run ruff check services/conversation-brain
uv run ruff format --check services/conversation-brain
uv run mypy services/conversation-brain
uv run lint-imports

# Repo-wide check
make lint
```
