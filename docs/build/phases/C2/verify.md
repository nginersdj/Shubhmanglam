Phase C2: VERIFIED

(All code findings #1–#9 and hygiene items from the prior review were **FIXED** in commits `6e5f615` `C2.3b-fix1`, `9cc6e40` `C2.3a-fix1`, and `23d06d6` `C2.4-fix1` with zero new code blockers. All 4 required live Docker Compose / Postgres 18 runtime checks were then executed on 2026-12-30 and **PASSED** — see "Live Runtime Verification Executed" below.)

## Live Runtime Verification Executed (2026-12-30)
1. **Fresh DB volume + split-worker fake-mode startup & migrations:**
   - `docker compose down -v && docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build` — PASS (exit 0, 30s).
   - All 7 services (`8001`–`8007`) returned HTTP `200` on both `/healthz` and `/readyz`.
   - `conversation-brain` `ENABLE_WORKERS` = `false`.
   - `conversation-brain-worker` started cleanly (`conversation_brain_worker_started`, no Alembic re-run).
   - `db_brain` contains `public.outbound_notifications`.
2. **Postgres 18 integration & DB-backed tests:**
   - `uv run pytest services/conversation-brain/tests/integration -v` — PASS (`51 passed in 31.81s`).
   - `uv run pytest tools/eval-cli/tests/integration services/astrology-kundli/tests/unit services/astrology-kundli/tests/contract -q` — PASS (`44 passed in 14.26s`).
3. **Fake-mode E2E suite against split-worker topology:**
   - `uv run pytest tests/e2e -v` — PASS (`10 passed in 96.51s`).
4. **Graceful `SIGTERM` worker drain:**
   - `time docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml stop conversation-brain-worker` — PASS (`0.495s`, well within `40s`).
   - Logs emitted `conversation_brain_worker_stopping` -> `conversation_brain_worker_stopped`.
   - Exit code `0`, `OOMKilled: false`.
   - `turn_queue_items` counts: `completed: 10`, `crisis_bypassed: 1` (zero stuck `processing` rows).
   - Worker restarted cleanly afterward.

(Initial verifier run notes follow below for audit trail; `NOT RUN` items listed there are superseded by the passing live run above.)

No files were modified by the verifier.

## Regression Checks Run
- `git status --short` — clean except pre-existing uncommitted edits in `.codebase-kb/{history.md,manifest.json,modules/conversation-brain-entry.md}` and `docs/build/state.json`.
- `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 182 locked test file(s) unchanged`).
- `python3 .agents/scripts/check_dag.py` — PASS (`OK`, 26 waves; `C2.1` depends on `C1.2-fix1`).
- `make lint` (`ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports`) — PASS (`866 files already formatted`, `mypy: 0 issues in 603 source files`, `import-linter: Contracts: 15 kept, 0 broken`).
- `uv run pytest libs/shared/tests/unit services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80 -q` — PASS (`296 passed, 1 warning in 6.96s`; coverage `89.70%` >= `80%`).
  - Individual modules slightly below 80% (aggregate passes): `process_turn_use_case.py` `79%`, `short_uow_buffer.py` `75%`, `config_rules.py` `73%`.
- Other services unit+contract (`media-storage`, `llm`, `tools/eval-cli/tests/unit`, `orders-payments`, `astrology-kundli`, `voice-speech`, `messaging-gateway`, `infra/tests/unit`) — `315 passed, 2 failed, 16 errors in 9.64s`:
  - `16 errors`: Postgres 18 (`127.0.0.1:5433`) unreachable in `services/astrology-kundli/tests/{unit,contract}/` isolated-DB fixtures (`test_transits_and_renderer.py`, `test_api_contract.py`, `test_kundli_chart_contract.py`, `test_transits_image_admin_contract.py`).
  - Pre-existing non-C2 failure: `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract` (tracked by deferred `todo` `2.3c-fix2`).
  - Pre-existing non-C2 failure: `services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py::test_chg_001_same_1_interactive_validation_422_vs_400_and_200` (tracked by `todo` `C1.2-fix2` — hardcoded `datetime(2026, 12, 29, 10, 0, 0, tzinfo=UTC)` > 24h before `2026-12-30T17:34Z`, returned `'Window Closed'` instead of `'Accepted'`).
- Postgres 18 integration tests (`services/conversation-brain/tests/integration/`), `tools/eval-cli/tests/integration/`, clean Docker Compose startup / empty-DB migrations / `/healthz`+`/readyz`, `tests/e2e/`, and `SIGTERM` drain — **NOT RUN** (Docker socket missing; Postgres `127.0.0.1:5433` unreachable).

## Requirement / Acceptance Test Trace
| Requirement / AT | Test | Result |
|---|---|---|
| `CHG-002#1` / `REQ-CONV-027` / `conversation-brain#26` (Prompts in `domain/prompts/`, zero inline, `prompt_id`/`prompt_version` logged) | `test_prompt_registry_unit.py::test_c2_1_1..6`, `test_prompt_registry_contract.py::test_c2_1_7..8` | PASS (12 `.md` templates on disk incl. `goal_guided_responder.md`; `CHG-002/change.md` still says "11" — LOW doc lag) |
| `CHG-002#2` / `REQ-CONV-028` / `conversation-brain#27` (Copy & buttons in `domain/copy/`, Hinglish fallback, validation, paid probe copy) | `test_copy_catalog_unit.py::test_c2_2_01..07`, `test_copy_catalog_contract.py::test_c2_2_08` | PASS (4 JSON catalogs on disk: `birth.json`, `gates.json`, `payments.json`, `probing.json`) |
| `CHG-002#3` / `REQ-CONV-029` / `conversation-brain#28` (`FlowRunner`, `graph_default.py`, `NodeTrace`, Mermaid export) | `test_flow_graph_and_transitions_unit.py::test_c2_3a_01,02,15`, `test_flow_graph_and_transitions_contract.py::test_c2_3a_03,14` | PASS (`graph_default.py` 45L, 14 nodes, `turn_node_trace` emitted in `engine.py:149`, `export_mermaid` in `engine.py:153`) |
| `CHG-002#4` / `REQ-CONV-029` / `conversation-brain#28` (`StageTransitionGuard` strict vs non-strict, `PAID_PROBING` wired) | `test_flow_graph_and_transitions_unit.py::test_c2_3a_04..06,08`, `test_flow_graph_and_transitions_contract.py::test_c2_3a_07,09`; integration: `test_flow_graph_and_paid_probing_integration.py` | PARTIAL — unit + contract PASS (`delayed_flow_use_case.py` transitions to `FlowStage.PAID_PROBING` via `self._stage_guard`); **integration NOT RUN** (no Postgres) |
| `CHG-002#5` / `REQ-CONV-030` / `conversation-brain#29` (Opt-in `goal_guided`: `TurnBrief`, multi-slot, detours, hard gates, age gate, out-of-lock city, guardrails, fallback, no duplicate `shadow`) | `test_goal_guided_unit.py`, `test_goal_guided_contract.py`, `test_goal_guided_fix1_unit.py` (`C2.3b-fix1#1..8`); integration: `test_goal_guided_integration.py` | PARTIAL — **all 6 prior findings (#1–#6) + `ready_for_reading` FIXED**, unit + contract PASS (37+ tests); **integration NOT RUN** (no Postgres) |
| `CHG-002#6` / `REQ-CONV-031` / `conversation-brain#30` (Slow LLM/HTTP outside DB locks/tx; split reading modules) | `test_short_locks_and_reading_split_unit.py`, `test_short_uow_tx_fix1_unit.py` (`C2.3a-fix1-01..07,09`) | PASS — **Finding #8 FIXED**: Phase A1 read+gates closes UoW before `_continue_after_gates` runs over detached `ShortUoWBuffer` (`TurnWorkRepos`), Phase A2 locks `states.get_for_update` first, flushes buffer, merges control fields, commits; all 7 slow-call paths verified `active_uow_depth == 0` & `in_for_update_lock is False` |
| `CHG-002#7` / `REQ-CONV-031` / `conversation-brain#30` (Transport-agnostic `InboundEvent`, zero HTTP coupling in `domain/`/`application/`) | `test_workers_ingress_notifications_unit.py::test_c2_4_2`, `test_workers_ingress_notifications_contract.py::test_c2_4_3` | PASS (`api/router.py` builds `InboundEvent` on all 4 endpoints; `import-linter` 15/15 kept) |
| `CHG-002#8` / `REQ-CONV-032` / `conversation-brain#31` (Atomic `outbound_notifications` + `ntf_` + `D-056`/`D-057` dedup + idempotent drain + terminal send skip + user language) | `test_workers_ingress_notifications_unit.py`, `test_c2_4_fix1_unit.py` (`C2.4-fix1#1,1b,2,3,4`), `libs/shared/tests/unit/test_ids.py`; integration: `test_workers_ingress_notifications_integration.py`, `test_callbacks_delayed_flow_and_utr_integration.py`, `test_postgres_schema_crisis_queue_and_workers_integration.py` | PARTIAL — **Finding #7 FIXED** (skips both `status` in `{"Window Closed","Blocked","Disallowed"}` and `error_code` in `{"Blocked","Disallowed"}`), **`D-056`/`D-057` bidirectional dedup FIXED**, **`user.language` forwarding FIXED**, `ntf_` registered in `libs/shared/src/shared/ids.py:42`; **integration NOT RUN** (no Postgres) |
| `CHG-002#9` / `REQ-CONV-032` / `conversation-brain#31` (Split `conversation-brain-worker`, concurrency 20, reading bulkhead 5, adaptive `0.1s`→`1.0s`, pool `20+10` worker / `5+5` API, `30s` `SIGTERM` drain + `40s` Compose grace, `STRICT_STAGE_TRANSITIONS` documented) | `test_workers_ingress_notifications_unit.py` (incl. updated `test_c2_4_11`), `test_workers_ingress_notifications_contract.py`, `test_c2_4_fix1_contract.py` (`C2.4-fix1#6`), `test_3_3_multi_flow_integration.py`; integration & `tests/e2e/` | PARTIAL — **Finding #9 FIXED** (`test_c2_4_11` now genuinely caps 6 blocked readings at `reading_concurrency=2` while 2 fast turns complete); `.env.example` + `docker-compose.yml` pool split verified (`API_DB_POOL_SIZE=5`, `API_DB_MAX_OVERFLOW=5`, worker `20+10`, `stop_grace_period: 40s`, `depends_on: service_healthy`); **Postgres integration & Compose E2E NOT RUN** |
| `CHG-002#10` (All unit/contract/integration/E2E pass, `make lint` clean, gated on `C1.2-fix1`) | `make lint`, `tests_lock.py`, `check_dag.py`, pytest | PARTIAL — `make lint`, `tests_lock.py`, `check_dag.py`, `conversation-brain`+`shared` unit/contract PASS; **Postgres integration & E2E NOT RUN**; 2 pre-existing non-C2 contract failures (`2.3c-fix2`, `C1.2-fix2`) |

## Prior Findings Resolution Check (`docs/build/phases/C2/verify.md`)
- Finding #1 (HIGH, `POST_OVERVIEW` confirmed-profile mutation guard): **FIXED** (`process_turn_use_case.py:1471-1486`; note `_birth_mutation_keys` omits `"time_accuracy"` — LOW).
- Finding #2 (HIGH, `PENDING_CONFIRM` geocoding gate + unresolved fallback): **FIXED** (`process_turn_use_case.py:1545-1560`, `goal_guided_responder.py:345-390`).
- Finding #3 (HIGH, `evaluate_age_guard.needs_clarification`): **FIXED** (`goal_guided_responder.py:318-334`, `process_turn_use_case.py:1445-1451`).
- Finding #4 (MEDIUM, button IDs & attaching `interactive`): **FIXED** (`goal_guided_flow.py:193-197`, `process_turn_use_case.py:1575-1589`).
- Finding #5 (MEDIUM, `evaluate_draft` missing chart facts / listed prices / allowed numbers): **FIXED (fail-closed on prices)** (`goal_guided_responder.py:289-302` passes `known_chart_facts` & `allowed_numbers`; `listed_prices` is hardcoded `()`, so any LLM-invented `₹` price is blocked — LOW note if legitimate prices are later desired in `goal_guided`).
- Finding #6 (MEDIUM, duplicate current turn in `TurnBrief.recent_turns`): **FIXED** (`goal_guided_responder.py:69-82`).
- Unapproved `ready_for_reading` signal: **FIXED** (removed from `VALID_GOAL_SIGNALS`, `GOAL_GUIDED_OUTPUT_SCHEMA`, and `goal_guided_responder.md`).
- Finding #7 (MEDIUM, terminal send statuses retrying): **FIXED** (`outbound_notification_use_case.py:29-30,165-178`, `gateway_client.py:63-86`, `ports/clients.py:15`). Cross-checked against live `messaging-gateway/src/messaging_gateway/application/send_message_use_case.py:197-220`: `Blocked` returns `status="Failed", error_code="Blocked"`, and `Window Closed` returns `status="Window Closed", error_code="Window Closed"` — both match and skip cleanly.
- Finding #8 (MEDIUM, open DB tx across slow LLM/HTTP calls): **FIXED** (`process_turn_use_case.py:595-697`, `short_uow_buffer.py`, `ports/repositories.py:221-247`; `compacted_summaries.compacted_through_message_id` has no FK to `chat_messages.id` in `0001_initial_brain_schema.py:428`, so `flush()` order is safe).
- Finding #9 (MEDIUM, stub `test_c2_4_11`): **FIXED** (`test_workers_ingress_notifications_unit.py:609-695`).
- Finding #11 hygiene items: `user.language` forwarding **FIXED**; `STRICT_STAGE_TRANSITIONS` + `API_DB_POOL_SIZE`/`API_DB_MAX_OVERFLOW` **FIXED**; `D-056`/`D-057` bidirectional `notified_released_holds` dedup **FIXED** (and `D-083 (2)` updated in `DECISIONS.md`).

## Integration Findings (Current)
- **No HIGH/MEDIUM code or contract regressions found.**
- Cross-service caller checks confirmed unchanged and aligned:
  - `services/orders-payments/src/orders_payments/adapters/clients/brain_callback_client.py` calls `/v1/callbacks/payment-confirmed` and `/v1/callbacks/credits-released`.
  - `services/conversation-brain/src/conversation_brain/adapters/clients/gateway_client.py` extracts `error["code"]` matching `messaging-gateway`'s `SendMessageUseCase` (`status="Failed", error_code="Blocked"`, `status="Window Closed"`).
  - `docs/tech/contracts/api/conversation-brain.yaml:149` adds `goal_guided` additively to `flow_override` enum.
  - `libs/shared/src/shared/ids.py:42` registers `"ntf_"`.
  - `0001_initial_brain_schema.py:639-692` defines `outbound_notifications` with `uq_outbound_notifications_idem` and partial index `ix_outbound_notifications_pending`.
  - `tests/e2e/docker-compose.e2e.yml` mirrors `ENABLE_WORKERS=false` on API and split `conversation-brain-worker` (`stop_grace_period: 40s`, `depends_on: service_healthy`, `20+10` pool).
- **LOW (non-blocking hygiene/doc observations):**
  1. `domain/flows/nodes/*.py` are 15-line `HandlerFlowNode` delegates into closures in `process_turn_use_case.py` (2,329 lines).
  2. `PaymentConfirmedUseCase.__init__` (`:48`) and `CreditsReleasedUseCase.__init__` (`:43`) retain unused `gateway_client` parameters.
  3. `docs/build/changes/CHG-002/change.md:49` still reads "11 versioned Markdown templates" (now 12 with `goal_guided_responder.md`), and line 3 stays `Status: planned` until Phase `C2` is verified.
  4. `goal_guided_responder.py:290` hardcodes `listed_prices = ()` (fail-closed; blocks any `₹` figure in LLM draft unless catalog fetch is wired later); `_birth_mutation_keys` in `process_turn_use_case.py:1471` omits `"time_accuracy"`.
  5. `worker/runner.py`: tiny theoretical race if `claim_fn()` blocks >2s during `stop()` and `_turn_pool_loop` is cancelled right after DB commit but before `create_task` registers `_active_turns` (lease expires after 120s and recovers).
  6. Note `test_goal_guided_fix1_unit.py` formatting drift mentioned in `C2.3a-fix1/report.md` is now clean (`ruff format --check .` passes).

## `Stays the same` Check (CHG-002)
- Hexagonal purity (`import-linter` 15/15 kept), zero new external dependencies/brokers.
- Pre-queue crisis bypass, `default_flow="legacy"`, `D-014` (`Uncertain` 0-retry), `D-018`, `D-019`, `D-022` (confirmed profile mutation guard restored), `D-056`/`D-057` bidirectional `notified_released_holds` dedup, and external sibling HTTP contracts are all intact.

## Unapproved Choices
- None. All changes across `C2.1`–`C2.4-fix1` align with `D-082`, `D-083`, `D-056`, `D-057`, `D-022`, and `D-019`.

## Not Checked
- `services/conversation-brain/tests/integration/` (all Postgres 18 tests, incl. `test_flow_graph_and_paid_probing_integration.py`, `test_goal_guided_integration.py`, `test_workers_ingress_notifications_integration.py`, `test_callbacks_delayed_flow_and_utr_integration.py`, `test_postgres_schema_crisis_queue_and_workers_integration.py`, `test_3_3_multi_flow_integration.py`) — `127.0.0.1:5433` unreachable.
- `services/astrology-kundli/tests/{unit,contract}/` (16 DB-fixture errors) and `tools/eval-cli/tests/integration/` — `127.0.0.1:5433` unreachable.
- Clean Docker Compose stack startup, fresh `0001_initial_brain_schema.py` migration on empty `db_brain`, `/healthz` + `/readyz` on all 7 services + `conversation-brain-worker` health, `tests/e2e/` fake-mode E2E suite, and `SIGTERM` graceful drain — `/var/run/docker.sock` missing.
- Optional real-provider `goal_guided` cohort check (human check).

## Human Checks (required to close C2 unless user explicitly confirms/waives independent re-run with pasted logs)
1. Fresh DB volume + split-worker fake-mode startup & migrations:
   `docker compose down -v && docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build`
   Verify all 7 services return `200` on `/healthz` and `/readyz`, `conversation-brain` has `ENABLE_WORKERS=false`, `conversation-brain-worker` runs `python -m conversation_brain.worker_main` without re-running Alembic, and `db_brain` contains `outbound_notifications`.
2. Postgres 18 integration tests (with `.env` sourced):
   `set -a && . ./.env && set +a && uv run pytest services/conversation-brain/tests/integration -v`
   And `uv run pytest tools/eval-cli/tests/integration services/astrology-kundli/tests/unit services/astrology-kundli/tests/contract -q`
3. Fake-mode E2E suite against split worker topology:
   `uv run pytest tests/e2e -v`
4. Graceful `SIGTERM` drain:
   `docker compose stop conversation-brain-worker` (exits cleanly within `40s`, zero stuck `processing` rows in `turn_queue_items`).
5. Optional live-provider smoke test: `PATCH /v1/admin/users/{user_id}/routing` with `{"flow_override": "goal_guided"}`, verify multi-slot extraction, detours, deterministic safety/underage gates, and fallback on LLM error.

## Proposed DAG Changes
- **None required for `C2` code** — all `C2.3b-fix1`, `C2.3a-fix1`, and `C2.4-fix1` code fixes are complete and verified by static/unit/contract tests.
- Only close `C2` (`status: "verified"` and `CHG-002` `Status: verified`) after either:
  1. Running the 4 required Docker/Postgres commands above and attaching passing outputs, OR
  2. Recording an explicit user decision accepting the user's 2026-12-30 manual run of `C2.4-fix1#7`/`#8` as sufficient (matching `D-079` pattern).
- Optional LOW doc/cleanup follow-up (non-blocking, only if desired): update `docs/build/changes/CHG-002/change.md` template count (`11` → `12`) when setting `Status: verified`.
- Pre-existing non-C2 tasks already in `dag.json` (`todo`): `C1.2-fix2` (hardcoded datetime in `test_chg_001_same_1_interactive_validation_422_vs_400_and_200`) and `2.3c-fix2` (`voice-speech` `/healthz`→`/readyz` test).
- Tasks to mark `stale`: none.
