Phase P8: NEEDS FIXES

No files were modified by the verifier (`git status --short` still shows only the pre-existing `M docs/build/state.json`).

## Re-verification of Previous `docs/build/phases/P8/verify.md` Items

| Previous Finding | Re-verify Status | Evidence |
| :--- | :--- | :--- |
| Finding #1 (HIGH): 3 `structured_json` calls to `llm` omit `output_schema` | **FIXED IN CODE (container stale)** | `_CONV_V2_OUTPUT_SCHEMA` (`process_turn_use_case.py:97-105`), `_LIVE_AGENT_OUTPUT_SCHEMA` (`shadow_trial_runner.py:19-30`), and `_QUALITY_JUDGE_OUTPUT_SCHEMA` (`shadow_trial_runner.py:32-41`) are passed on all 3 calls and pass `llm_service.domain.rules.validate_generate_request` + `clean_and_validate_structured_json`. `docs/tech/contracts/api/llm.yaml:43-46` documents the requirement. Running `:8004` container still runs pre-`3.3-fix1` image (`1e06c9a`). |
| Finding #2 (HIGH): Unwired P8 domain logic & dropped `conv_v2` birth fields | **PARTIAL — REGRESSION (`time_accuracy` `422`)** | All 6 `conv_v2` fields now persist and a `self` profile is created when absent, **but** `_apply_verified_conv_v2_fields` (`process_turn_use_case.py:197-199`) forces `profile.time_accuracy = acc_val.strip().lower()` (`"exact"`/`"approximate"`), breaking `astrology-kundli`'s strict `Literal["Exact", "Approximate"]` contract (HTTP `422`). `should_skip_readback_on_estimate` and `evaluate_conv_v2_stop_condition` are called (`lines 1280, 1285`) but only write `live_sheet_json` flags with zero consumers (`D-059` deferred). `evaluate_legacy_prechecks` is called (`line 976`) before Mind Pass, hardcodes `has_paid_credits=False`, and `resend_payment_link` claims to resend a link without sending one (`D-059` deferred). Mind Pass empathy (on `BIRTH_COLLECTION`), `_extract_inline_memory_facts` persistence (via `merge_memory_facts` dedup+14-cap), and confirmed-profile angry ack (`line 1430`) are fixed. `not profile_is_confirmed and state.stage == FlowStage.PROBING` remains at `line 1443` (report notes removing it hijacked 12 P7 tests). |
| Finding #3 (MEDIUM): `ShadowTrialRunner` UoW, gating, guardrails, actions, fallback, alerts | **MOSTLY FIXED (`D-059` deferrals remain)** | Outside turn DB UoW (`process_turn_use_case.py:488-555`, verified by `test_3_3_fix1_09`). Skips `PROBING` and `conv_v2` (`lines 751-756`, `test_3_3_fix1_10`). `alert_sink` wired and `shadow_trial_llm_error`/`conv_v2_llm_error` emitted (`test_3_3_fix1_12`). `save_memory_fact` persisted via `merge_memory_facts`; unknown actions dropped & logged; other 3 `_SAFE_ACTION_TYPES` (`city_pick`, `update_live_sheet`, `set_language`) logged as not applied. `agent_trial_flow.py:66` uses `mind_pass_fallback_text` for both `live` and `lead`. **Still deferred (`D-059`):** `ProcessTurnUseCase` does not forward `recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`, or `mind_pass_fallback_text`; outbound `chat_messages.content_text` and `interactive.body.text` are not updated after `live`/`lead` replacement. |
| Finding #4 (LOW): Alert category, metrics, cost key, assertions, `llm.yaml` | **FIXED IN CODE (container stale)** | `priority_gates.py:351` unified to `"angry_human_request"` (`test_3_3_fix1_15`). `admin_user_use_case.py:197-201` adds `shadow_trial_logs` counts by `trial_mode` (`test_3_3_fix1_14`), though live `:8004/v1/admin/metrics` lacks it until rebuilt. `ShadowTrialRunner` reads `estimated_cost_usd_micros` (`test_3_3_fix1_16` asserts `4200` + `latency_ms=310`). `llm.yaml` updated (`test_3_3_fix1_04`). `test_3_3_fix1_08`/`15` cover Mind Pass & post-6h assertions missing from `test_3_3_20`. |
| Unapproved Choice #1: Missing `DECISIONS.md` entry for `3.3` locked-test edits | **NOT FIXED** | `D-058` and `D-059` cover `3.3-fix1`, but `docs/tech/DECISIONS.md` still has **no** `D-` entry for Task `3.3` Rounds 1–2 locked-test edits (`test_3_3_multi_flow_{unit,integration,contract}.py`). |
| Unapproved Choice #2: Deferred QR items without `DECISIONS.md` | **RECORDED (`D-059`)** | `D-059` explicitly defers `#1`, `#2`, `#4` consumers, `#5`, `#6` (`time_accuracy` casing), and `#8/#9` refactors "to follow-up before enabling live `agent_trial`/`conv_v2` traffic". Note: `#6` is actually a hard cross-service HTTP `422` break, not cosmetic. |

## Checks Run

| Check | Command / Method | Result |
| :--- | :--- | :--- |
| Git status & diff | `git status --short`; `git log -n 5 --oneline`; `git diff --stat 1e06c9a..6e415a0`; `git diff --stat 205ab6c..6e415a0` | **PASS** (clean except pre-existing `M docs/build/state.json`; `3.3-fix1` touches only `services/conversation-brain/`, `docs/tech/contracts/api/llm.yaml`, `docs/tech/DECISIONS.md`, `docs/build/`) |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | **PASS** (`OK: 129 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | **PASS** (`OK`, waves 1–12) |
| Workspace lint / types / imports | `make lint` (`ruff check`, `ruff format --check`, `mypy`, `lint-imports`) | **PASS** (`All checks passed!`, `635 files already formatted`, `467 source files` clean, `Contracts: 12 kept, 0 broken.`) |
| `conversation-brain` suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` | **PASS** (`180 passed, 1 warning in 23.10s`; aggregate coverage **91.24%**; `process_turn_use_case.py` 88%, `shadow_trial_runner.py` 92%, `birth_collection_service.py` 79%, `config_rules.py` 73%) |
| P0–P5 + `infra/` full regression | `uv run pytest libs/ tools/ services/media-storage/tests services/llm/tests services/orders-payments/tests services/astrology-kundli/tests services/voice-speech/tests infra/ -q` | **PASS** (`350 passed in 90.42s`) |
| Skip/xfail marker scan | `grep -rn -E "pytest\.mark\.(skip|xfail)" services/conversation-brain/tests/` | **PASS** (`NO_SKIP_OR_XFAIL`) |
| Schema validation vs `llm_service` rules | Python check calling `validate_generate_request` + `clean_and_validate_structured_json` with `_CONV_V2_OUTPUT_SCHEMA`, `_LIVE_AGENT_OUTPUT_SCHEMA`, `_QUALITY_JUDGE_OUTPUT_SCHEMA` against `default_task_profiles()` | **PASS** (all 3 valid; `max_in=60000`, `json_valid=True`, `err=None`) |
| Empty-DB Alembic migration | Temp DB `db_brain_p8_reverify_*`, `alembic upgrade head`, schema check, dropped | **PASS** (`alembic rc: 0`; 15 tables including `shadow_trial_logs` with all 12 spec columns) |
| Docker Compose config & container health | `docker compose config --quiet`; `docker compose ps`; `/healthz` + `/readyz` on `:8002`–`:8007` (and `/readyz` re-check after `infra/`) | **PASS** (`COMPOSE_CONFIG_OK`; all 6 healthy & HTTP `200`) |
| Container freshness vs `3.3-fix1` commit | `git log -n 3 --format="%h %ai %s"` vs `docker inspect shubhmanglam-start-conversation-brain-1` + live `GET http://localhost:8004/v1/admin/metrics` | **FAIL** — `6e415a0` committed `2026-12-26T22:25:22Z`, container built `2026-12-26T21:40:52Z` (from `1e06c9a`); live `/v1/admin/metrics` returns `{"turn_queue":{},"crisis_checkin_jobs":{}}` (missing `shadow_trial_logs`) |
| Provider modes | `docker compose exec` env check | Safe: `LLM_PROVIDER_MODE=real`, `RAZORPAY_MODE=real`, `PROKERALA_MODE=real`, `BOLNA_MODE=real`, `NAVANA_MODE=real`, `LOCAL_VOICE_MODE=fake`. **Zero real-provider calls executed.** |

*Total automated tests passing:* **530 passed, 0 failed** (`180 + 350`).

## Requirement / AT Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `REQ-CONV-002` (flow routing precedence) | `test_3_3_01_flow_routing_precedence`, `test_3_3_17_admin_routing_contract` | **PASS** |
| `REQ-CONV-003`, `REQ-CONV-013` / `conversation-brain#17` (Legacy 6-stage, pre-checks, side-talk, Mind Pass) | `test_3_3_02`..`07`, `test_3_3_20`, `test_3_3_fix1_07`, `test_3_3_fix1_08`, `test_3_3_fix1_15` | **PARTIAL** — Unit/integration pass, but `evaluate_legacy_prechecks` runs before Mind Pass, hardcodes `has_paid_credits=False`, and `resend_payment_link` sends no link (`D-059` deferred `#5`); empathy prefix only wraps `BIRTH_COLLECTION` (`process_turn_use_case.py:1002`); `test_3_3_20` itself remains weak (covered by `3.3-fix1#08`/`#15`). |
| `REQ-CONV-004` / `conversation-brain#15` (`conv_v2` eligibility, anti-hallucination, estimate skip read-back, stop rules, Legacy fallback) | `test_3_3_08`..`11`, `test_3_3_19`, `test_3_3_fix1_01`, `test_3_3_fix1_05`, `test_3_3_fix1_06`, `test_3_3_fix1_12` | **FAIL (CROSS-SERVICE CONTRACT)** — `output_schema` & 6-field persistence fixed in code, but `time_accuracy` is lowercased (`"exact"`/`"approximate"`), causing HTTP `422` at `astrology-kundli` `POST /v1/kundlis` (and locked into `test_3_3_fix1_05:193`). `skip_readback` and `stop_reason` are write-only in `live_sheet_json` with no stage/confirmation transition consumers (`D-059` deferred `#4`). |
| `REQ-CONV-005` / `conversation-brain#15` (`agent_trial` `shadow`/`live`/`lead`, guardrails, non-blocking errors) | `test_3_3_12`..`16`, `test_3_3_19`, `test_3_3_fix1_02`, `test_3_3_fix1_03`, `test_3_3_fix1_09`..`13`, `test_3_3_fix1_16` | **PARTIAL (CONTAINER STALE + `D-059` DEFERRALS)** — `output_schema`, out-of-UoW execution, `PROBING`/`conv_v2` gating, error alerts, `estimated_cost_usd_micros`, `save_memory_fact` persistence, and `live`/`lead` fallback text pass. `ProcessTurnUseCase` does not yet forward guardrail context/`mind_pass_fallback_text` or update DB `chat_messages`/`interactive` body after `live`/`lead` replacement (`D-059` deferred `#1`, `#2`). |
| `conversation-brain#fix3` (`3.3-fix1#01`–`#16`) | `test_3_3_fix1_{contract,unit,integration}.py` | **PASS (16/16 automated; `#17` human pending P9)** |
| `P8/card.md` Done Criteria (`#1`–`#25` + healthy container) | `conversation-brain` suite + Docker `:8004` | **FAIL (STALE CONTAINER)** — `180/180` pass locally, `:8004` is healthy, **but** `:8004` runs the pre-`3.3-fix1` image (`1e06c9a`). |

## Integration Findings

1. **HIGH — `conv_v2` persists lowercase `time_accuracy` (`"exact"`/`"approximate"`), causing 100% HTTP `422` against `astrology-kundli` `POST /v1/kundlis`**
   - **Evidence:**
     - `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:197-199`: `profile.time_accuracy = acc_val.strip().lower()`.
     - Forwarded verbatim by `reading_orchestrator.py:960` and `birth_collection_service.py:651` to `POST /v1/kundlis`.
     - `docs/tech/contracts/api/astrology-kundli.yaml:62` specifies `enum: [Exact, Approximate]`; `services/astrology-kundli/src/astrology_kundli/api/schemas.py:42` enforces `Literal["Exact", "Approximate"]`; `domain/validation.py:60` raises invalid input; `adapters/db/models.py:41` enforces `CHECK (time_accuracy IN ('Exact', 'Approximate'))`.
     - `conversation-brain`'s own `domain/birth_rules.py:709` and `adapters/clients/fakes.py:647` also check exact-case `time_accuracy == "Approximate"`, and `conversation-brain.md` §4.2 documents `Exact`, `Approximate`.
     - Locked test `services/conversation-brain/tests/integration/test_3_3_fix1_integration.py:193` erroneously asserts `assert prof.time_accuracy == "exact"`.
   - **Suggested fix:** Normalize `time_accuracy` in `_apply_verified_conv_v2_fields` to canonical `"Exact"` / `"Approximate"` (rejecting/ignoring unrecognized values), record a `D-` approval to unlock & update `test_3_3_fix1_05`, and add a contract test verifying the canonical value against `astrology-kundli.yaml`.

2. **HIGH — Running `conversation-brain` Docker container (`:8004`) is stale (built before `3.3-fix1`)**
   - **Evidence:**
     - Commit `6e415a0` (`3.3 fix1`) timestamp: `2026-12-27 03:55:22 +0530` (`2026-12-26T22:25:22Z`).
     - Container `shubhmanglam-start-conversation-brain-1` created: `2026-12-26T21:40:52.83947186Z` (from `1e06c9a`).
     - Live `GET http://localhost:8004/v1/admin/metrics` returned `{"schema_version":"1.0","status":"Success","data":{"turn_queue":{},"crisis_checkin_jobs":{}},"error":null,"trace_id":"trc_verify_p8_metrics"}` (missing `shadow_trial_logs`).
   - **Suggested fix:** Rebuild and restart `conversation-brain` (`docker compose build conversation-brain && docker compose up -d --no-build conversation-brain`) and re-probe `/readyz` and `/v1/admin/metrics` to confirm `shadow_trial_logs` is present.

3. **MEDIUM — `D-059` deferred runtime gaps & pre-check ordering**
   - **Evidence:**
     - `process_turn_use_case.py:489-496`: `ProcessTurnUseCase` does not forward `recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`, or `mind_pass_fallback_text` to `ShadowTrialRunner.run(...)` (`D-059` deferred `#1`).
     - `process_turn_use_case.py:543-552, 781-795`: `chat_messages` outbound row stores the Legacy reply before `ShadowTrialRunner` replaces `downstream_reply.text` in `live`/`lead` mode; `interactive.body.text` is not updated (`D-059` deferred `#2`).
     - `process_turn_use_case.py:1280-1297`: `skip_readback` and `stop_reason` are written to `live_sheet_json` with zero consumers in `src/` to transition `profile.confirmation_status = "confirmed"` (`conversation-brain.md` §6.6, §7.2) or advance `state.stage` (`D-059` deferred `#4`).
     - `process_turn_use_case.py:975-984`: `evaluate_legacy_prechecks` runs before `_maybe_handle_legacy_side_talk_and_mind_pass` (so an angry message matching incomplete-year or resend-link skips Mind Pass anger alert/memory), hardcodes `has_paid_credits=False`, and `resend_payment_link` claims a link is resent without sending one (`D-059` deferred `#5`).
   - **Suggested fix:** Either include these in `3.3-fix2` now or keep them explicitly gated off (`default_flow="legacy"`, `agent_trial_mode="off"`) until a tracked pre-live task completes them.

4. **LOW — Minor leftovers & hygiene**
   - `process_turn_use_case.py:1443` retains `not profile_is_confirmed and state.stage == FlowStage.PROBING` (unreachable in real flows; `3.3-fix1/report.md` noted removing it broke 12 P7 tests).
   - `process_turn_use_case.py:1002` attaches Mind Pass empathy prefix only when `state.stage == FlowStage.BIRTH_COLLECTION`.
   - `test_3_3_fix1_14` seeds `ShadowTrialLog(id="stl_test_001")` instead of `shd_*` (production uses `shd_`).
   - `docs/tech/contracts/api/conversation-brain.yaml:231` lists `OperatorIdHeader` (`required: false`) on `/v1/admin/metrics` while `shared.auth.verify_admin_api_key` requires `X-Operator-Id` (`403` when missing).
   - Other `3` `_SAFE_ACTION_TYPES` (`city_pick`, `update_live_sheet`, `set_language`) are logged as `shadow_trial_action_not_applied`.

## Unapproved Choices

1. **Missing `DECISIONS.md` entry for Task `3.3` Rounds 1–2 locked-test edits:** `docs/build/phases/P8/3.3/report.md` records unlocking, editing, and re-locking `test_3_3_multi_flow_unit.py`, `test_3_3_multi_flow_integration.py`, and `test_3_3_multi_flow_contract.py`, and no `D-` entry exists in `docs/tech/DECISIONS.md` (unlike `D-043`, `D-045`–`D-049`, `D-051`–`D-056`, `D-058`).
*(No unapproved dependencies or edits outside `3.3`/`3.3-fix1` folders were found.)*

## Not Checked

1. **Real-provider `conv_v2` / `agent_trial` end-to-end `llm` calls** — intentionally skipped because running `llm` uses `LLM_PROVIDER_MODE=real`.
2. **Live `conversation-brain` container running `3.3-fix1` code** — container `:8004` is pre-`3.3-fix1`; verifier does not rebuild/restart containers or edit files.
3. **Clean-volume full `docker compose up` from scratch** — `postgres` and P1–P5 containers were already running; empty-DB `alembic upgrade head` was verified on a brand-new temp DB (`db_brain_p8_reverify_*`).
4. **Live `messaging-gateway` & WhatsApp inbound/outbound flow** — out of scope until `P9`.

## Human Checks

1. Confirm whether `3.3-fix2` should stay minimal (fix `time_accuracy` casing + `test_3_3_fix1_05` + rebuild `:8004` + retroactive `3.3` `DECISIONS.md` entry) or also pull in the `D-059` deferred runtime items (`#1`, `#2`, `#4` consumers, `#5`).
2. Retroactively approve and record the Task `3.3` Rounds 1–2 locked-test edits in `docs/tech/DECISIONS.md`.
3. After `3.3-fix2` and `P9` (`messaging-gateway`) are built, test real-provider `conv_v2` birth collection (confirming `Exact`/`Approximate` succeeds on `POST /v1/kundlis` with no `422` from `llm` or `astrology-kundli`), `agent_trial_mode="shadow"` logging non-zero cost in `shadow_trial_logs`, and Legacy worried side-talk empathy + stage preservation on WhatsApp.

## Proposed DAG Changes

- **Add task `3.3-fix2`** in phase **`P8`**:
  - `depends_on`: `["3.3-fix1"]`
  - `folders`: `["services/conversation-brain/", "docs/tech/contracts/api/conversation-brain.yaml"]`
  - Scope (minimum to verify `P8`):
    1. Canonicalize `time_accuracy` in `_apply_verified_conv_v2_fields` to `"Exact"` / `"Approximate"` (matching `astrology-kundli.yaml:62`, `api/schemas.py:42`, `domain/validation.py:60`, `birth_rules.py:709`), update locked `test_3_3_fix1_05` under a new `D-` entry, and add a contract check against `astrology-kundli`'s enum.
    2. Rebuild and restart `conversation-brain` (`:8004`) via Docker Compose and confirm `GET /v1/admin/metrics` returns `shadow_trial_logs` alongside `turn_queue` and `crisis_checkin_jobs`.
    3. Retroactively record the Task `3.3` locked-test edit approval in `docs/tech/DECISIONS.md` (and optionally fix LOW `OperatorIdHeaderRequired` in `conversation-brain.yaml:231` and `stl_test_001` → `shd_test_001` in `test_3_3_fix1_14`).
    4. *(Optional, per user decision on `D-059`)*: pull in `D-059` deferred items `#1` (guardrail context & fallback forwarding), `#2` (`chat_messages` / `interactive` body update on `live`/`lead`), `#4` (`skip_readback` / `stop_reason` state transitions), and `#5` (pre-check ordering, real `has_paid_credits`, actual payment link resend).
- **Update task `5.1` (`P10`):** add `"3.3-fix2"` to `depends_on`.
- **Stale tasks:** None (`P0`–`P7` services are unaffected; `P9` has not started).
- **Phase state:** Keep `P8` as `in_progress` until `3.3-fix2` is committed, `:8004` is rebuilt, `DECISIONS.md` is updated, and `P8` is re-verified.
