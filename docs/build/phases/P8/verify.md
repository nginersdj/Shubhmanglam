# Phase P8 Verification Report

**Verdict:** `NEEDS FIXES`

No files were modified by the verifier (`git status --short` shows only pre-existing `M docs/build/state.json`). Temp migration DB `db_brain_p8_vfy_0ea25cbe` was dropped cleanly.

## Re-verification of Previous `docs/build/phases/P8/verify.md` Items

| Previous Finding | Re-verify Status | Evidence |
| :--- | :--- | :--- |
| Finding #1 (HIGH): 3 `structured_json` calls to `llm` omit `output_schema` | **FIXED & VERIFIED** | `_CONV_V2_OUTPUT_SCHEMA`, `_LIVE_AGENT_OUTPUT_SCHEMA`, `_QUALITY_JUDGE_OUTPUT_SCHEMA` present; `test_3_3_fix1_01..04` pass; `:8004` matches host SHA-256 (`733c5d70...`). |
| Finding #2 (HIGH): `time_accuracy` `422`, `skip_readback`/`stop_reason`, `evaluate_legacy_prechecks` | **PARTIAL — NEW `paid_probe` HTTP `422`** | `time_accuracy` canonicalization (`"Exact"`/`"Approximate"`) is **FIXED & VERIFIED** (`_TIME_ACCURACY_CANONICAL`, `test_3_3_fix2_01/02`, `test_3_3_fix1_05`). `skip_readback`/`stop_reason` now transition state (see new MEDIUM #3 on missing `latitude`/`longitude`). Pre-checks now run after Mind Pass (`test_3_3_fix2_09`), and `resend_payment_link` calls `orders_client.start_payment` (`test_3_3_fix2_11`, see MEDIUM #4). **NEW HIGH #1:** `has_paid_credits` calls `POST /v1/entitlements/check` with `action_type="paid_probe"`, which returns HTTP `422` from live `orders-payments` (`:8006`). |
| Finding #3 (MEDIUM): `ShadowTrialRunner` context forwarding & outbound replacement | **FIXED & VERIFIED** | Context & `mind_pass_fallback_text` forwarded (`test_3_3_fix2_06`; `list_for_user` orders `created_at.asc()`, so `[-5:]` grabs the 5 newest outbound replies). `chat_messages.content_text` + `interactive["body_text"]` updated on `live`/`lead` replacement (`test_3_3_fix2_07`, matches `messaging-gateway.yaml` `InteractiveButtonsPayload.body_text`; `chat_messages.save()` persists `content_text` and `token_estimate`). Shadow mode leaves delivered & persisted reply untouched (`test_3_3_fix2_08`). |
| Finding #4 (LOW): Alert category, metrics, cost key, `OperatorIdHeader`, `shd_` prefix | **FIXED & VERIFIED** | Live `GET :8004/v1/admin/metrics` returns `{"turn_queue":{},"crisis_checkin_jobs":{},"shadow_trial_logs":{}}`. `conversation-brain.yaml:208,231` both use `OperatorIdHeaderRequired` (matches `admin_router.py:128,175` `verify_admin_api_key`). `test_3_3_fix1_14` uses `shd_test_001`. |
| Unapproved Choice #1: Task `3.3` locked-test edits missing `DECISIONS.md` entry | **FIXED & VERIFIED** | Retroactively approved in `docs/tech/DECISIONS.md` `D-060` clause (2). `3.3-fix2` edits covered by `D-061` and `D-062`. |
| Stale `:8004` container | **FIXED & VERIFIED** | Host and container `process_turn_use_case.py` SHA-256 identical (`733c5d705ad5303bb7a9cceed3eedd14c254f9d096a3a4a683f281d5e3bdc131`); `:8004` `Up (healthy)`, `/healthz`, `/readyz`, `/v1/admin/metrics` all HTTP `200`. |

## Checks Run

| Check | Command / Result | Status |
| :--- | :--- | :---: |
| Git status & diff | `git status --short`; `git log -n 8`; `git diff --stat 205ab6c..7e45b2f`; `git diff 6e415a0..7e45b2f` (clean except pre-existing `M docs/build/state.json`) | **PASS** |
| Test lock | `python3 .agents/scripts/tests_lock.py check` → `OK: 132 locked test file(s) unchanged` | **PASS** |
| DAG check | `python3 .agents/scripts/check_dag.py` → `OK` (waves 1–13) | **PASS** |
| Lint / format / types / imports | `make lint` → ruff clean, `641 files already formatted`, mypy `470 source files` clean, `Contracts: 12 kept, 0 broken.` | **PASS** |
| `conversation-brain` suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` → `199 passed, 1 warning in 26.40s`, coverage **91.47%** (`process_turn_use_case.py` 90%, `shadow_trial_runner.py` 92%, `birth_collection_service.py` 79%, `config_rules.py` 73%) | **PASS** |
| P0–P5 + `infra/` regression | `uv run pytest libs/ tools/ services/media-storage/tests services/llm/tests services/orders-payments/tests services/astrology-kundli/tests services/voice-speech/tests infra/ -q` → `350 passed in 86.04s` | **PASS** |
| Skip / xfail / test-detection scan | `grep -rn -E "pytest\.mark\.(skip\|xfail)\|PYTEST_CURRENT_TEST" services/conversation-brain/` → `NO_SKIP_XFAIL_OR_TEST_DETECT` | **PASS** |
| Empty-DB Alembic migration | Fresh temp DB `db_brain_p8_vfy_0ea25cbe`, `alembic upgrade head` (`rc=0`), 15 tables including `shadow_trial_logs` (12 cols), dropped cleanly | **PASS** |
| Live `orders-payments` contract probe | `POST http://localhost:8006/v1/entitlements/check` with `{"user_id":"usr_vfy_probe","action_type":"paid_probe"}` → **HTTP `422`** (`VALIDATION_ERROR`); `GET /v1/catalog/offers?user_id=usr_vfy_probe` → HTTP `200` (`packs[].id`, `packs[].final_amount.amount_minor` match `_extract_offer_pack_id` / `_extract_offer_price_inr`) | **FAIL (`paid_probe`)** |
| Docker Compose config & container health | `docker compose config --quiet` OK; `:8002`, `:8004`, `:8005`, `:8006`, `:8007` all `healthy` & HTTP `200` on `/healthz` + `/readyz`; **`llm-1` (`:8003`) is `Restarting (1)` (HTTP `000`)** with `CipherError: Invalid Fernet encryption key` | **FAIL (`llm-1`)** |
| `:8004` freshness & `/v1/admin/metrics` | Container SHA-256 matches host; `/v1/admin/metrics` HTTP `200` with `shadow_trial_logs` | **PASS** |

*Total automated tests passing:* **549 passed, 0 failed** (`199 + 350`).

## Requirement / AT Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :---: |
| `REQ-CONV-002` (routing precedence) | `test_3_3_01`, `test_3_3_17` | **PASS** |
| `REQ-CONV-003`, `REQ-CONV-013` / `conversation-brain#17` (Legacy 6-stage, pre-checks, side-talk, Mind Pass) | `test_3_3_02`..`07`, `test_3_3_20`, `test_3_3_fix1_07/08/15`, `test_3_3_fix2_09/10/11` | **FAIL (CROSS-SERVICE)** — `has_paid_credits` calls `POST /v1/entitlements/check` with invalid `action_type="paid_probe"` (live HTTP `422` at `:8006`, silently caught → always `False`, masked by `FakeOrdersClient` in `test_3_3_fix2_10`). `resend_payment_link` creates a link for `offers[0]` (`pack_1_question`) instead of the prior order's pack. |
| `REQ-CONV-004` / `conversation-brain#15` (`conv_v2` eligibility, anti-hallucination, estimate skip read-back, stop rules, Legacy fallback) | `test_3_3_08`..`11`, `test_3_3_19`, `test_3_3_fix1_01/05/06/12`, `test_3_3_fix2_01/02/03/04/05` | **PARTIAL** — `output_schema`, `time_accuracy` (`Exact`/`Approximate`), and `skip_readback`/`stop_reason` transitions pass, **but** confirming on `birth_date + birth_time + raw_birthplace` without resolving `latitude`/`longitude` leaves `ReadingOrchestrator._fetch_or_recreate_chart` returning `None`. |
| `REQ-CONV-005` / `conversation-brain#15` (`agent_trial` `shadow`/`live`/`lead`, guardrails, non-blocking errors) | `test_3_3_12`..`16`, `test_3_3_19`, `test_3_3_fix1_02/03/09/10/11/12/13/16`, `test_3_3_fix2_06/07/08` | **PASS** (minor perf note: `get_catalog_offers` runs inside turn UoW; `city_pick`/`update_live_sheet`/`set_language` safe actions remain logged as `shadow_trial_action_not_applied`). |
| `conversation-brain#fix3` (`3.3-fix1#01`–`#16`) | `test_3_3_fix1_{contract,unit,integration}.py` | **PASS** |
| `conversation-brain#fix4` (`3.3-fix2#01`–`#14`) | `test_3_3_fix2_{unit,contract,integration}.py` | **PASS (with `#10` masking live HTTP `422`)** |
| `P8/card.md` Done Criteria (`#1`–`#25` + healthy container) | `199/199` + `:8004` healthy (**but `llm-1` crash-looping**) | **PARTIAL (`llm-1` unhealthy)** |

## Integration Findings

1. **HIGH — Legacy pre-check calls `orders-payments` `POST /v1/entitlements/check` with invalid `action_type="paid_probe"` (100% HTTP `422`)**
   - **Evidence:**
     - `services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:1154-1161` passes `action_type="paid_probe"`.
     - `docs/tech/contracts/api/orders-payments.yaml:26`, `services/orders-payments/src/orders_payments/domain/entities.py:29-34` (`ActionType`), and `services/orders-payments/src/orders_payments/api/schemas.py:18` strictly allow only `initial_overview`, `deep_question`, `post_confirm_edit`, `profile_unlock`, `profile_unlock_and_reading`.
     - Confirmed live: `POST http://localhost:8006/v1/entitlements/check` with `action_type="paid_probe"` returned **HTTP `422`** (`VALIDATION_ERROR`).
     - Silently caught at `process_turn_use_case.py:1163`, logging `legacy_precheck_entitlement_failed` and forcing `has_paid_credits = False` on every Legacy turn outside `{POST_OVERVIEW, PROBING, AWAITING_PRECAUTIONARY_CONFIRM}`.
     - `test_3_3_fix2_10` masked it by setting `FakeOrdersClient.default_entitlement.resolved_action_type = "paid_probe"`.
     - Note also: calling `POST /v1/entitlements/check` during `BIRTH_COLLECTION` (even with a valid enum like `"deep_question"`) lazily creates the wallet and grants welcome credits (`orders-payments.yaml:13`) before birth details are collected.
   - **Suggested fix:** Remove `check_entitlement` during `BIRTH_COLLECTION` / pre-overview (or add `get_balance_history` calling `GET /v1/users/{user_id}/balance-history`, which returns a virtual 0-balance wallet without granting welcome credits, per `orders-payments.yaml:222`, and/or use `"deep_question"` only when `has_confirmed_profile and has_received_free_overview`). Add a contract test validating every `action_type` sent by `conversation-brain` against `orders-payments.yaml`'s enum, and update `test_3_3_fix2_10` under a new `D-` entry.

2. **HIGH — `llm` container (`:8003`, P2 dependency of `conversation-brain`) is crash-looping in Docker Compose**
   - **Evidence:**
     - `docker compose ps`: `shubhmanglam-start-llm-1` status `Restarting (1) 32 seconds ago`; `GET http://localhost:8003/healthz` → HTTP `000`.
     - `docker compose logs llm`: `llm_service.domain.errors.CipherError: Invalid Fernet encryption key` at `bootstrap.py:70`.
     - Local `.env` has a 27-char placeholder `LLM_KEY_ENCRYPTION_KEY` (`.env.example: LLM_KEY_ENCRYPTION_KEY=change-me-fernet-base64-key`).
     - Because `conversation-brain` has `depends_on: llm: condition: service_healthy` in `docker-compose.yml:226-227`, a clean `docker compose up` currently fails to bring up `conversation-brain`.
   - **Suggested fix:** User must set a valid Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) in local `.env` and restart `llm` (`docker compose up -d llm`), then confirm `http://localhost:8003/readyz` returns HTTP `200`.

3. **MEDIUM — `conv_v2` estimate confirm/stop can advance to `PROBING` without resolved `latitude`/`longitude`**
   - **Evidence:**
     - `process_turn_use_case.py:1522-1565` transitions `active_prof.confirmation_status = "confirmed"` and `state.stage = FlowStage.PROBING` when `birth_date`, `birth_time`, and `raw_birthplace` are populated, without calling `POST /v1/locations/resolve` or checking `latitude`/`longitude`/`kundli_id`.
     - `reading_orchestrator.py:949-955` (`_fetch_or_recreate_chart`) returns `None` if `latitude is None or longitude is None`, causing the overview reading to fail and release the hold. (`test_3_3_fix2_04_05` pre-seeded `latitude`/`longitude`.)
   - **Suggested fix:** Gate `skip_readback` auto-confirm / `BIRTH_COLLECTION → PROBING` transition on resolved `latitude` + `longitude` (or resolve `raw_birthplace` via `astrology-kundli` before confirming), and add a test with `latitude=None, longitude=None`.

4. **MEDIUM — `resend_payment_link` picks `offers[0]` and executes HTTP inside `FOR UPDATE` turn UoW**
   - **Evidence:**
     - `process_turn_use_case.py:1182-1203` ignores `state.pending_payment_order_id`'s original pack and picks the first offer (`pack_1_question`, ₹49), and calls `get_catalog_offers` + `start_payment` (plus `check_entitlement` at `:1154` and `get_catalog_offers` at `:859`) while holding the turn DB UoW transaction.
   - **Suggested fix:** Move external `orders-payments` calls out of the DB transaction (or cache/reuse pending order's `pack_id` on `conversation_states` / check `orders-payments` for active link reuse before creating a new link for `offers[0]`).

5. **LOW — Minor leftovers & test nits**
   - `process_turn_use_case.py:1443` retains `not profile_is_confirmed and state.stage == FlowStage.PROBING` (deliberately kept per `3.3-fix2/plan.md`).
   - `process_turn_use_case.py:891` passes `mind_pass_fallback_text=reply.text` (identical to `live_reply_text`; already Mind-Pass-wrapped when in `BIRTH_COLLECTION`).
   - `process_turn_use_case.py:1140` attaches Mind Pass empathy prefix only when `state.stage == FlowStage.BIRTH_COLLECTION`.
   - `test_3_3_fix2_integration.py:290` seeds `ChatMessage(id=generate_id("msg_"))` instead of `cmsg_`.
   - `ShadowTrialRunner` logs `city_pick`, `update_live_sheet`, and `set_language` as `shadow_trial_action_not_applied` (only `save_memory_fact` is persisted).
   - `services/conversation-brain/src/conversation_brain/application/birth_collection_service.py` (79%) and `domain/config_rules.py` (73%) are slightly below 80% individually (aggregate is 91.47%).

## Unapproved Choices

None. Task `3.3` locked-test edits are now retroactively approved under `D-060`, and `3.3-fix2` edits are recorded under `D-061` and `D-062`.

## Not Checked

1. **Real-provider `conv_v2` / `agent_trial` calls via `llm`** — skipped both because `LLM_PROVIDER_MODE=real` and because `llm-1` is crash-looping on placeholder `.env` Fernet key.
2. **Clean-volume full `docker compose up` from scratch** — existing stack was already up (and `llm-1` currently blocks a clean `docker compose up` until `.env` is fixed). Empty-DB Alembic migration was verified on a brand-new temp DB (`db_brain_p8_vfy_0ea25cbe`).
3. **WhatsApp inbound/outbound flow via `messaging-gateway`** — out of scope until `P9`.

## Human Checks

1. Set a valid Fernet key in local `.env` (`LLM_KEY_ENCRYPTION_KEY`), run `docker compose up -d llm`, and confirm `http://localhost:8003/readyz` returns HTTP `200`.
2. Decide whether `3.3-fix3` should fix only HIGH #1 (`paid_probe` HTTP `422` + contract test) or also pull in MEDIUM #3 (`conv_v2` birthplace coordinates check before confirming/advancing to `PROBING`) and MEDIUM #4 (`orders-payments` calls outside `FOR UPDATE` UoW + preserving pack on resend).
3. After `3.3-fix3` and `P9` (`messaging-gateway`), run `3.3-fix2#15` over WhatsApp with real providers: `conv_v2` birth details with exact time → `POST /v1/kundlis` succeeds with `"Exact"` (no `422`); `agent_trial_mode="shadow"` logs cost/latency without altering Legacy reply; `agent_trial_mode="live"` matches `chat_messages.content_text` and `interactive.body_text`.

## Proposed DAG Changes

- **Add task `3.3-fix3`** in phase **`P8`**:
  - `depends_on`: `["3.3-fix2"]`
  - `folders`: `["services/conversation-brain/"]`
  - Scope:
    1. Fix HIGH #1: replace invalid `action_type="paid_probe"` in `process_turn_use_case.py:1154-1161` (stop calling `POST /v1/entitlements/check` during `BIRTH_COLLECTION` / switch to `GET /v1/users/{user_id}/balance-history` via `HttpOrdersClient.get_balance_history` or valid `"deep_question"` post-overview only), add a contract test checking all `action_type` values used by `conversation-brain` against `orders-payments.yaml`, and update `test_3_3_fix2_10` under a new `D-` entry.
    2. Fix MEDIUM #3 (recommended): do not transition `conv_v2` profile to `confirmed` / `PROBING` without resolved `latitude` + `longitude` (or resolve `raw_birthplace` via `astrology-kundli` first), with a regression test.
    3. Fix MEDIUM #4 (optional): move `orders-payments` HTTP calls (`get_catalog_offers`, `balance-history`, `start_payment`) outside the `FOR UPDATE` turn UoW and avoid overwriting a pending order's pack with `offers[0]` on resend.
    4. Rebuild & restart `conversation-brain` (`:8004`) and re-verify `:8003` (`llm`) + `:8004` (`conversation-brain`) once user sets a valid `LLM_KEY_ENCRYPTION_KEY` in `.env`.
- **Update task `5.1` (`P10`):** add `"3.3-fix3"` to `depends_on`.
- **Stale tasks:** None (`P0`–`P7` services unaffected; `P9` not started).
- **Phase state:** Keep `P8` as `in_progress` until `3.3-fix3` is done, `llm-1` is healthy, and `P8` is re-verified.
