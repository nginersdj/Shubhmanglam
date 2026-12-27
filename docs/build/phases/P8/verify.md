Phase P8: VERIFIED

No files were modified. Temp migration DB `db_brain_p8_vfy_0d22b1c7` was dropped cleanly. Verified commit `40170a8f2eaa7e8053a7024ba935ae72cd92b457` (tasks `3.3`, `3.3-fix1`, `3.3-fix2`, `3.3-fix3`; full P8 diff `205ab6c..40170a8`; `3.3-fix3` diff `7e45b2f..40170a8`). Pre-existing workspace diff is only `M docs/build/state.json` (marking `3.3-fix3` `done` at `40170a8`).

## Re-verification of Prior `docs/build/phases/P8/verify.md` Findings

| Previous Finding | Status | Evidence |
| :--- | :---: | :--- |
| HIGH #1: `action_type="paid_probe"` HTTP `422` at `orders-payments` | **FIXED & VERIFIED** | Removed from `process_turn_use_case.py`; replaced by `HttpOrdersClient.get_balance_history` calling `GET /v1/users/{user_id}/balance-history?limit=1` (prefetched outside turn UoW only for eligible `legacy` turns). Live probe on `:8006` returned HTTP `200` with `available_credits: 0, welcome_granted: false`. AST contract test `test_3_3_fix3_01` confirms zero `"paid_probe"` and all literal `action_type` values match `orders-payments.yaml`. |
| HIGH #2: `llm-1` (`:8003`) crash-looping on `CipherError` | **FIXED & VERIFIED** | `shubhmanglam-start-llm-1` is `Up 7 hours (healthy)`; `GET :8003/healthz` and `/readyz` return HTTP `200`. |
| MEDIUM #3: `conv_v2` estimate confirm/stop without `latitude`/`longitude` | **FIXED & VERIFIED** | `_try_conv_v2_turn` (`process_turn_use_case.py:1673-1739`) resolves missing coords via `astrology-kundli` `POST /v1/locations/resolve` (`match_type=="exact"` populates `resolved_city`, `latitude`, `longitude`, `timezone`), clears stale coords when `raw_birthplace` changes (`:236-243`), and gates both `confirmation_status="confirmed"` and `FlowStage.PROBING` on non-null `latitude` and `longitude`. Verified by `test_3_3_fix3_04` / `test_3_3_fix3_05` and live `:8005` probes (`Jaipur` → `exact`, `Rampur` → `ambiguous`). |
| MEDIUM #4: `orders-payments` HTTP inside `FOR UPDATE` UoW & resend picking `offers[0]` | **FIXED & VERIFIED** | `get_balance_history`, `get_catalog_offers` (reused between resend and shadow), and `start_payment` all run outside active DB UoW (`test_3_3_fix3_06` asserts `active_uow_count == 0` for all 3). `reading_orchestrator.py:460-462` stores `pending_payment_pack_id` in `live_sheet_json`; resend preserves it with `offers[0]` fallback (`test_3_3_fix3_07`) and preserves `interactive_buttons`. |
| Earlier `3.3-fix1`/`3.3-fix2` items (`output_schema`, `time_accuracy`, Shadow UoW & outbound replacement, `OperatorIdHeaderRequired`, `shd_` prefix, `:8004` freshness) | **VERIFIED** | All 3 `structured_json` calls pass `output_schema`; `time_accuracy` canonicalized to `"Exact"`/`"Approximate"`; host & container `process_turn_use_case.py` SHA-256 match (`061167c96e8b2e3a47e9a249c2408714e6f7a0b64ff81a998b304eb77434d3a3`); `/v1/admin/metrics` HTTP `200` includes `shadow_trial_logs`. |

## Automated Checks Run

| Check | Command / Result | Status |
| :--- | :--- | :---: |
| Test lock | `python3 .agents/scripts/tests_lock.py check` → `OK: 134 locked test file(s) unchanged` | PASS |
| DAG check | `python3 .agents/scripts/check_dag.py` → `OK` (waves 1–14) | PASS |
| Lint / format / types / import contracts | `make lint` → `ruff check` clean, `646 files already formatted`, `mypy` `472 source files` clean, `Contracts: 12 kept, 0 broken.` | PASS |
| `conversation-brain` suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` → `207 passed, 1 warning in 29.97s`, **91.66%** coverage | PASS |
| P0–P5 + `infra/` regression | `uv run pytest libs/ tools/ services/media-storage/tests services/llm/tests services/orders-payments/tests services/astrology-kundli/tests services/voice-speech/tests infra/ -q` → `350 passed in 86.94s` | PASS |
| Skip / xfail / test-detection scan | `grep -rn -E "pytest\.mark\.(skip\|xfail)\|PYTEST_CURRENT_TEST" services/conversation-brain/` → `NO_SKIP_XFAIL_OR_TEST_DETECT` | PASS |
| Empty-DB Alembic migration | Fresh `db_brain_p8_vfy_0d22b1c7` → `alembic upgrade head` rc=0, 15 tables (14 domain + `alembic_version`), `shadow_trial_logs` 12 cols, dropped cleanly | PASS |
| Live Docker Compose & health | `docker compose config --quiet` OK; all 7 containers `Up (healthy)`; `:8002`–`:8007` all HTTP `200` on `/healthz` and `/readyz`; `:8004` SHA-256 matches host; `:8004` logs show clean `200 OK` | PASS |
| Live cross-service read-only probes | `:8004/v1/admin/metrics` `200` (`shadow_trial_logs` present); `:8006/v1/users/usr_p8_vfy_probe/balance-history?limit=1` `200` (`available_credits: 0, welcome_granted: false`); `:8006/v1/catalog/offers` `200` (`packs[].id`, `final_amount.amount_minor`); `:8005/v1/locations/resolve` `200` (`Jaipur`=`exact`, `Rampur`=`ambiguous`) | PASS |

*Total automated tests passing:* **557 passed, 0 failed** (`207 + 350`).

## Requirement / AT Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :---: |
| `REQ-CONV-002` (flow routing precedence) | `test_3_3_01`, `test_3_3_17` | PASS |
| `REQ-CONV-003`, `REQ-CONV-013` / `conversation-brain#17` (Legacy 6-stage, pre-checks, side-talk, Mind Pass, balance-history, resend link) | `test_3_3_02`..`07`, `test_3_3_20`, `test_3_3_fix1_07/08/15`, `test_3_3_fix2_09/10/11`, `test_3_3_fix3_01/02/03/06/07/08` | PASS |
| `REQ-CONV-004` / `conversation-brain#15` (`conv_v2` eligibility, anti-hallucination, `time_accuracy` canonicalization, coordinates gate, estimate skip read-back, stop rules, Legacy fallback) | `test_3_3_08`..`11`, `test_3_3_19`, `test_3_3_fix1_01/05/06/12`, `test_3_3_fix2_01/02/04_05`, `test_3_3_fix3_04/05` | PASS |
| `REQ-CONV-005` / `conversation-brain#15` (`agent_trial` `shadow`/`live`/`lead`, guardrails, non-blocking errors, outbound replacement) | `test_3_3_12`..`16`, `test_3_3_19`, `test_3_3_fix1_02/03/09/10/11/12/13/16`, `test_3_3_fix2_06/07/08`, `test_3_3_fix3_06` | PASS |
| `conversation-brain#fix3` (`3.3-fix1#01`–`#16`) | `test_3_3_fix1_{contract,unit,integration}.py` | PASS |
| `conversation-brain#fix4` (`3.3-fix2#01`–`#14`, `#10` amended per `D-063`) | `test_3_3_fix2_{unit,contract,integration}.py` | PASS |
| `conversation-brain#fix5` (`3.3-fix3#01`–`#08`) | `test_3_3_fix3_{contract,integration}.py` | PASS |
| `P8/card.md` Done Criteria (`#1`–`#25` + healthy `:8004` container) | `207/207` `conversation-brain` tests + all 7 containers `Up (healthy)` | PASS |

## Integration Findings (LOW / non-blocking only)

1. **LOW — `resolve_location` runs inside the `FOR UPDATE` turn UoW (`process_turn_use_case.py:1679-1691`)**
   - `astrology-kundli` `/v1/locations/resolve` uses a bundled local gazetteer (zero external API calls), and `D-063` required moving `orders-payments` HTTP calls outside UoW (done). Already listed as deferred #3 in `3.3-fix3/report.md`.
2. **LOW — `live_sheet_json["pending_payment_pack_id"]` cleanup & `manual_upi`-only tracking**
   - `_handle_utr_side_flow` (`process_turn_use_case.py:1125,1223`) clears `pending_payment_order_id` without deleting `live_sheet_json["pending_payment_pack_id"]`. Safe because resend checks `bool(state.pending_payment_order_id)` and `reading_orchestrator.py:461` overwrites it on the next manual UPI link. Pre-existing P7 behavior sets `pending_payment_order_id` only for `payment_mode == "manual_upi"`.
3. **LOW — Minor deferred cleanups & pre-existing leftovers**
   - Deferred from `3.3-fix3/report.md`: extract `_execute_pending_resend` / `_fetch_shadow_catalog_prices` from `_handle_claimed_turn`; share `extract_offer_pack_id` between `reading_orchestrator.py` and `process_turn_use_case.py`.
   - Carried from prior P8 notes: `process_turn_use_case.py:1443` retained `not profile_is_confirmed and state.stage == FlowStage.PROBING`; `mind_pass_fallback_text=reply.text`; Mind Pass empathy prefix scoped to `BIRTH_COLLECTION`; `test_3_3_fix2_integration.py:290` uses `msg_` instead of `cmsg_`; `ShadowTrialRunner` logs `city_pick`/`update_live_sheet`/`set_language` as `shadow_trial_action_not_applied`; individual file coverage for `birth_collection_service.py` (79%) and `config_rules.py` (73%) is slightly below 80% while aggregate is **91.66%**.

*Note on dependency/env check:* `git diff 205ab6c..40170a8 -- pyproject.toml uv.lock services/conversation-brain/pyproject.toml services/conversation-brain/Dockerfile` is empty (no new dependencies or Dockerfile changes in P8). `LLM_PROVIDER_MODE=real` on `llm-1`. All `task_type` values called by `conversation-brain` (`chat`, `context_empathy`, `live_agent`, `free_reading`, `paid_reading`, `quality_judge`, `scripture_remedy_enrichment`) exist in `docs/tech/contracts/api/llm.yaml`.

## Unapproved Choices

None. All P8 design decisions, fix scopes, and locked-test updates are recorded in `D-060`–`D-063`. (`3.3-fix3` also ran `ruff format` on its own newly authored `test_3_3_fix3_integration.py` before commit to fix two `E501` line wraps with no assertion changes.)

## Not Checked

1. **Real-provider `conv_v2` / `agent_trial` calls via `llm`:** skipped because `LLM_PROVIDER_MODE=real` and automated verification never touches real providers.
2. **Clean-volume full `docker compose up` from scratch:** not run because the local stack was already running; empty-DB migration was verified independently on temp DB `db_brain_p8_vfy_0d22b1c7` and all 7 live containers are `Up (healthy)`.
3. **WhatsApp inbound/outbound flow via `messaging-gateway`:** out of scope until `P9`.

## Human Checks

1. *(Optional spot-check, already confirmed healthy here)* Confirm `docker compose ps` shows `llm-1` and `conversation-brain-1` `Up (healthy)` (`3.3-fix3#09`).
2. After `P9` (`messaging-gateway`), run `3.3-fix2#15` over WhatsApp with real providers:
   - `conv_v2` birth details with exact time → `POST /v1/kundlis` succeeds with `"Exact"` (no `422`), and ambiguous birthplace stays in `BIRTH_COLLECTION` without confirming.
   - `agent_trial_mode="shadow"` logs cost/latency in `shadow_trial_logs` without altering the Legacy reply.
   - `agent_trial_mode="live"` matches `chat_messages.content_text` and `interactive.body_text`.
   - Legacy resend-payment-link preserves the prior pending order's pack and keeps any language-switch interactive buttons.

## Proposed DAG Changes

- **New fix tasks:** None required.
- **Stale tasks:** None (`P0`–`P7` unaffected; `P9` not started).
- **Phase state change (for user approval):** Mark `P8` as `verified` in `docs/build/state.json` (and save this report to `docs/build/phases/P8/verify.md`), unlocking `P9` (`4.1a` / `4.1b` / `4.2`).
