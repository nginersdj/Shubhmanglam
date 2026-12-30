# Task C2.4-fix1 Test Cases

**Phase:** `C2` (`CHG-002`)
**Task:** `C2.4-fix1` — Fix terminal send status skip, real ReadingBulkhead test, language/env/pool hygiene & re-verify DB/E2E
**Requirements:** `REQ-CONV-032`
**Acceptance Tests:** `CHG-002#8`, `CHG-002#9`, `CHG-002#10`, `conversation-brain#31`
**Sources:** `docs/build/phases/C2/verify.md` (Findings #7, #9, #11), `docs/build/changes/CHG-002/change.md`, `docs/tech/DECISIONS.md` (`D-014`, `D-056`, `D-057`, `D-082`, `D-083`), `docs/tech/services/conversation-brain.md`

---

## Case List

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
|------|-------------------------------------------|-------|-------|------|------|
| `C2.4-fix1#1` | `CHG-002#8`, `REQ-CONV-032`, `conversation-brain#31`, `D-083` (4), `C2/verify.md` Finding #7 | unit | A pending `outbound_notifications` row where `check_reachability` returns `reachable=True`, but `send_message` races and returns `status="Window Closed"` (and parametrized for `"Blocked"`, `"Disallowed"`) | `OutboundNotificationUseCase.run_due_items()` drains the row | Row is immediately marked `status="skipped_unreachable"` (`attempts` incremented once, `next_attempt_at=None` / no retry scheduled), zero error alerts are emitted, and a second drain does not resend |
| `C2.4-fix1#2` | `CHG-002#8`, `D-014`, `D-083` (4) (*Stays the same*) | unit | A pending `outbound_notifications` row where `send_message` returns `status="Uncertain"` | `OutboundNotificationUseCase.run_due_items()` drains the row | Row is marked `status="delivered"` with 0 retries and an Ops alert is emitted; `is_opted_out=True` still skips as `skipped_unreachable` |
| `C2.4-fix1#3` | `CHG-002#8`, `REQ-CONV-032`, `D-056`, `D-057` (*Stays the same*) | unit | `CreditsReleasedUseCase` handles `caller_release` and `timeout_auto_release` for the same `hold_id` | Both callbacks run | `notified_released_holds` deduplicates bidirectionally so only one `outbound_notifications` row is enqueued |
| `C2.4-fix1#4` | `CHG-002#8`, `C2/verify.md` Finding #11 (`user.language`) | unit | A pending `outbound_notifications` row for a user whose stored `language` is `"hindi"` or `"english"` (and another with `"hinglish"` / `None`) | `OutboundNotificationUseCase.run_due_items()` renders the notification body | `render_reply(...)` is invoked with the user's stored `language` (falling back cleanly to Hinglish when unpopulated or user missing) |
| `C2.4-fix1#5` | `CHG-002#9`, `REQ-CONV-032`, `conversation-brain#31`, `D-082`, `C2/verify.md` Finding #9 | unit | `BrainWorkerRunner` (or `ReadingBulkhead`) configured with `turn_worker_concurrency=8`, `reading_concurrency=2` and 6 queued heavy reading turns plus 2 fast non-reading turns | Worker processes turns concurrently using fake async turn handlers that record active concurrency via `asyncio.Event`/barrier | Peak concurrent reading count never exceeds `2` (`reading_concurrency`), and both fast non-reading turns finish while the heavy readings are still blocked inside the bulkhead (no starvation) |
| `C2.4-fix1#6` | `CHG-002#9`, `CHG-002#10`, `D-082`, `D-083`, `C2/verify.md` Finding #11 | contract | `.env.example` and `docker-compose.yml` | Contract test parses `.env.example` and `docker-compose.yml` | `.env.example` documents `STRICT_STAGE_TRANSITIONS`; `docker-compose.yml` keeps `conversation-brain` with `ENABLE_WORKERS: "false"` and right-sized API pool (`DB_POOL_SIZE` default `< 20`, e.g., `5`, `DB_MAX_OVERFLOW` `5`) while `conversation-brain-worker` retains `DB_POOL_SIZE: ${DB_POOL_SIZE:-20}`, `DB_MAX_OVERFLOW: ${DB_MAX_OVERFLOW:-10}`, `stop_grace_period: 40s`, and `depends_on: conversation-brain (service_healthy)` |
| `C2.4-fix1#7` | `CHG-002#8`, `CHG-002#9`, `CHG-002#10`, `conversation-brain#31`, `C2/verify.md` Not Checked | integration | Local Postgres 18 (`db_brain`) running on `127.0.0.1:5433` | `uv run pytest services/conversation-brain/tests/integration -v` | All `conversation-brain` integration tests pass (including `test_workers_ingress_notifications_integration.py`, `test_callbacks_delayed_flow_and_utr_integration.py`, `test_postgres_schema_crisis_queue_and_workers_integration.py`, `test_flow_graph_and_paid_probing_integration.py`, `test_goal_guided_integration.py`, `test_3_3_multi_flow_integration.py`) |
| `C2.4-fix1#8` | `CHG-002#9`, `CHG-002#10`, `C2/verify.md` Human Checks #1, #3, #4 | human | Host with Docker daemon and Postgres 18 available | 1. Run `docker compose down -v && docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build`. 2. Check `/healthz` and `/readyz` on all 7 services return `200`, `conversation-brain` has `ENABLE_WORKERS=false`, `conversation-brain-worker` runs `python -m conversation_brain.worker_main`, and `db_brain` has `outbound_notifications`. 3. Run `uv run pytest tests/e2e -v`. 4. Run `docker compose stop conversation-brain-worker` and confirm exit within `40s` with no stuck `processing` rows in `turn_queue_items`. | All 7 services healthy, split worker topology verified, fake-mode E2E suite passes, graceful `SIGTERM` drain leaves no stuck rows |

---

## Locked Tests to Update

| Locked Test File | Test Function | Old Assertion | New Assertion | Why |
|------------------|---------------|---------------|---------------|-----|
| `services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py` | `test_c2_4_11_worker_runner_reading_bulkhead_prevents_starvation` | Only checks `"reading_concurrency" in BrainWorkerRunner.__init__.__code__.co_varnames` and `_require_attr("conversation_brain.worker.runner", "ReadingBulkhead")` | Actually runs concurrent async readings (`> reading_concurrency`) alongside fast non-reading turns and asserts peak reading concurrency `<= reading_concurrency` and fast turns finish without blocking (`C2.4-fix1#5`) | `C2/verify.md` Finding #9: existing test does not exercise runtime bulkhead behavior |

*(New unit tests for `C2.4-fix1#1`, `C2.4-fix1#4`, and contract test for `C2.4-fix1#6` will be added to `services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py` and `services/conversation-brain/tests/contract/test_workers_ingress_notifications_contract.py`, or a dedicated `test_c2_4_fix1_*.py` pair to avoid touching unrelated locked assertions—see approval note below.)*

---

## Stays the Same Checks
- `make lint` (`ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports` 15/15 contracts) passes with zero violations.
- `python3 .agents/scripts/tests_lock.py check` passes.
- `python3 .agents/scripts/check_dag.py` passes.
- `D-014` (`Uncertain` 0-retry), `D-056`/`D-057` (`notified_released_holds` bidirectional dedup), and `ENABLE_WORKERS=false` on API container stay intact.

---

## Locked Test Files (`tests_written`)
- `services/conversation-brain/tests/unit/test_c2_4_fix1_unit.py` (`C2.4-fix1#1`, `C2.4-fix1#2`, `C2.4-fix1#3`, `C2.4-fix1#4`)
- `services/conversation-brain/tests/unit/test_workers_ingress_notifications_unit.py` (updated `test_c2_4_11_worker_runner_reading_bulkhead_prevents_starvation` for `C2.4-fix1#5`)
- `services/conversation-brain/tests/contract/test_c2_4_fix1_contract.py` (`C2.4-fix1#6`)

### Initial Red/Green Run Summary
- `test_c2_4_fix1_1` (`Window Closed`, `Blocked`, `Disallowed`): **FAILED** (retries with `status=pending` instead of `skipped_unreachable`)
- `test_c2_4_fix1_2` (*Stays the same*): **PASSED** (`Uncertain` 0-retry + warning alert; opt-out skips)
- `test_c2_4_fix1_3[caller_release-timeout_auto_release]`: **FAILED** (enqueued 2 notifications instead of 1 — `caller_release` did not record `hold_id` in `notified_released_holds` before subsequent `timeout_auto_release`)
- `test_c2_4_fix1_3[timeout_auto_release-caller_release]`: **PASSED**
- `test_c2_4_fix1_4` (`hindi`, `english`, `hinglish`, `None`): **FAILED** (`render_reply` called with `language=None` instead of user's stored language / `"hinglish"`)
- `test_c2_4_11` (`C2.4-fix1#5`): **PASSED** (`ReadingBulkhead` already caps active readings at `2` while both fast turns finish without blocking)
- `test_c2_4_fix1_6`: **FAILED** (`.env.example` missing `STRICT_STAGE_TRANSITIONS`)
