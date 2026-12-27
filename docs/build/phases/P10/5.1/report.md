# Task 5.1 Report — End-to-End Integration Suite (`docker compose up`)

## Round 1 (`test-runner`)
- **Result:** FAIL / PARTIALLY BLOCKED
- **Checks:**
  - `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 154 locked test file(s) unchanged`)
  - `python3 .agents/scripts/check_dag.py` — PASS (`OK`)
  - `uv run mypy .` — PASS (`Success: no issues found in 538 source files`)
  - `uv run lint-imports` — PASS (`Contracts: 14 kept, 0 broken.`)
  - `make lint` / `uv run ruff check .` / `uv run ruff format --check .` — FAIL on `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py:3,20` (`I001` missing blank line before `@pytest.mark.asyncio`).
- **Pytest (`uv run pytest tests/e2e/ -v --tb=short`):**
  - Inside sandbox: `10 failed in 0.58s` — `test_e2e_4b` failed on `make lint`; other 9 tests failed with `ConnectError`/`ConnectionRefusedError` (`127.0.0.1:8001`–`8007`, `5433`) due to sandbox network isolation.
  - Unsandboxed retry in `test-runner` timed out after 60s waiting for user approval.
- **Static `cases.md` coverage gaps flagged by `test-runner`:**
  1. `test_e2e_4a`: only checks orphan hold release in `db_orders.credit_holds`; omits overdue `db_gateway.burst_buffers`, overdue `db_brain.crisis_checkin_jobs`, and `credits.released` outbox delivery (`wa_id` unused).
  2. `test_e2e_3a`: stops after Razorpay webhook grants `>= 3` credits; omits 0-credit follow-up, `payment.confirmed` reachability-gated callback, and full paid reading + heartbeat + TTS + Part 1 commit.
  3. `test_e2e_3b`: omits asserting `payment.confirmed` (`verification_source="manual_admin"`) delivery to `conversation-brain`.
  4. `test_e2e_5`: checks `401` on 4 of 7 services (omits `voice-speech`, `llm`, `conversation-brain`) and omits missing `X-Caller-Service` (`403`).
- **Blocked on:** User decision to unlock & fix locked `tests/e2e/*.py` files, and approval for running `uv run pytest tests/e2e/` unsandboxed against the running fake-mode Docker Compose stack.

## Round 2 (Main Agent Live Run vs Fake-Mode Compose Stack)
- **Result:** `5 passed, 5 failed` (`make lint`, `tests_lock.py check`, `check_dag.py`, `mypy`, `lint-imports` ALL PASS).
- **Passed (5):** `test_e2e_5` (all 7 `/healthz`, `/readyz`, `401`, missing `X-Caller-Service` `403`, missing `X-Operator-Id` `403`), `test_e2e_1b` (failed media fetch marks burst `failed`, no partial forward), `test_e2e_2b` (kundli fingerprint dedup + zero PII + permanent TTL), `test_e2e_4b` (`make lint` + `tests_lock.py check` + `check_dag.py`), `test_e2e_6` (no raw prompt/output columns in `db_llm.llm_usage_logs`).
- **Failed (5) — Exact Root Causes Verified in Live DB & Container Logs:**
  1. `test_e2e_4a` — **PASS on backend, wrong JSON path in test SQL:** `credit_holds` was `EXPIRED_RELEASED` (`timeout_auto_release`), `callback_outbox` `credits.released` was `DELIVERED`, and `crisis_checkin_jobs` recovered to `skipped_unreachable`. Test queried `payload_json->'payload'->>'hold_id'` instead of `payload_json->>'hold_id'`.
  2. `test_e2e_3a` — **PASS on backend, wrong JSON path in test SQL:** `callback_outbox` `payment.confirmed` (`automatic_gateway`, 3 credits) was `DELIVERED`. Test queried `payload_json->'payload'->>'order_id'` instead of `payload_json->>'order_id'`.
  3. `test_e2e_3b` — **Test setup + SQL path bug:** `user_a` was not seeded in `db_brain.user_accounts`, so `conversation-brain` returned `404` on `/v1/callbacks/payment-confirmed` (`FAILED_PERMANENT`); test also queried `payload_json->'payload'->>'order_id'` instead of `payload_json->>'order_id'`.
  4. `test_e2e_1` — **Real fake-mode gap:** `messaging-gateway` logged `voice_media_store_failed` (`SOURCE_DOWNLOAD_FAILED: ConnectError`) because `FakeWhatsAppAdapter` returns a non-fetchable download URL when `WHATSAPP_MODE=fake`.
  5. `test_e2e_2` — **Test input / fake-LLM extraction gap:** `conversation-brain` passed the unparsed string to `astrology-kundli` `POST /v1/locations/resolve`, which returned `422`.

## Round 3 (Main Agent Live Run vs Fake-Mode Compose Stack)
- **Result:** `9 passed, 1 failed` (`make lint`, `tests_lock.py check`, `check_dag.py`, `mypy`, `lint-imports` ALL PASS).
- **Passed (9):** `test_e2e_5`, `test_e2e_1`, `test_e2e_1b`, `test_e2e_2b`, `test_e2e_3a`, `test_e2e_3b`, `test_e2e_4a`, `test_e2e_4b`, `test_e2e_6`.
- **Failed (1):** `test_e2e_2_onboarding_birth_kundli_chart_and_overview`
  - Root cause: `r3` (`"Jaipur"`) and `r4` (`"15 August 1995, 14:30, exact time"`) were merged into a single burst (`"Jaipur\n15 August 1995, 14:30, exact time"`) because `_city_resolved()` matched the empty `birth_profiles` row created on `consent_accept`, causing `astrology-kundli` `/v1/locations/resolve` to receive the combined multi-line string instead of `"Jaipur"`.
- **Status:** Stopped at Round 3 limit (`blocked`) awaiting user decision to unlock and fix the `_city_resolved()` wait condition (and add birth confirmation turn if prompted) in `tests/e2e/test_e2e_flow2_onboarding_kundli.py` and re-run `test_e2e_2`.

## Round 4 & Quality Fixes (`D-071`, `D-072`)
- **Applied:**
  - `tests/e2e/test_e2e_flow2_onboarding_kundli.py`: comma-separated birth input `"15 August 1995, 14:30, Jaipur"` + read-back `Confirm` + assert `resolved_city == 'Jaipur'`, `kundli_id`, `chart_media_id`, `stage == 'probing'` + probing reply.
  - `tests/e2e/conftest.py`: session-scoped `assert_fake_provider_modes` pre-flight guard verifying running Compose containers have `*_MODE=fake`.
  - `tests/e2e/test_e2e_flow1_voice_crisis.py`: removed dead `gw` DB connection; filtered `media_records` by `media_id = voice_media_id`.
  - `tests/e2e/test_e2e_flow3_payments_and_readings.py`: captured `previous_mode` and asserted `200` on `active_payment_mode` restore.
  - `tests/e2e/README.md`: added fake-mode startup, env vars, run commands, side effects, and `e2e#7` manual check notes.
- **Final Result:** `10 passed in 52.74s` (`uv run pytest tests/e2e/ -v --tb=short`), `make lint` PASS (`ruff`, `ruff format`, `mypy`, `lint-imports` 14/14), `tests_lock.py check` PASS, `check_dag.py` PASS.
- **Status:** `awaiting_commit`.
