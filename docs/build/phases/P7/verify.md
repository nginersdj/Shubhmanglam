# Phase P7 Verification Report (Re-verification post `3.2c-fix1`)

Phase P7: **NEEDS FIXES**

No files were modified.

---

## Summary of Checks Run

| Check | Command / Method | Result |
| :--- | :--- | :--- |
| Git scope & cleanliness | `git status --short`; `git diff --stat 1bb3d2b..523009d -- pyproject.toml uv.lock docker-compose.yml .env.example libs/ tools/ infra/ services/{media-storage,llm,orders-payments,astrology-kundli,voice-speech}/` | **PASS** (zero edits outside `services/conversation-brain/` and `docs/`; working tree only has parent's `M docs/build/state.json`) |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | **PASS** (`OK: 120 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | **PASS** (`OK`, waves 1–10) |
| `make lint` (recreated `.venv`) | `make lint` (`uv run ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports`) | **PASS** (`All checks passed!`, `610 files already formatted`, `Success: no issues found in 452 source files`, `Contracts: 12 kept, 0 broken.`) |
| `conversation-brain` full suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | **PASS** (`130 passed, 1 warning in 14.83s`; aggregate coverage **91%**; per-file: `birth_collection_service.py` 79%, `config_rules.py` 73%) |
| P0–P5 regression suite | `uv run pytest libs/ tools/ services/{media-storage,llm,orders-payments,astrology-kundli,voice-speech}/tests -q` | **PASS** (`340 passed in 68.65s`; all 32 previously `rc=127` SSD1-shebang tests now pass) |
| `infra/` regression suite (standalone) | `uv run pytest infra/ -q` | **PASS** (`10 passed in 19.29s`) |
| Running P1–P5 container health | `curl /healthz` & `/readyz` on `:8007`, `:8003`, `:8006`, `:8005`, `:8002` (before and `/readyz` after `infra/` suite) | **PASS** (all 5 healthy, HTTP `200`) |
| Empty-DB Alembic migration + `conversation-brain` health | Temp DB `db_brain_p7v2_*`, `python -m alembic upgrade head`, `create_app()` lifespan `/healthz` + `/readyz`, dropped | **PASS** (`0001_initial_brain_schema` applied; `200 {'status': 'ok'}`, `200 {'status': 'ready'}`) |
| In-process P3→P7 callback flow + `delivery-status` caller check | `HttpConversationBrainCallbackClient` (`orders-payments`) → `conversation-brain` `create_app()` over `ASGITransport` + temp Postgres 18 DB (`payment.confirmed` `manual_admin` + dedup + `delayed_flow_jobs.payload_json.pre_payment_confirmed=False`, `credits.released` `admin_refund` `hold_id=None`, `delivery-status` `403` for `orders-payments` / `200` for `messaging-gateway`) | **PASS** (`scheduled` → `deduplicated` → `notified`, `2` outbound gateway messages, `403`/`200` enforced) |
| Live read-only P7→P1/P3/P4 client smoke test (zero external providers) | `HttpAstrologyClient.resolve_location` (`Jaipur`, `Aurangabad` on `:8005`), `HttpMediaClient.check_media_info` (404 on `:8007`), `HttpOrdersClient.get_catalog_offers` (on `:8006`) | **PASS** (Jaipur `exact`, Aurangabad `ambiguous` 2 candidates, media `not_found`, 3 packs returned) |

*Total automated tests run and passing:* **480 passed, 0 failed** (`130` `conversation-brain` + `340` `libs/tools/P1-P5` + `10` `infra`).
*Provider safety check:* Running containers report `RAZORPAY_MODE=real`, `PROKERALA_MODE=real`, `LLM_PROVIDER_MODE=real`, `BOLNA_MODE=real`, `NAVANA_MODE=real`, `LOCAL_VOICE_MODE=fake`. No external-provider endpoints were called.
*Skip/xfail audit:* Zero `skip`/`xfail` markers found in `services/conversation-brain/tests/`.

---

## Status of Previous `P7/verify.md` Findings

| Previous Item | Status | Evidence |
| :--- | :---: | :--- |
| Finding #1 — Interactive button payload & `message_type="interactive"` | **RESOLVED** | `build_interactive_buttons` / `precautionary_buttons` (`domain/probing_rules.py:227-247`), `_readback_buttons` (`birth_collection_service.py:868-875`), language switch buttons (`process_turn_use_case.py:510-523`), and `msg_type = "interactive"` guard (`process_turn_use_case.py:385-393`) match `messaging-gateway.yaml` `InteractiveButtonsPayload`. Verified by `test_3_2c_fix1_01`. |
| Finding #2 — `bootstrap.py` HTTP timeouts (`llm_http`, `astro_http`) | **RESOLVED** | `bootstrap.py:196` sets `astro_http` to `25.0s`; `bootstrap.py:206` sets `llm_http` to `130.0s`. Verified by `test_3_2c_fix1_02`. *(Minor note: `SharedHttpClient` has no per-call timeout override, so interactive LLM calls inherit `130.0s` while `llm` enforces `45s` server-side.)* |
| Finding #3 — Family profile reading hold leak | **PARTIALLY RESOLVED** | Dead `handle_family_profile_reading_hold` was removed and `POST_OVERVIEW` turns route cleanly through `ReadingOrchestrator` (verified by `test_3_2a_7`, `test_3_2a_16`, `test_3_2c_fix1_03`). **However, two defects remain** when traversing the real `PROBING` confirmation path or `pre_payment_confirmed=True` post-payment path — see Integration Findings #1 and #2 below. |
| Finding #4 — `DelayedFlowUseCase` / `start_post_payment_reading` skips precautionary notice | **RESOLVED** | `payment_confirmed_use_case.py:141` persists `"pre_payment_confirmed": False`; `delayed_flow_use_case.py:136-199` propagates it to `paid_probe_timeout` and `start_post_payment_reading`; `reading_orchestrator.py:1318-1360` sends precautionary buttons with `0` hold when `False`. Verified by `test_3_2c_fix1_04`, `test_3_2c_fix1_05`, and live temp-DB P3→P7 run. |
| Finding #5 — Non-Part-1 `caller_release` paths omit `notified_released_holds` | **RESOLVED** | `_record_and_release_hold` (`reading_orchestrator.py:1536-1553`) is reused across LLM refusal (`:709`), ceiling abort (`:755`), Part 1 `Failed` (`:1190`), and `_release_and_apologize` (`:1564`). Verified by `test_3_2c_fix1_06`. |
| Finding #6 — LOW cleanups (`service_order_id`, `error.message`, compaction correlation, `/v1/callbacks/delivery-status` caller check, UTR log redaction) | **RESOLVED** | `orders_client.py:166-175`, `gateway_client.py:62-80`, `compaction_service.py:76` (`pass_correlation=True`), `api/router.py:130` (`_require_caller(caller_service, "messaging-gateway")`), and `test_3_2c_fix1_10` all pass. |
| Human Check #1 — Recreate `.venv` on SSD2 (`3.2c-fix1#11`) | **RESOLVED** | `.venv/bin/{pytest,mypy,lint-imports,alembic}` now use `#!/bin/sh` wrappers; `make lint` and all 480 tests pass with zero `SSD1` errors. |
| Human Check #2 — Backfill `DECISIONS.md` | **RESOLVED** | `D-050` through `D-055` are recorded in `docs/tech/DECISIONS.md`. |

---

## Requirement / Acceptance Test Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `REQ-CONV-010`, `011` / `conversation-brain#7` | `test_3_2a_1a`..`6`, `13`, `15`, `16`, `test_3_2c_fix1_01` | PASS |
| `REQ-CONV-012` / `conversation-brain#8` | `test_3_2a_7`, `test_3_2a_16`, `test_3_2c_fix1_03` | **FAIL (real-flow defect)** — all 3 tests manually seed `stage=FlowStage.POST_OVERVIEW`; real confirmation sets `FlowStage.PROBING`, where `handle_probing_turn` sends `action_type="initial_overview"` (Finding #1) |
| `REQ-CONV-014` / `conversation-brain#16` | `test_3_2a_10`, `11`, `17`, `test_3_2c_fix1_08` | PASS |
| `REQ-CONV-016` / `conversation-brain#9` | `test_3_2b_1`, `2`, `15` | PASS |
| `REQ-CONV-017` / `conversation-brain#18` | `test_3_2b_7`..`11`, `14`..`16`, `test_3_2c_fix1_02` | PASS |
| `REQ-CONV-018` / `conversation-brain#11` | `test_3_2c_13`, `15`, `16`, `18`, `test_3_2c_fix1_04`, `05` | **FAIL (family-profile edge case)** — `start_post_payment_reading(..., pre_payment_confirmed=True)` fails with HTTP `400` on already-unlocked non-`self` family profiles (Finding #2) |
| `REQ-CONV-019` / `conversation-brain#10` | `test_3_2b_3`..`6`, `13`, `16`, `test_3_2c_14`, `19`, `test_3_2c_fix1_01`, `06` | PASS |
| `REQ-CONV-020` / `conversation-brain#24` | `test_3_2c_06`..`10`, `20`, `test_3_2c_fix1_10` | PASS |
| `REQ-CONV-022` / `conversation-brain#12` | `test_3_2a_8`, `17`, `test_3_2c_fix1_01` | PASS |
| `REQ-CONV-023`, `026` / `conversation-brain#13` | `test_3_2c_01`..`05`, `17` | PASS |
| `REQ-CONV-025` / `conversation-brain#14` | `test_3_2a_9`, `14`, `17` | PASS |
| `3.2c-fix1#01`..`#11` (`conversation-brain#fix1`) | `test_3_2c_fix1_unit.py`, `test_3_2c_fix1_contract.py`, `test_3_2c_fix1_integration.py`, plus `make lint` & full suite | PASS (with residual Findings #1–#3 uncovered by those cases) |

---

## Integration Findings

1. **HIGH — New confirmed family profiles pass through `FlowStage.PROBING`, where `handle_probing_turn` hardcodes `action_type="initial_overview"` (billing & unlock bypass)**
   - **Evidence:**
     - `services/conversation-brain/src/conversation_brain/application/birth_collection_service.py:182-218,687` (`handle_new_family_profile` → confirmation) sets `state.stage = FlowStage.PROBING` for non-`self` family profiles just like `self`.
     - `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:837-846` calls `self._reading_orchestrator.handle_probing_turn(...)` when `state.stage == FlowStage.PROBING`.
     - `services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py:201-208` unconditionally returns `ReadingExecutionRequest(..., action_type="initial_overview", ...)`.
     - `services/orders-payments/src/orders_payments/adapters/db/defaults.py:57,117` prices `initial_overview` at `1` credit and `profile_unlock_and_reading` at `2` credits; `services/orders-payments/src/orders_payments/application/hold_use_case.py:291-300` only unlocks profiles for `profile_unlock_and_reading`.
     - `test_3_2a_7`, `test_3_2a_16`, and `test_3_2c_fix1_03` all missed this because they manually seeded `stage=FlowStage.POST_OVERVIEW`, bypassing `birth_collection_service.py:687`.
   - **Impact:** In real end-to-end execution (`conversation-brain.md` §13 AT #8, `REQ-CONV-012`), a newly confirmed daughter/spouse/parent profile finishes probing, skips the precautionary notice (`is_paid = req.action_type != "initial_overview"` at `reading_orchestrator.py:554`), reserves `initial_overview` (1 credit instead of 2), and never records the profile unlock in `orders-payments`.
   - **Suggested fix:** In `handle_probing_turn`, when `profile.relationship != "self"`, do **not** emit `action_type="initial_overview"`. Either run entitlement check (`_resolve_requested_action(profile)` → `_resolve_entitled_action(ent, ...)`) and send precautionary notice (`AWAITING_PRECAUTIONARY_CONFIRM`, 0 hold) before reserving `profile_unlock_and_reading`/`deep_question`, and add an integration test starting from `handle_new_family_profile` → birth confirm (`FlowStage.PROBING`) → probing stop → precautionary confirm → `reserve_hold`. *(Confirm with user if durable probing should remain before the precautionary notice for new family profiles — consistent with `D-014`.)*

2. **MEDIUM — `start_post_payment_reading(..., pre_payment_confirmed=True)` sends `profile_unlock_and_reading` even for already-unlocked family profiles (HTTP `400` from `orders-payments`)**
   - **Evidence:**
     - `services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py:1315` sets `requested_action = _resolve_requested_action(profile)` (`"profile_unlock_and_reading"` for any `profile.relationship != "self"`).
     - `reading_orchestrator.py:1318-1335` only calls `check_entitlement` and `_resolve_entitled_action(ent, requested_action)` inside `if not pre_payment_confirmed:`.
     - `reading_orchestrator.py:1375-1384` passes `action_type=requested_action` directly to `execute_reading(...)` when `pre_payment_confirmed=True`.
     - `services/orders-payments/src/orders_payments/application/hold_use_case.py:291-300` strictly rejects `POST /v1/holds` with `action_type="profile_unlock_and_reading"` on an already-unlocked profile: `InvalidInputError("Profile {profile_id} is already unlocked; use deep_question instead")` (HTTP `400`).
   - **Impact:** Any post-payment reading with `pre_payment_confirmed=True` on an already-unlocked family profile fails permanently with `400` from `orders-payments`.
   - **Suggested fix:** Resolve `action_type` via `check_entitlement` + `_resolve_entitled_action(ent, requested_action)` on the `pre_payment_confirmed=True` branch as well before calling `execute_reading(...)` (and add a contract/integration test against `orders-payments` semantics).

3. **LOW — Minor observations (consider bundling into fix pass)**
   - `reading_orchestrator.py:754-769`: on `abort_state["reason"] == "hold_expired"`, skipping `_record_and_release_hold` still sends an in-turn apology (`"Aapke koi credits nahi kate hain..."`), while `CreditsReleasedUseCase` (`credits_released_use_case.py:59`) only suppresses `caller_release` — so the user can receive 2 notices when `orders-payments` emits `credits.released` (`hold_expired`).
   - `reading_orchestrator.py:1330-1335`: when `pre_payment_confirmed=False` and `check_entitlement` fails, the exception is silently swallowed and `credits_required` defaults to `1` (wrong for a locked family profile requiring `2` credits).
   - `reading_orchestrator.py:1352-1359`: post-payment precautionary `send_message` omits `turn_id` (valid per `messaging-gateway.yaml` where `turn_id` is nullable).
   - `bootstrap.py:206` / `libs/shared/src/shared/http_client.py`: `llm_http` applies `130.0s` globally with no per-call `50.0s` interactive override (`llm` enforces `45s` server-side `request_ceiling_sec`).
   - `services/conversation-brain/tests/contract/test_3_2c_fix1_contract.py:239`: mock test `3.2c-fix1#07(a)` passes `action_type="profile_edit"`, whereas `orders-payments` `DirectSpendRequest` enforces `Literal["post_confirm_edit", "profile_unlock"]` (production code at `birth_collection_service.py:422` correctly passes `"post_confirm_edit"`).
   - Individual module coverage: `birth_collection_service.py` is `79%` and `config_rules.py` is `73%` (aggregate `domain + application` coverage passes at `91%`).

---

## Unapproved Choices

- None. All P7 diffs (`1bb3d2b..523009d`) stay strictly within `services/conversation-brain/` and `docs/`, add zero dependencies, and record every locked-test edit (`D-050`–`D-055`) in `docs/tech/DECISIONS.md`.

---

## Not Checked

1. **Live `conversation-brain` Docker container** — not yet wired into `docker-compose.yml` (scheduled for `P8` task `3.3`).
2. **Live real-provider endpoints** (`POST /v1/kundlis`, `POST /v1/payments/start`, `POST /v1/generate`, `POST /v1/tts`) — intentionally skipped because running P2–P5 containers are in `real` provider mode.

---

## Human Checks

1. Once `3.2c-fix2` (and `P8`/`P9`) are complete, run a live-provider sanity check covering a real reading end-to-end (Prokerala → LLM → TTS → WhatsApp interactive buttons), including adding a new family profile through birth confirmation and probing.

---

## Proposed DAG Changes

- **New fix task `3.2c-fix2` in phase `P7`:**
  - `depends_on`: `["3.2c-fix1"]`
  - `folders`: `["services/conversation-brain/"]`
  - `read`: `["docs/tech/services/conversation-brain.md", "docs/tech/contracts/api/orders-payments.yaml", "docs/tech/DECISIONS.md", "docs/build/phases/P7/verify.md"]`
  - Scope: Fix Integration Findings #1 (`handle_probing_turn` routing non-`self` family profiles through entitlement check + precautionary notice + `profile_unlock_and_reading`/`deep_question`, never `initial_overview`) and #2 (`start_post_payment_reading(..., pre_payment_confirmed=True)` checking `check_entitlement` / `_resolve_entitled_action` before `execute_reading`), plus optional LOW cleanups (#3: `hold_expired` duplicate-notice handling, entitlement failure handling in `start_post_payment_reading`). Add integration tests covering the real `handle_new_family_profile` → confirm (`FlowStage.PROBING`) → reading path and `pre_payment_confirmed=True` on an already-unlocked family profile.
- **Update task `3.3` (`P8`):** change `depends_on` from `["3.2c-fix1"]` to `["3.2c-fix2"]`.
- **Tasks to mark `stale`:** None (`P0`–`P6` code and shared contracts were not modified).
- **Phase P7 status:** Keep `in_progress` until `3.2c-fix2` completes and re-verification passes.
