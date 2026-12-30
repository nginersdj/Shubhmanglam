# C2.4 Test Cases — InboundEvent Intake, Atomic `outbound_notifications`, Concurrent `worker_main` & Compose/E2E Split

**Task:** `C2.4` (`phase: C2`, `depends_on: ["C2.3b"]`)
**Requirements:** `REQ-CONV-031`, `REQ-CONV-032`
**Acceptance tests:** `CHG-002#7`, `CHG-002#8`, `CHG-002#9`, `CHG-002#10`, `conversation-brain#30`, `conversation-brain#31`
**Decisions:** `D-014`, `D-015`, `D-025`, `D-056`, `D-057`, `D-082`, `D-083`

> *Note:* Tests are derived from `CHG-002/change.md`, `docs/tech/services/conversation-brain.md` (§4.9, §5, §6.4, §9, §12, §13 #30–#31), `docs/tech/02-orchestration.md` (§6), `docs/tech/01-code-architecture.md`, and `docs/tech/DECISIONS.md` (`D-082`, `D-083`).

---

## Automated Test Cases

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `C2.4#1` | `D-083`, `conversation-brain.md` §4.9 | `unit` | `libs/shared/src/shared/ids.py` `ALLOWED_PREFIXES` | `generate_id("ntf_")` is called and `ALLOWED_PREFIXES` is checked | `"ntf_"` is in `ALLOWED_PREFIXES`, and generated IDs start with `"ntf_"` and contain a valid RFC 9562 UUIDv7 |
| `C2.4#2` | `CHG-002#7`, `REQ-CONV-031`, `conversation-brain#30`, `conversation-brain.md` §5 | `unit` | Valid payloads for `POST /v1/turns`, `POST /v1/callbacks/delivery-status`, `POST /v1/callbacks/payment-confirmed`, and `POST /v1/callbacks/credits-released` | `api/router.py` handlers process each request | Each endpoint deserializes into a typed transport-agnostic `InboundEvent` dataclass in `application/dto.py` and delegates to its shared intake use case; `domain/` and `application/` have zero FastAPI/HTTP imports |
| `C2.4#3` | `CHG-002#7`, `Stays the same`, `conversation-brain.md` §5, §10 | `contract` | Invalid `X-Internal-Api-Key`, wrong `X-Caller-Service` on `/v1/callbacks/payment-confirmed` or `/v1/callbacks/credits-released`, or invalid schema / empty `items` on `/v1/turns` | Requests hit FastAPI endpoints | Auth failures return `401`/`403` and invalid payloads return `422` in the uniform `ApiResponse` envelope without calling intake use cases |
| `C2.4#4` | `CHG-002#8`, `REQ-CONV-032`, `conversation-brain#31`, `conversation-brain.md` §6.4 | `unit` | Valid `payment.confirmed` `InboundEvent` (and a duplicate with the same `event_id`) | `PaymentConfirmedUseCase` runs | In a single UoW transaction it inserts `processed_events`, enqueues `outbound_notifications(notification_type="payment_confirmed", idempotency_key=f"msg:payconfirm:{order_id}:a1")`, and inserts `delayed_flow_jobs(job_type="post_payment_settle", run_at=now+90s)`; **zero** external `messaging-gateway` calls happen during the callback; duplicate `event_id` creates no second notification or job |
| `C2.4#5` | `CHG-002#8`, `REQ-CONV-032`, `D-056`, `D-057`, `D-083`, `conversation-brain.md` §6.4 | `unit` | `credits.released` `InboundEvent`s for: (a) `caller_release` already in `notified_released_holds`; (b) `caller_release` not yet notified; (c) `timeout_auto_release` not yet notified; (d) `timeout_auto_release` already in `notified_released_holds` | `CreditsReleasedUseCase` runs | (a) and (d) record `processed_events` and skip enqueueing `outbound_notifications`; (b) enqueues `outbound_notifications(notification_type="credits_released", idempotency_key=f"msg:credrel:{event_id}:a1")`; (c) enqueues `outbound_notifications` **and** atomically inserts `hold_id` into `notified_released_holds` in the same UoW; **zero** external gateway sends happen inline |
| `C2.4#6` | `CHG-002#8`, `REQ-CONV-032`, `D-083`, `conversation-brain.md` §4.9 | `unit` | Pending `outbound_notifications` rows for: (a) `is_opted_out=True`; (b) `Window Closed` / `Blocked` / `Disallowed` from `Check Reachability`; (c) `Window Open` + `Accepted`; (d) `Window Open` + `Uncertain` | `OutboundNotificationUseCase` drains due rows | (a) & (b) mark `status="skipped_unreachable"` with `completed_at` set and send nothing; (c) sends with the row's `idempotency_key` and marks `status="delivered"`; (d) marks `status="delivered"`, emits Ops alert, and performs **0 retries** (`D-014`/`REQ-MSG-025`) |
| `C2.4#7` | `CHG-002#8`, `D-083`, `conversation-brain.md` §4.9, §9 | `unit` | Pending `outbound_notifications` row where `Check Reachability` raises 5xx/timeout OR `POST /v1/messages` returns `Failed` / transient error | `OutboundNotificationUseCase` processes repeated attempts | Retries with exponential backoff (`5s` → `10s` → `20s` ..., capped at `300s`), incrementing `attempts` and clearing `locked_until`; on the 10th failed attempt marks `status="dead_letter"`, records sanitized `last_error` (no raw phone PII), and emits an Ops alert |
| `C2.4#8` | `CHG-002#8`, `D-082`, `conversation-brain.md` §4.9 | `unit` | `PaymentConfirmedUseCase` / `CreditsReleasedUseCase` encounters a DB failure before `commit()`, or crashes after `commit()` before worker drains | Callback is retried by `orders-payments` | Pre-commit failure leaves neither `processed_events` nor `outbound_notifications` persisted so retry succeeds cleanly; post-commit retry sees `processed_events` and never creates a duplicate notification or loses the pending notice |
| `C2.4#9` | `CHG-002#9`, `REQ-CONV-032`, `conversation-brain#31`, `conversation-brain.md` §12 | `unit` | `BrainSettings` defaults and env overrides; `bootstrap.py` engine creation | Settings and SQLAlchemy async engine are constructed | Defaults match `enable_workers=False`, `turn_worker_concurrency=20`, `reading_concurrency=5`, `db_pool_size=20`, `db_max_overflow=10`, `worker_shutdown_drain_sec=30`; engine configures `pool_size`, `max_overflow`, and `pool_pre_ping=True` |
| `C2.4#10` | `CHG-002#9`, `REQ-CONV-032`, `conversation-brain#31` | `unit` | `BrainWorkerRunner` with fake turn queue, `turn_worker_concurrency=20`, and busy vs empty queue | Worker loop runs turn claims | Immediately claims the next due turn with zero sleep while turns are returned; when empty, sleeps with adaptive backoff increasing from `0.1s` up to `1.0s` (resetting to `0.1s` when work arrives) |
| `C2.4#11` | `CHG-002#9`, `REQ-CONV-032`, `conversation-brain#31` | `unit` | `BrainWorkerRunner` with `reading_concurrency=2` (or configured limit) and 5 concurrent turns where 3 invoke heavy reading work | Turns execute concurrently | At most `reading_concurrency` heavy readings execute simultaneously while non-reading/fast turns continue completing without being starved by the reading bulkhead |
| `C2.4#12` | `CHG-002#9`, `D-083`, `conversation-brain#31`, `conversation-brain.md` §12 | `unit` | `BrainWorkerRunner` has in-flight turns when shutdown / `SIGTERM` is triggered (both finishing inside `worker_shutdown_drain_sec` and exceeding a short drain timeout) | Shutdown handler runs | Stops claiming new turns immediately; fast in-flight turns finish cleanly before exit; timed-out in-flight turns release their lease (`status='queued'`, `locked_until=NULL`, `attempts` preserved, `active_hold_id` untouched) so another worker can safely resume them |
| `C2.4#13` | `CHG-002#9`, `D-082`, `D-083` | `unit` | `conversation_brain.worker_main` entrypoint | Module is imported and `main()` / signal setup is invoked with mocked runner | Registers `SIGTERM`/`SIGINT` handlers, invokes `BrainWorkerRunner` shutdown drain on signal, does not start Uvicorn HTTP server, and does not run Alembic migrations |
| `C2.4#14` | `CHG-002#8`, `CHG-002#9`, `D-082`, `conversation-brain.md` §4.9 | `integration` | Fresh `db_brain` migrated via `0001_initial_brain_schema.py` | Schema and indexes are inspected | `outbound_notifications` table exists with all §4.9 columns (`id`, `user_id` FK `ON DELETE CASCADE`, `channel`, `channel_user_id`, `notification_type`, `idempotency_key` `UNIQUE`, `payload_json`, `status`, `attempts`, `run_at`, `locked_until`, `last_error`, `created_at`, `completed_at`) and partial index on `(status, run_at) WHERE status = 'pending'` |
| `C2.4#15` | `CHG-002#8`, `REQ-CONV-032`, `D-056`, `D-057`, `D-083` | `integration` | Real Postgres `db_brain` with seeded user + fake `messaging-gateway` | `POST /v1/callbacks/payment-confirmed` and `POST /v1/callbacks/credits-released` run (including dupes and `timeout_auto_release`), then `OutboundNotificationUseCase` drains | Callbacks commit `processed_events`, `delayed_flow_jobs` / `notified_released_holds`, and `outbound_notifications` atomically with 0 inline gateway calls; draining delivers each notice once (`delivered`), respects `D-056`/`D-057` suppression, and concurrent workers never double-claim the same `outbound_notifications` row (`SKIP LOCKED`, `60s` lease) |
| `C2.4#16` | `CHG-002#9`, `REQ-CONV-032`, `conversation-brain#31` | `integration` | Real Postgres `db_brain` with 4 distinct users (1 queued turn each) and 1 user with 2 queued turns | Concurrent `BrainWorkerRunner` (`turn_worker_concurrency=4`) runs | Turns from distinct users execute concurrently (peak overlap `>= 2`), while the 2 turns for the same user execute strictly sequentially (zero overlap via `FOR UPDATE OF cs, t SKIP LOCKED`) |
| `C2.4#17` | `CHG-002#9`, `D-083`, `conversation-brain#31` | `integration` | Real Postgres `db_brain` with a claimed `processing` turn (`locked_until` set, `attempts=1`, user `active_hold_id="hld_keep"`) | Lease release on shutdown timeout runs | `turn_queue_items` resets to `status="queued"`, `locked_until=NULL`, `attempts` stays `1`, and `conversation_states.active_hold_id` remains `"hld_keep"` |
| `C2.4#18` | `CHG-002#9`, `D-082`, `D-083`, `conversation-brain.md` §12 | `contract` | `docker-compose.yml`, `tests/e2e/docker-compose.e2e.yml`, and `.env.example` | Parsed and checked | Both Compose files set `ENABLE_WORKERS: "false"` on `conversation-brain` and define `conversation-brain-worker` running `python -m conversation_brain.worker_main` with `stop_grace_period: 40s` and `depends_on: conversation-brain (service_healthy)`; `.env.example` documents `ENABLE_WORKERS`, `TURN_WORKER_CONCURRENCY`, `READING_CONCURRENCY`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `WORKER_SHUTDOWN_DRAIN_SEC` |
| `C2.4#19` | `Stays the same`, `CHG-002`, `conversation-brain.md` §10 | `unit` | `OutboundNotificationUseCase` logs failure/delivery for a user with raw phone `919876543210` | Notification succeeds or fails into `dead_letter` | Structured logs and `last_error` emit `user_id`/`notification_id`/`idempotency_key` and never leak the raw phone number |
| `C2.4#20` | `Stays the same`, `CHG-002#10`, `D-011`, `D-012` | `contract` | Full repo (`services/conversation-brain/`, `libs/shared/`, `tests/e2e/`) | `make lint` (`ruff`, `mypy --strict`, `import-linter`), `python3 .agents/scripts/tests_lock.py check`, `python3 .agents/scripts/check_dag.py` | All checks exit `0` with zero violations |
| `C2.4#21` | `CHG-002#10`, `REQ-CONV-032` | `integration` | Fake-mode E2E Docker Compose topology (`conversation-brain` + `conversation-brain-worker`) | Full `tests/e2e/` suite runs (`pytest tests/e2e/`) | All E2E flows (voice/crisis bypass, onboarding/kundli, payments/readings, recovery/hygiene, contracts/auth) pass against the split worker container |

---

## Human Checks

### `C2.4-H1` — Fresh local Docker Compose stack startup with split worker
1. Run `docker compose down -v && docker compose up -d --build`.
2. Run `docker compose ps` and confirm both `conversation-brain` (`healthy`) and `conversation-brain-worker` (`running`) are up.
3. Run `docker compose exec postgres psql -U postgres -d db_brain -c "\d outbound_notifications"` and verify the table and partial index `ix_outbound_notifications_pending` (or equivalent pending index) exist.
4. Run `docker compose logs --tail=30 conversation-brain-worker` and confirm it started cleanly without running Alembic migrations or binding port `8004`.

### `C2.4-H2` — Optional live-provider smoke check (if testing real providers)
1. Confirm `ENABLE_WORKERS=false` in `conversation-brain` env (`docker compose exec conversation-brain env | grep ENABLE_WORKERS`).
2. Send a WhatsApp test message and verify the turn is picked up by `conversation-brain-worker` logs and replied to normally.

---

## Locked Tests Affected by `C2.4`

Per `test-design` and `CHG-002/change.md`, approval of these cases covers unlocking, updating, and re-locking the following tests via `tests_lock.py`:

| Locked Test File | Old Assertion | New Assertion |
| :--- | :--- | :--- |
| `libs/shared/tests/unit/test_ids.py` | `EXPECTED_PREFIXES` has 30 prefixes (no `"ntf_"`) | `EXPECTED_PREFIXES` includes `"ntf_"` (31 prefixes, `D-083`) |
| `services/conversation-brain/tests/unit/test_callbacks_delayed_flow_and_pii_unit.py` | `PaymentConfirmedUseCase` / `CreditsReleasedUseCase` assert `len(gw.sent_messages) == 1` (inline gateway send during callback) | Callbacks assert `0` inline `gw.sent_messages` and assert `outbound_notifications` rows enqueued atomically (with `D-056`/`D-057` `notified_released_holds` dedup); `OutboundNotificationUseCase` drain tests assert gateway delivery & retry/`Uncertain` rules |
| `services/conversation-brain/tests/integration/test_callbacks_delayed_flow_and_utr_integration.py` | `test_3_2c_18` / `test_3_2c_19` assert `len(gw.sent_messages) == 2` inline during callbacks and omit `outbound_notifications` from table cleanup | Assert `outbound_notifications` rows persisted atomically in Postgres alongside `processed_events` / `delayed_flow_jobs` / `notified_released_holds`, then drain via `OutboundNotificationUseCase` to verify exact delivery count; add `outbound_notifications` to `TRUNCATE` list |
| `services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py` | Checks old `0001` table list and sequential worker loop behavior | Includes `outbound_notifications` table/index in schema verification and matches concurrent worker pool / adaptive drain / lease-release API |
| `services/conversation-brain/tests/integration/test_3_3_multi_flow_integration.py` | `test_3_3_21` checks `docker-compose.yml` for `conversation-brain:` only | Also checks `conversation-brain-worker:`, `ENABLE_WORKERS: "false"` on API, `stop_grace_period: 40s`, and `depends_on: service_healthy` |
| `tests/e2e/docker-compose.e2e.yml` (config, unlocked) & `tests/e2e/*.py` (if topology/env assertions check worker in API container) | Single `conversation-brain` container with `ENABLE_WORKERS=true` | Split `conversation-brain` (`ENABLE_WORKERS=false`) + `conversation-brain-worker` (`python -m conversation_brain.worker_main`) |

---

## Written & Locked Test Files (`tests_written`)

- `services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py` (`C2.4#1`, `#2`, `#4`–`#13`, `#19`)
- `services/conversation-brain/tests/contract/test_workers_ingress_notifications_contract.py` (`C2.4#3`, `#18`, `#20`)
- `services/conversation-brain/tests/integration/test_workers_ingress_notifications_integration.py` (`C2.4#14`–`#17`)
- Updated locked tests:
  - `libs/shared/tests/unit/test_ids.py` (`"ntf_"` prefix, 31 prefixes)
  - `services/conversation-brain/tests/unit/test_callbacks_delayed_flow_and_pii_unit.py` (`3.2c#13`, `3.2c#14` atomic enqueue + drain)
  - `services/conversation-brain/tests/integration/test_callbacks_delayed_flow_and_utr_integration.py` (`outbound_notifications` in `TRUNCATE_TABLES` + `3.2c#19` drain)
  - `services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py` (`outbound_notifications` in `EXPECTED_TABLES`)
  - `services/conversation-brain/tests/integration/test_3_3_multi_flow_integration.py` (`3.3#21` split worker Compose assertions)
