# Phase P8 Verification Report

**Verdict:** `NEEDS FIXES`

No files were modified by the verifier (working tree still has only the pre-existing `M docs/build/state.json`).

---

## Summary of Checks Run

| Check | Command / Method | Result |
| :--- | :--- | :--- |
| Git scope & cleanliness | `git status --short`; `git diff --stat 205ab6c..1e06c9a` | **PASS** (commit `1e06c9a` touches only `services/conversation-brain/`, `docker-compose.yml`, `docs/build/`) |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | **PASS** (`OK: 126 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | **PASS** (`OK`, waves 1–11) |
| Workspace lint / types / boundaries | `make lint` (`ruff check`, `ruff format --check`, `mypy`, `lint-imports`) | **PASS** (`All checks passed!`, `628 files already formatted`, `464 source files` clean, `Contracts: 12 kept, 0 broken.`) |
| `conversation-brain` suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` | **PASS** (`164 passed, 1 warning in 18.78s`; aggregate coverage **91.33%**; `birth_collection_service.py` 79%, `config_rules.py` 73%) |
| P0–P5 full regression suite | `uv run pytest libs/ tools/ services/media-storage/tests services/llm/tests services/orders-payments/tests services/astrology-kundli/tests services/voice-speech/tests -q` | **PASS** (`340 passed in 70.58s`) |
| `infra/` standalone regression suite | `uv run pytest infra/ -q` | **PASS** (`10 passed in 19.33s`) |
| Docker Compose config + build + boot | `docker compose config --quiet`; `docker compose build conversation-brain`; `docker compose up -d --no-build --no-recreate conversation-brain` | **PASS** (`COMPOSE_CONFIG_OK`; image built in `8.1s`; `conversation-brain` **healthy** on `:8004`) |
| Health endpoints (all 6 built services) | `curl /healthz` & `/readyz` on `:8002`, `:8003`, `:8004`, `:8005`, `:8006`, `:8007` (and `/readyz` re-check after `infra/`) | **PASS** (all 6 HTTP `200`; `:8004` returns `{"status":"ok"}` / `{"status":"ready"}`) |
| Empty-DB Alembic migration | Temp DB `db_brain_p8_verify_*`, `alembic upgrade head`, schema check, dropped | **PASS** (rc `0`; 15 tables created including `shadow_trial_logs` with all 12 spec columns) |
| Live admin API probe (`:8004`) | `GET /v1/admin/config`, `GET /v1/admin/metrics` with `X-Admin-Api-Key` + `X-Operator-Id` | **PASS** (`200 Success`; default runtime config seeded; metrics returns `turn_queue`, `crisis_checkin_jobs`) |
| Cross-container smoke test (read-only) | From `conversation-brain` container → `astrology-kundli` (`resolve_location(query="Jaipur")`), `media-storage` (`check_media_info` missing ID), `orders-payments` (`get_catalog_offers`), `llm`/`voice-speech` `/readyz`; and `orders-payments` → `conversation-brain:8004/readyz` | **PASS** (`match_type='exact'`, `status='not_found'`, `offers=3`, `llm/voice/brain ready`) |
| Live `conversation-brain` → `llm` `structured_json` contract probe | `HttpLlmClient.generate` with `task_type="live_agent"` & `"quality_judge"`, `expected_output_format="structured_json"`, `output_schema=None` (rejected before kill-switch/budget/provider calls) | **FAIL** — both rejected with `Invalid Input / Limit Exceeded: output_schema is required when expected_output_format is structured_json` |

*Total automated tests passing:* **514 passed, 0 failed** (`164 + 340 + 10`). Zero `pytest.mark.skip`/`xfail` markers found in `services/conversation-brain/tests/`.
*Provider safety:* Running containers report `LLM_PROVIDER_MODE=real`, `RAZORPAY_MODE=real`, `PROKERALA_MODE=real`, `BOLNA_MODE=real`, `NAVANA_MODE=real`, `LOCAL_VOICE_MODE=fake`. No external-provider call was executed. (The 2 negative `output_schema=None` probes stopped at `validate_generate_request` with `reconcile_budgets=False`, leaving 2 `invalid_input` audit rows in `db_llm.llm_usage_logs` under `trace_id LIKE 'trc_p8_verify_%'`.)

---

## Requirement / AT Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `REQ-CONV-002` (flow routing precedence) | `test_3_3_01_flow_routing_precedence`, `test_3_3_17_admin_routing_contract` | **PASS** |
| `REQ-CONV-003`, `REQ-CONV-013` / `conversation-brain#17` (Legacy 6-stage, pre-checks, side-talk, Mind Pass empathy/memory/6h anger alert) | `test_3_3_02`..`07`, `test_3_3_20` | **PARTIAL (GAPS)** — Unit tests pass on pure functions, **but** `evaluate_legacy_prechecks` is never called in `src/`; `process_turn_use_case.py` never passes `extracted_facts` to `evaluate_mind_pass`, never prepends empathy on non-side-talk birth-collection turns, and `test_3_3_20` only asserts `gw.sent_messages[-1].text is not None` (no empathy/fact-extraction/post-6h assertion). `test_3_3_04` only hits lines 1134–1140 by seeding `PROBING` with `profile=None` (unreachable in real flow). |
| `REQ-CONV-004` / `conversation-brain#15` (`conv_v2` eligibility, anti-hallucination, estimate skip read-back, stop conditions, Legacy fallback) | `test_3_3_08`..`11`, `test_3_3_19` | **FAIL (LIVE CONTRACT)** — `_try_conv_v2_turn` omits `output_schema` (100% `422` against live `llm:8003`). Also drops verified `birth_date`, `birth_time`, `raw_birthplace`, `relationship`, `time_accuracy` (saves only `display_name`, skipping if `active_profile_id is None`). `should_skip_readback_on_estimate` and `evaluate_conv_v2_stop_condition` are never called in `src/`. |
| `REQ-CONV-005` / `conversation-brain#15` (`agent_trial` `shadow`/`live`/`lead`, `persona_guardrails`, non-blocking errors) | `test_3_3_12`..`16`, `test_3_3_19` | **FAIL (LIVE CONTRACT)** — `ShadowTrialRunner.run` omits `output_schema` on both `live_agent` and `quality_judge` (100% `422` against live `llm:8003`). Runs inside DB UoW transaction, executes on `PROBING`/`conv_v2` turns, drops `trial_res.actions`, omits guardrail context args (`recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`) & `mind_pass_fallback_text`, and emits no `AlertSink` alert on errors. |
| `P8/card.md` Done Criterion: `conversation-brain#1`–`#25` + healthy container | Full `services/conversation-brain/tests` + Docker Compose `:8004` | **PASS** (164/164 tests pass, container healthy on `:8004`, though `#15`/`#17` have the live integration gaps above) |

---

## Integration Findings

1. **HIGH — All 3 P8 `structured_json` calls to `llm` omit required `output_schema` (100% runtime `422`)**
   - **Evidence:**
     - `services/llm/src/llm_service/domain/rules.py:100-103` enforces `InvalidInputError("output_schema is required when expected_output_format is structured_json")`.
     - Omitted at:
       - `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:989-999` (`_try_conv_v2_turn`, `live_agent`)
       - `services/conversation-brain/src/conversation_brain/application/shadow_trial_runner.py:107-117` (`live_agent`)
       - `services/conversation-brain/src/conversation_brain/application/shadow_trial_runner.py:148-161` (`quality_judge`)
     - (Compare P7 calls `llm_scripture_adapter.py:58` and `reading_orchestrator.py:1753`, which correctly pass `output_schema`.)
     - Live probe from `conversation-brain` container to `http://llm:8003/v1/generate` confirmed both `live_agent` and `quality_judge` fail with `LlmError / Invalid Input / Limit Exceeded`.
   - **Impact:** In real deployment, `conv_v2` falls back to `legacy` on 100% of turns, and `agent_trial` (`shadow`/`live`/`lead`) fails 100% of the time (with `live`/`lead` also failing `quality_judge`).
   - **Suggested fix:** Define JSON Schemas (`_CONV_V2_SCHEMA`, `_LIVE_AGENT_SCHEMA`, `_QUALITY_JUDGE_SCHEMA`) and pass `output_schema=...` in all 3 calls. Add contract tests validating each schema/request against `llm_service` rules (and optionally update `docs/tech/contracts/api/llm.yaml` to note `output_schema` is mandatory for `structured_json`).

2. **HIGH — Unwired P8 domain logic & dropped verified `conv_v2` birth fields**
   - **Evidence:**
     - `grep` across `services/conversation-brain/src/` shows zero call sites for `evaluate_legacy_prechecks` (`domain/flows/legacy_flow.py:129`), `should_skip_readback_on_estimate` (`domain/flows/conv_v2_flow.py:97`), and `evaluate_conv_v2_stop_condition` (`domain/flows/conv_v2_flow.py:102`).
     - `_try_conv_v2_turn` (`process_turn_use_case.py:1012-1025`) only writes `profile.display_name` (and does nothing if `user.active_profile_id is None`); verified `birth_date`, `birth_time`, `raw_birthplace`, `relationship`, and `time_accuracy` are discarded.
     - `process_turn_use_case.py:1134-1140` (`not profile_is_confirmed and state.stage == FlowStage.PROBING`) is unreachable in real conversations because `PROBING` requires a confirmed profile; line 1124 likewise skips angry-user ack when `profile_is_confirmed` is `True`.
     - `process_turn_use_case.py:1070-1076` calls `evaluate_mind_pass(..., turn_kind="normal")` without `extracted_facts`, so long-term memory never gains new facts at runtime, and worried non-side-talk turns in `BIRTH_COLLECTION` receive no empathy prefix.
   - **Suggested fix:** Wire `evaluate_legacy_prechecks`, full verified `conv_v2` profile field persistence (creating a `self` profile when absent), `should_skip_readback_on_estimate`, `evaluate_conv_v2_stop_condition`, Mind Pass `extracted_facts`/empathy attachment, and fix the `not profile_is_confirmed` guard on `PROBING`/angry ack in `3.3-fix1` (or obtain explicit user approval to defer specific sub-items in `DECISIONS.md`).

3. **MEDIUM — `ShadowTrialRunner` executes inside the Postgres UoW, on `PROBING`/`conv_v2` turns, without guardrails context, actions, fallback text, or `AlertSink` alerts**
   - **Evidence:**
     - `process_turn_use_case.py:329-384, 553-578` invokes `ShadowTrialRunner.run(...)` inside `async with self._uow_factory() as uow:`, holding the DB transaction open across up to 2 sequential `llm` calls (`live_agent` + `quality_judge`, up to 2×`45s` ceiling).
     - Gate condition (`reply is not None and reply.text and reading_req is None and agent_trial_mode in {"shadow", "live", "lead"}`) also runs on `PROBING` turns (violating `prds/04` §4.1.C *"leaving structured probes and full readings untouched"*) and on `conv_v2` turns (causing double `live_agent` calls when `conv_v2` + `shadow` are both enabled, visible in `test_3_3_19`).
     - `ProcessTurnUseCase` does not pass `recent_bot_replies`, `known_chart_facts`, or `mind_pass_fallback_text`; `ShadowTrialRunner` does not pass `listed_prices` or `allowed_numbers` (and `persona_guardrails.py:88` skips `"invented_number"` when `allowed_numbers` is empty).
     - `trial_res.actions` in `live`/`lead` mode are ignored.
     - Neither `ShadowTrialRunner` nor `_try_conv_v2_turn` emits an `AlertSink` warning on LLM errors (`conversation-brain.md` §6.7 / `3.3#14`).
   - **Suggested fix:** Move `shadow` LLM execution outside the UoW (persist `shadow_trial_logs` in a short separate UoW, or async non-blocking task), skip `PROBING` (and clarify `conv_v2` vs `agent_trial` gating), pass guardrail context + `mind_pass_fallback_text`, emit `AlertSink` warnings on `shadow`/`conv_v2` errors, and wire safe `live`/`lead` actions (or record explicit deferral in `DECISIONS.md`).

4. **LOW — Contract, metrics, alert-category & test-assertion hygiene**
   - `priority_gates.py:341` emits alert category `"human_help_requested"` while `process_turn_use_case.py:1086` emits `"angry_human_request"` (cooldown timestamp `last_angry_alert_at` is shared).
   - `admin_user_use_case.py:193-199`: `GET /v1/admin/metrics` omits `shadow_trial_logs` counts (despite `conversation-brain.yaml:223` summary *"Conversation & shadow trial metrics"*).
   - `test_3_3_13` uses fixture key `"cost_usd_micros"` instead of `llm.yaml`/`HttpLlmClient`'s `"estimated_cost_usd_micros"` and only asserts `>= 0`.
   - `test_3_3_20` does not assert empathy prefix, extracted fact persistence, or post-6h re-alert through `ProcessTurnUseCase`.
   - `domain/flows/__init__.py` is docstring-only (`resolve_effective_flow` stays in `priority_gates.py`, minor drift from `3.3/plan.md`).
   - `docs/tech/contracts/api/llm.yaml` marks `output_schema: { type: object, nullable: true }` without noting it is mandatory when `expected_output_format == "structured_json"`.
   - Carried-over non-blocking LOW items from `P7/verify.md` remain unchanged.

---

## Unapproved Choices

1. **Missing `DECISIONS.md` entries for unlocked/edited `3.3` test files:** `docs/build/phases/P8/3.3/report.md` (Rounds 1–2) notes unlocking, editing, and re-locking `test_3_3_multi_flow_unit.py`, `test_3_3_multi_flow_integration.py`, and `test_3_3_multi_flow_contract.py` with no corresponding `D-` entry in `docs/tech/DECISIONS.md` (unlike `D-043`, `D-045`–`D-049`, `D-051`–`D-056`).
2. **Unapproved quality-review deferrals:** `docs/build/phases/P8/3.3/report.md` defers Quality Review items `#2`, `#4`, and `#5` (which leave required `P8` behaviors unwired — see Findings #2 and #3 above) with no `D-` decision recorded in `docs/tech/DECISIONS.md`.

*(No unapproved dependencies or edits outside `3.3.folders` were found.)*

---

## Not Checked

1. **Real-provider `conv_v2` / `agent_trial` (`live_agent`, `quality_judge`, `chat`) end-to-end generation** — intentionally skipped because `llm` runs with `LLM_PROVIDER_MODE=real`.
2. **Live `messaging-gateway` container & inbound WhatsApp flow** — out of scope until `P9`.
3. **Clean-volume full `docker compose up` from scratch** — `postgres` and P1–P5 containers were already running; `conversation-brain` was built/started cleanly and `alembic upgrade head` was verified on a brand-new empty temp DB (`db_brain_p8_verify_*`).

---

## Human Checks

1. Once `3.3-fix1` is complete and `P9` (`messaging-gateway`) is built, test real-provider `conv_v2` birth collection, `agent_trial_mode="shadow"` side-by-side logging in `shadow_trial_logs`, and `legacy` side-talk + Mind Pass empathy/anger alerts on WhatsApp.
2. Confirm whether `3.3-fix1` should wire all deferred Quality Review items (`#2`, `#4`, `#5`) now or explicitly defer any subset in `docs/tech/DECISIONS.md`, and retroactively log the `3.3` locked-test edit approval(s) in `docs/tech/DECISIONS.md`.

---

## Proposed DAG Changes

- **Add task `3.3-fix1`** in phase **`P8`**:
  - `depends_on`: `["3.3"]`
  - `folders`: `["services/conversation-brain/", "docs/tech/contracts/api/llm.yaml"]`
  - Scope:
    1. Pass valid JSON Schemas as `output_schema` on all 3 `structured_json` calls (`_try_conv_v2_turn`, `ShadowTrialRunner` `live_agent` & `quality_judge`), add contract tests against `llm`'s validation rule, and document the mandatory rule in `llm.yaml`.
    2. Move `ShadowTrialRunner` execution outside the turn DB UoW, skip `PROBING` turns (and gate `conv_v2` vs `agent_trial` cleanly), pass guardrail context (`recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`) + `mind_pass_fallback_text`, add `AlertSink` alerts on `shadow`/`conv_v2` errors, and wire safe `live`/`lead` actions (or record explicit deferrals in `DECISIONS.md`).
    3. Wire `evaluate_legacy_prechecks`, full verified `conv_v2` birth field persistence (including creating a profile if `active_profile_id is None`), `should_skip_readback_on_estimate`, `evaluate_conv_v2_stop_condition`, Mind Pass `extracted_facts`/empathy attachment, and fix the `not profile_is_confirmed` guard on `PROBING`/angry ack.
    4. LOW cleanups: unify `"angry_human_request"` / `"human_help_requested"` alert category, add `shadow_trial_logs` counts to `GET /v1/admin/metrics`, assert `estimated_cost_usd_micros` in a test, and strengthen `conv_v2`/Mind Pass integration assertions.
- **Update task `5.1` (`P10`):** add `"3.3-fix1"` to `depends_on`.
- **Stale tasks:** None (`P0`–`P7` services and contracts were unaffected by `P8`).
- **Phase state:** Keep `P8` as `in_progress` until `3.3-fix1` is committed, `DECISIONS.md` records the approvals, and `P8` is re-verified.
