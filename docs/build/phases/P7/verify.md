# Phase P7 Verification Report (Re-verification post `3.2c-fix2`)

Phase P7: **VERIFIED**

No files were modified by the verifier.

---

## Summary of Checks Run

| Check | Command / Method | Result |
| :--- | :--- | :--- |
| Git scope & cleanliness | `git status --short`; `git diff --stat 489ea3f95e23cc11045e0685ba4304badfbd3948..cc2caca65d80fb1e61f359afb53f1f5bd9b9aa8f`; `git diff --stat 1bb3d2b68b9e7327f387703985332b0f9bfe7857..HEAD -- pyproject.toml uv.lock docker-compose.yml .env.example libs/ tools/ infra/ services/{media-storage,llm,orders-payments,astrology-kundli,voice-speech}/` | **PASS** (zero edits outside `services/conversation-brain/` and `docs/`; working tree only has parent's `M docs/build/state.json`) |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | **PASS** (`OK: 123 locked test file(s) unchanged`) |
| DAG check | `python3 .agents/scripts/check_dag.py` | **PASS** (`OK`, waves 1–11; `3.3` depends on `["3.2c-fix2"]`) |
| Workspace lint / types / boundaries | `make lint` (`uv run ruff check .`, `ruff format --check .`, `mypy .`, `lint-imports`) | **PASS** (`All checks passed!`, `616 files already formatted`, `Success: no issues found in 455 source files`, `Contracts: 12 kept, 0 broken.`) |
| `conversation-brain` full suite + coverage | `unset BRAIN_TEST_DATABASE_URL && uv run pytest services/conversation-brain/tests --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing --cov-fail-under=80 -q` (Postgres 18 on `:5433`) | **PASS** (`143 passed, 1 warning in 17.06s`; `conversation_brain.domain + application` aggregate coverage **91.03%** — 279 miss / 3,112 stmts; unit+contract alone: `124 passed` at `90.68%`; per-file: `birth_collection_service.py` 79%, `config_rules.py` 73%, `reading_orchestrator.py` 93%) |
| P0–P5 full regression suite | `uv run pytest libs/ tools/ services/media-storage/tests services/llm/tests services/orders-payments/tests services/astrology-kundli/tests services/voice-speech/tests -q` (Postgres 18 on `:5433`) | **PASS** (`340 passed in 68.20s`) |
| `infra/` regression suite (standalone) | `uv run pytest infra/ -q` | **PASS** (`10 passed in 19.13s`) |
| Running P1–P5 container health | `curl /healthz` & `/readyz` on `:8002`, `:8003`, `:8005`, `:8006`, `:8007` (before and `/readyz` after `infra/` suite) | **PASS** (all 5 healthy, HTTP `200`) |
| Live read-only P7→P1/P3/P4 client smoke test (zero external providers) | `HttpAstrologyClient.resolve_location` (`Jaipur`, `Aurangabad` on `:8005`), `HttpMediaClient.check_media_info` (missing `med_*` on `:8007`), `HttpOrdersClient.get_catalog_offers(user_id="usr_smoke_p7v3")` (on `:8006`) | **PASS** (`jaipur=exact`, `aurangabad=ambiguous(2)`, `media=not_found`, `offers=3`) |
| Empty-DB Alembic migration + `conversation-brain` lifespan health | Temp DB `db_brain_p7v3_verify`, `python -m alembic upgrade head`, `create_app()` lifespan `/healthz` + `/readyz`, dropped | **PASS** (`0001_initial_brain_schema` applied; `200 {'status': 'ok'}`, `200 {'status': 'ready'}`) |
| In-process P3→P7 callback flow, `D-057` reverse-order race, `pre_payment_confirmed=False` ineligible & caller auth | `HttpConversationBrainCallbackClient` (`orders-payments`) → `conversation-brain` `create_app()` over `ASGITransport` + temp Postgres 18 DB | **PASS** (`payment.confirmed` `manual_admin` scheduled once with `pre_payment_confirmed=False` + deduplicated; `credits.released` `timeout_auto_release` recorded `notified_released_holds` and suppressed subsequent `hold_expired` apology with `0` extra messages; `delivery-status` returned `403` for `orders-payments` and `200` for `messaging-gateway`; `pre_payment_confirmed=False` with `eligible=False` left `stage=post_overview`, `pending_precautionary_json=None`, sent `1` reply) |

*Total automated tests run and passing:* **493 passed, 0 failed** (`143` `conversation-brain` + `340` `libs/tools/P1-P5` + `10` `infra`).
*Provider safety check:* Running containers report `RAZORPAY_MODE=real`, `PROKERALA_MODE=real`, `LLM_PROVIDER_MODE=real`, `BOLNA_MODE=real`, `NAVANA_MODE=real`, `LOCAL_VOICE_MODE=fake`. No external-provider endpoints were called.
*Skip/xfail audit:* Zero `pytest.mark.skip` / `xfail` markers found in `services/conversation-brain/tests/` (only `"skip"` substrings inside test names/docstrings and `"skipped_unreachable"` status assertions).
*Note on test-report note:* The `StarletteDeprecationWarning` on `TestClient` (`httpx2`) is non-fatal (1 warning).

---

## Status of Previous `P7/verify.md` Findings

| Previous Item | Status | Evidence |
| :--- | :---: | :--- |
| Finding #1 (HIGH) — `handle_probing_turn` hardcoded `action_type="initial_overview"` for non-`self` family profiles | **RESOLVED** | `reading_orchestrator.py:201-209` routes `profile.relationship != "self"` through `_check_entitlement_and_prompt(...)` (0 hold, `profile_unlock_and_reading`/`deep_question`, paywall if ineligible). Verified by `test_3_2c_fix2_01`..`06` and end-to-end Postgres test `test_3_2c_fix2_12` (which asserts `state_after_confirm.stage == FlowStage.PROBING.value` without manual `POST_OVERVIEW` seeding). |
| Finding #2 (MEDIUM) — `start_post_payment_reading(..., pre_payment_confirmed=True)` bypassed `check_entitlement` and sent `profile_unlock_and_reading` on already-unlocked family profiles | **RESOLVED** | `reading_orchestrator.py:1405-1453, 1501` always calls `check_entitlement` (with `trace_id`), rejects ineligible wallets before branching, and resolves `action_type=_resolve_entitled_action(ent, requested_action)` for both `pre_payment_confirmed=False` and `True`. Verified against strict HTTP `400` contract fake mirroring `orders-payments` `hold_use_case.py:291-300` in `test_3_2c_fix2_07`..`09` and `test_3_2c_fix2_13`. |
| Finding #3a (LOW) — `hold_expired` duplicate notice with `timeout_auto_release` | **RESOLVED** | Bidirectional dedup via `notified_released_holds` (`reading_orchestrator.py:824-842`, `credits_released_use_case.py:59,136-140`, `D-056`, `D-057`). Forward order verified by `test_3_2c_fix2_10` (≤1 notice, no `release_hold` call); reverse order verified in live temp-DB probe (`msgs_after_hold_expired=0`). |
| Finding #3b (LOW) — Silently swallowed `check_entitlement` error defaulting `credits_required=1` | **RESOLVED** | `reading_orchestrator.py:1414-1437` emits `orders_entitlement_failed` alert with `trace_id`, sends safe retry reply, and returns without staging precautionary confirm or reserving a hold. Verified by `test_3_2c_fix2_11`. |
| Finding #3c (LOW) — Remaining carried items | **DOCUMENTED** | See *Integration Findings (LOW, non-blocking)* below. |

---

## Requirement / Acceptance Test Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :---: |
| `REQ-CONV-010`, `011` / `conversation-brain#7` | `test_3_2a_1a`..`6`, `13`, `15`, `16`, `test_3_2c_fix1_01` | PASS |
| `REQ-CONV-012` / `conversation-brain#8` | `test_3_2a_7`, `test_3_2a_16`, `test_3_2c_fix1_03`, `test_3_2c_fix2_01`..`05`, `12` | PASS |
| `REQ-CONV-014` / `conversation-brain#16` | `test_3_2a_10`, `11`, `17` | PASS |
| `REQ-CONV-016` / `conversation-brain#9` | `test_3_2b_1`, `2`, `15`, `test_3_2c_fix2_06` | PASS |
| `REQ-CONV-017` / `conversation-brain#18` | `test_3_2b_7`..`11`, `14`..`16` | PASS |
| `REQ-CONV-018` / `conversation-brain#11` | `test_3_2c_13`, `15`, `16`, `18`, `test_3_2c_fix1_05`, `test_3_2c_fix2_07`..`09`, `11`, `13` | PASS |
| `REQ-CONV-019` / `conversation-brain#10` | `test_3_2b_3`..`6`, `13`, `16`, `test_3_2c_14`, `19`, `test_3_2c_fix1_01`, `06`, `test_3_2c_fix2_01`..`06`, `10`, `12` | PASS |
| `REQ-CONV-020` / `conversation-brain#24` | `test_3_2c_06`..`11`, `17`, `20` | PASS |
| `REQ-CONV-022` / `conversation-brain#12` | `test_3_2a_8`, `17`, `test_3_2c_fix1_01` | PASS |
| `REQ-CONV-023`, `026` / `conversation-brain#13` | `test_3_2c_01`..`05`, `17` | PASS |
| `REQ-CONV-025` / `conversation-brain#14` | `test_3_2a_9`, `14`, `17` | PASS |
| `conversation-brain#fix1` (`3.2c-fix1`) | `test_3_2c_fix1_contract.py`, `test_3_2c_fix1_integration.py`, `test_3_2c_fix1_unit.py` | PASS |
| `conversation-brain#fix2` (`3.2c-fix2`) | `test_3_2c_fix2_unit.py` (`#01`–`#06`, `#10`, `#11`), `test_3_2c_fix2_contract.py` (`#07`–`#09`), `test_3_2c_fix2_integration.py` (`#12`, `#13`) | PASS |

---

## Integration Findings (All Non-Blocking LOW)

No `CRITICAL`, `HIGH`, or `MEDIUM` defects remain.

1. **LOW — `credits_released_use_case.py:127-142` records `notified_released_holds` after `gateway_client.send_message`:**
   - **Evidence:** `reading_orchestrator.py:824-840` checks and inserts `notified_released_holds` *before* calling `_send_text(...)`, whereas `credits_released_use_case.py:127-142` sends first and records `notified_released_holds` in the post-send commit.
   - **Impact:** Narrow concurrent race window if `timeout_auto_release` and `hold_expired` execute simultaneously while `send_message` is in flight (or if the post-send DB commit fails).
   - **Suggested fix:** Optional cleanup in a later task: record `notified_released_holds` (or claim atomically) before dispatching the `timeout_auto_release` gateway message, matching `D-025`.

2. **LOW — `D-057` reverse-order branch (`reading_orchestrator.py:841`) & `pre_payment_confirmed=False` ineligible path lack permanent pytest cases:**
   - **Evidence:** Coverage output from the full 143-test suite marks `reading_orchestrator.py:841` (`if already_notified: return`) as uncovered. Both behaviors were verified in our standalone temp-DB probe during this verification and passed (`msgs_after_hold_expired=0`, `stage=post_overview, pending=None, msgs=1`).
   - **Suggested fix:** Optional follow-up tests when next touching `services/conversation-brain/tests/`.

3. **LOW — `birth_collection_service.py:182-218` (`handle_new_family_profile`) does not reset `state.probing_state_json`:**
   - **Evidence:** `grep` shows `probing_state_json` is only cleared at `reading_orchestrator.py:1207` (post-delivery). If a user starts creating a family profile *mid-probing* (before `initial_overview` delivers), stale `probe_count`/`topic`/`worry` could carry into the new family profile's probing state.
   - **Suggested fix:** Clear `state.probing_state_json = {}` when switching to a new family profile in `handle_new_family_profile` (future cleanup task).

4. **LOW — `orders_client.py:307` signature allows `user_id: str | None = None`, but `orders-payments.yaml` requires `user_id`:**
   - **Evidence:** Calling `HttpOrdersClient(orders_http).get_catalog_offers(trace_id=...)` without `user_id` against live `:8006` returned HTTP `422 Request validation failed` (matching `orders-payments.yaml:158-161`). Production caller at `reading_orchestrator.py:432` correctly passes `user_id=user.user_id`.
   - **Suggested fix:** Tighten `get_catalog_offers` parameter to required `user_id: str` in a future cleanup.

5. **LOW — Carried-over documented items (no change required for P7):**
   - `reading_orchestrator.py:1439-1447`: post-payment ineligible path sends `_INSUFFICIENT_CREDITS_TEXT` without paywall cadence/link (explicitly deferred in `D-057`).
   - `services/conversation-brain/tests/contract/test_3_2c_fix1_contract.py:239`: locked mock test passes `"profile_edit"` (production code at `birth_collection_service.py:422` correctly passes `"post_confirm_edit"`).
   - `reading_orchestrator.py:1471-1478`: post-payment precautionary `send_message` omits `turn_id` (nullable per `messaging-gateway.yaml`).
   - `bootstrap.py:206`: `llm_http` uses `130.0s` globally (`llm` enforces `45s` server-side `request_ceiling_sec`).
   - Individual module coverage: `birth_collection_service.py` 79% and `config_rules.py` 73% (aggregate `conversation_brain.domain + application` coverage passes at **91.03%**).

---

## Unapproved Choices

- None. All P7 diffs (`1bb3d2b..cc2caca`) stay strictly within `services/conversation-brain/` and `docs/`, add zero dependencies, and record every locked-test edit and design decision (`D-050`–`D-057`) in `docs/tech/DECISIONS.md`.

---

## Not Checked

1. **Live `conversation-brain` Docker container** — not yet wired into `docker-compose.yml` (scheduled for `P8` task `3.3`).
2. **Live external-provider endpoints** (`POST /v1/kundlis`, `POST /v1/payments/start`, `POST /v1/generate`, `POST /v1/tts`) — intentionally skipped because running P2–P5 containers are configured in `real` provider mode.

---

## Human Checks

1. Once `P8` (`3.3`) and `P9` (`messaging-gateway`) are complete, run a live-provider end-to-end sanity check (Prokerala → LLM → TTS → WhatsApp interactive buttons), including adding a new family profile through birth confirmation, probing, precautionary confirmation, and payment.
2. Decide whether to accept the 5 LOW non-blocking observations above as-is or fold them into a future cleanup task (`P8` or later).

---

## Proposed DAG Changes

- **None required.** `3.2c-fix2` is committed (`cc2caca65d80fb1e61f359afb53f1f5bd9b9aa8f`) and `done`, `3.3` (`P8`) already lists `"depends_on": ["3.2c-fix2"]`, and no tasks need to be marked `stale` (`P0`–`P6` code and shared contracts were unchanged).
- **Recommended state update (by parent after user approval):** Mark phase `P7` as `verified` in `docs/build/state.json` and proceed to `P8` (`3.3`).
