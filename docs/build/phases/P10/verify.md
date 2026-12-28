# Phase P10 Verification Report

**Verdict:** `NEEDS FIXES`

Verified independently against `docs/build/phases/P10/card.md`, `docs/build/phases/P10/5.1/cases.md`, `docs/build/phases/P10/5.1-fix1/cases.md`, `docs/tech/contracts/flows.md`, `docs/tech/contracts/events.md`, `docs/tech/DECISIONS.md` (`D-068`–`D-076`), commits `a686ccd` (`5.1`), `f6383e5` (`5.1-fix1`), `4e34ba1` (`1.2-fix2`), and `d347725` (`2.3c-fix1`), plus live containers (`:8001`–`:8007`) and Postgres 18 (`:5433`). (Uncommitted `CHG-001` / `C1` edits in `docs/tech/`, `dag.json`, and `state.json` were excluded from P10 scope except noting `state.json` marks `5.1-fix1` `done` at `f6383e5`.)

**Note on live stack mode:** Running containers currently have `WHATSAPP_MODE=real`, `PROKERALA_MODE=real`, `NAVANA_MODE=real`, `LLM_PROVIDER_MODE=real`, `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=false` (`RAZORPAY_MODE=fake`, `BOLNA_MODE=fake`, `LOCAL_VOICE_MODE=fake`), and `e2e-media-fixture` is not running (consistent with `D-076` manual `e2e#7` smoke testing; `db_gateway.outbound_messages` has 5 `'Read'` rows). Per team rules ("Automated tests never touch real providers"), **`uv run pytest tests/e2e/` was NOT re-run**, and the running stack was NOT restarted or replaced.

## Regression Checks
- `python3 .agents/scripts/tests_lock.py check`: **PASS** (`OK: 160 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: **PASS** (`OK`; sequential shared-folder warning `2.3c-fix1 and 5.1-fix1`)
- `make lint`: **FAIL (`exit 2`)** — `uv run ruff check .` reports 505 errors solely inside untracked `.codebase-kb/tools/*.py` (`.codebase-kb` is not in `[tool.ruff] exclude` in `pyproject.toml`).
- Scoped lint on code dirs (`libs services tools tests infra`): **PASS** (`ruff check` clean; `ruff format --check` 576 files formatted; `mypy` 543 source files clean; `lint-imports` 14/14 contracts kept).
- P0–P9 non-DB unit tests (excl. DB-backed `test_transits_and_renderer.py`): **PASS** (`372 passed in 4.32s`).
- `tools/eval-cli/tests/contract/` + `infra/tests/unit/`: **PASS** (`14 passed in 0.69s`).
- P1–P9 non-DB contract tests: **FAIL (`1 failed, 94 passed in 2.56s`)** — `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract` line 146 (`assert "/healthz" in str(healthcheck)`) failed because `5.1-fix1` changed `docker-compose.yml:191` to `/readyz`.
- P0–P9 isolated-DB integration & `astrology-kundli` DB-unit/contract suite (excl. `test_4_2_fix1_04`, `test_4_2_fix1_02`, `test_2_2_25` to avoid hitting live real-mode `:8001`/`:8004` or writing test files to live `db_media`): **FAIL (`4 failed, 169 passed, 3 deselected in 115.52s`)**:
  - `infra/tests/integration/test_ci_postgres_integration.py::test_infra_6b_ci_postgres_startup_runs_shared_integration_standalone` — **FAIL** solely because `make lint` exited `2` on untracked `.codebase-kb/tools/*.py`.
  - `infra/tests/integration/test_infra_integration.py::test_infra_2_make_lint_passes` — **FAIL** (same `.codebase-kb` `make lint` failure).
  - `libs/shared/tests/integration/test_workspace_lint.py::test_shared_9_make_lint_passes_with_libs_shared` — **FAIL** (same `.codebase-kb` `make lint` failure).
  - `services/conversation-brain/tests/integration/test_3_3_fix3_integration.py::test_3_3_fix3_08_live_stack_readyz_and_balance_history` — **FAIL (`401 != 200`)** on `:8006/v1/users/usr_fix3_probe/balance-history` because the live stack uses a non-default `INTERNAL_API_KEY` from `.env`, and `test_3_3_fix3_08` reads `os.environ` without loading `.env` (unlike `test_3_3_fix2_14`, which passed).
- Empty-DB migrations (`alembic upgrade head` on 7 fresh temp Postgres 18 DBs, then dropped) + single-head check vs live `alembic_version`: **PASS** (all 7 services have 1 `0001_*` head, `upgrade_rc=0`, match live `alembic_version`; `infra/postgres/init-dbs.sql` initializes all 7 DBs).
- Live `/healthz` + `/readyz` (`:8001`–`:8007`) & Docker healthchecks: **PASS** (all 7 return `200`/`200`; all 7 `docker-compose.yml` healthchecks and running containers hit `/readyz` and report `healthy`, plus `postgres` `healthy`).

## Requirement / AT Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `e2e#1` / `e2e#fix1-3` — Webhook → `media-storage` → `voice-speech` STT `200` → crisis bypass (`14416`, `crisis_self_harm` urgent alert, `safety_turn` release) | `tests/e2e/test_e2e_flow1_voice_crisis.py::test_e2e_1_voice_burst_stt_crisis_bypass_releases_hold` | **NOT RE-RUN (live real-mode stack) / assertion gaps** — Code & prior fake-mode DB evidence (`stt` `navana_stt` `Success` `8.00s`; `msg:trn_01a2b8fe-...:crisis:a1` `Accepted`; `user_voice_notes` active) confirm flow worked previously. Test omits `crisis_self_harm` alert check, checks `db_brain.chat_messages` instead of `db_gateway.outbound_messages`, and filters `voice_usage_logs` only by `created_at >= started_at` (no `turn_id` or non-empty transcript check) |
| `e2e#1b` / `e2e#fix1-4` — Failed voice fetch marks burst `failed`, no partial forward, `voice_store_error` notice written to `db_gateway.outbound_messages` + ops alert | `tests/e2e/test_e2e_flow1_voice_crisis.py::test_e2e_1b_voice_media_download_failure_no_partial_burst` | **NOT RE-RUN / spec-code mismatch** — `send_notice_best_effort` (`_helpers.py:57-81`) calls `channel_adapter.send_text()` directly and never writes to `db_gateway.outbound_messages` (12 `voice_store_error` rows in `notice_cooldowns`; the 5 most recent users all have `0` `outbound_messages` rows). Test asserts `notice_cooldowns` instead and omits `media_storage_inbound_error` alert assertion |
| `e2e#2` / `e2e#fix1-5` — Consent → birth (`Jaipur`) → kundli + `1080×1350` PNG → probing → lazy welcome credit → `free_reading` + chart `image` + Part 1 `Accepted` + `COMMITTED` hold | `tests/e2e/test_e2e_flow2_onboarding_kundli.py::test_e2e_2_onboarding_birth_kundli_chart_and_overview` | **NOT RE-RUN / minor notes** — Production fix (`reading_orchestrator.py:629-645` calls `check_entitlement` before `reserve_hold`) and `fake_tts.py` valid OGG/Opus verified by code inspection + prior DB evidence (`scripture_remedy_enrichment`, `free_reading`, `script_rewrite`, `navana_tts` `Success`; `image` & `voice` `Accepted`). Note: `max_free_probes=2` in `db_brain.service_config`; `_probe_2_processed` returns `True` when `stage != 'probing'`, and test does not explicitly assert `"voice" in types` |
| `e2e#2b` — Fingerprint dedup + permanent TTL + zero PII in `db_astrology` / `db_media` | `tests/e2e/test_e2e_flow2_onboarding_kundli.py::test_e2e_2b_kundli_fingerprint_dedup_and_zero_pii` | **NOT RE-RUN (live DB schema verified)** — Confirmed zero PII columns in `kundli_snapshots` and `media_records` |
| `e2e#3a` / `e2e#fix1-6` — 0-credit follow-up → paid genre precautionary notice → paywall link → Razorpay webhook → reachable `payment.confirmed` → `paid_reading` + `SAAR` + TTS split + heartbeat + Part 1 commit | `tests/e2e/test_e2e_flow3_payments_and_readings.py::test_e2e_3a_paywall_razorpay_webhook_and_paid_reading_hold` | **NOT RE-RUN / GAP** — Lines 74–306 bypass `conversation-brain` entirely: creates a new user, drains welcome credit via direct `orders-payments` calls, and calls `/v1/holds`, `/heartbeat`, `llm /v1/generate` (`paid_reading`), `voice-speech /v1/tts`, and `/commit` directly from pytest. Omits 0-credit `chat` follow-up, precautionary notice, WhatsApp paywall link, `SAAR`, TTS split / outbound `voice`, and Brain-driven heartbeat + Part 1 `Accepted` commit |
| `e2e#3b` / `e2e#fix1-7` — Manual UPI UTR claim → cross-user dup `409` + `critical` alert → approve → reachable `manual_admin` `payment.confirmed` | `tests/e2e/test_e2e_flow3_payments_and_readings.py::test_e2e_3b_manual_upi_utr_approval_and_cross_user_duplicate` | **NOT RE-RUN / minor assertion gap** — Submits UTR via REST API rather than WhatsApp turn and omits assertion for the `duplicate_utr_cross_user` `critical` ops alert |
| `e2e#4a` / `e2e#fix1-8` — Restart recovery: overdue `burst_buffers` + overdue 30m `crisis_checkin_jobs` + >10m orphan hold → `credits.released` `DELIVERED` | `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py::test_e2e_4a_restart_recovery_orphan_hold_and_overdue_jobs` | **NOT RE-RUN / minor assertion gap** — Prior DB evidence confirms `brs_7ed907ebbb4d41ee` (`trn_966ef7e3c0754e86`) reached `completed` in both `db_gateway.burst_buffers` and `db_brain.turn_queue_items`, `crisis_checkin_jobs` has 13 `skipped_unreachable` / 4 `sent`, and `credits.released` has 24 `DELIVERED`. Test omits asserting the downstream `db_brain.turn_queue_items` row, and `restart_compose_services` (`conftest.py:293`) omits `-f` flags |
| `e2e#4b` — `make lint`, `tests_lock.py check`, `check_dag.py` | `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py::test_e2e_4b_monorepo_lint_test_lock_and_dag` | **FAIL** — `make lint` exits `2` (505 ruff errors in untracked `.codebase-kb/tools/*.py`) |
| `e2e#5` — All 7 `/healthz` + `/readyz` `200`, `401` missing key, `403` missing `X-Caller-Service` / `X-Operator-Id`, `200` valid admin | `tests/e2e/test_e2e_contracts_and_auth.py::test_e2e_5_health_readyz_and_auth_enforcement` | **NOT RE-RUN** — `/healthz` + `/readyz` verified `200` live on all 7 services; auth checks not re-run due to live real-mode stack |
| `e2e#6` / `e2e#fix1-9` — Zero raw prompts/outputs in `db_llm.llm_usage_logs` (schema + rows) and `llm` logs | `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py::test_e2e_6_llm_usage_logs_contain_no_pii` | **NOT RE-RUN / minor assertion gap** — Live DB check confirms 0 forbidden columns in `llm_usage_logs` and 0 leaks in `failure_reason` (`Jaipur`, `end my life`, `Career`, `15 August`). Test omits scanning `failure_reason` rows and `"Career guidance please."` / `"Jaipur"` / `"15 August"` in container logs |
| `e2e#fix1-1` — `FakeWhatsAppAdapter` fake media base URL | `services/messaging-gateway/tests/unit/test_fake_whatsapp_media_url.py` | **PASS** (in `372 passed`) |
| `e2e#fix1-2` — `FakeProviderAdapter` `structured_json` synthesis | `services/llm/tests/unit/test_fake_provider_structured_json.py` | **PASS** (in `372 passed`) |
| `e2e#fix1-10` — All 7 `docker-compose.yml` healthchecks hit `/readyz` | `docker-compose.yml` + `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract` | **FAIL (regression)** — All 7 Compose healthchecks hit `/readyz`, breaking locked P5 contract test `test_2_3c_17` |
| `e2e#7` — Real-provider smoke checklist | Manual human check | **HUMAN CHECK** (in progress by user per `D-076`) |

## Integration Findings
1. **HIGH — Locked P5 contract test broken by `docker-compose.yml:191` (`/readyz` change)**
   - **Evidence:** `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py:146` asserts `assert "/healthz" in str(healthcheck)`, failing `uv run pytest services/voice-speech/tests/contract/` (`1 failed, 94 passed` across P1–P9 non-DB contract tests).
   - **Suggested fix:** With user approval + `D-` entry, unlock `test_admin_and_deploy_contract.py`, update line 146 to `"/readyz"`, re-lock, and re-run `services/voice-speech/tests/contract/`.

2. **HIGH — `make lint` currently fails across the monorepo (breaks `e2e#4b`, `infra#2`, `infra#6b`, `shared#9`)**
   - **Evidence:** `make lint` exits `2` (`uv run ruff check .` finds 505 errors inside untracked `.codebase-kb/tools/*.py`). Code dirs (`libs services tools tests infra`) pass `ruff check`, `ruff format --check`, `mypy`, and `lint-imports` (14/14).
   - **Suggested fix:** Add `".codebase-kb"` to `[tool.ruff] exclude` (and `[tool.mypy] exclude` if needed) in `pyproject.toml` (or move/exclude `.codebase-kb/tools` per user decision), then re-run `make lint` and the 3 lint-wrapping integration tests.

3. **MEDIUM — `e2e#3a` still bypasses `conversation-brain` for paid reading**
   - **Evidence:** `tests/e2e/test_e2e_flow3_payments_and_readings.py:74-306` does not drive 0-credit follow-up (`chat`), precautionary notice, WhatsApp paywall link, `SAAR`, TTS split / outbound `voice`, or Brain-driven heartbeat + Part 1 `Accepted` commit required by `P10/card.md`, `5.1/cases.md`, `5.1-fix1/cases.md` (`e2e#fix1-6`), and `D-073`.
   - **Suggested fix:** Either extend `test_e2e_3a` to drive the full turn flow through `messaging-gateway` webhooks, or record a `D-` decision narrowing `e2e#3a` to reachable callback + direct API checks.

4. **MEDIUM — `test_3_3_fix3_08` fails (`401`) when live stack uses `.env`'s `INTERNAL_API_KEY`**
   - **Evidence:** `services/conversation-brain/tests/integration/test_3_3_fix3_integration.py:734` defaults `INTERNAL_API_KEY` to `"change-me-internal-api-key"` without reading `.env`, returning `401` against live `:8006`.
   - **Suggested fix:** Either read `.env` (matching `test_3_3_fix2_14`) when approved, or export `INTERNAL_API_KEY` before running `test_3_3_fix3_08`.

5. **LOW — `e2e#1b` spec/implementation mismatch (`outbound_messages` vs `notice_cooldowns`)**
   - **Evidence:** `services/messaging-gateway/src/messaging_gateway/application/_helpers.py:57-81` (`send_notice_best_effort`) bypasses `db_gateway.outbound_messages`.
   - **Suggested fix:** Align `5.1-fix1/cases.md` with `notice_cooldowns` + ops alert log, or route notices through `outbound_messages` (user decision).

6. **LOW — Assertion & doc drift in `tests/e2e/`**
   - `e2e#1`: add `crisis_self_harm` alert, `db_gateway.outbound_messages`, and `voice_usage_logs` `turn_id`/transcript checks.
   - `e2e#1b`: add `media_storage_inbound_error` alert check.
   - `e2e#2`: tighten `_probe_2_processed` / assert `"voice" in types` if desired.
   - `e2e#3b`: add `duplicate_utr_cross_user` `critical` alert check.
   - `e2e#4a`: assert recovered `db_brain.turn_queue_items` row; pass `-f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml` in `restart_compose_services`.
   - `e2e#6`: scan `llm_usage_logs.failure_reason` and add `"Career guidance please."`, `"Jaipur"`, `"15 August"` to log leak checks.
   - `tests/e2e/README.md`: still reflects pre-`5.1-fix1` `e2e#1`/`e2e#2` and omits `e2e-media-fixture` / `WHATSAPP_FAKE_MEDIA_BASE_URL`.
   - Note: `reading_orchestrator.py:629-645` catches generic `Exception` on the `initial_overview` `check_entitlement` call and falls through to `reserve_hold` (non-destructive; emits warning log). Historical `db_orders.callback_outbox` retains 3 `FAILED_PERMANENT` rows from `2026-12-27 13:15–13:25Z` (Round 1/2 HTTP 404s); newer runs have 0 permanent failures (`DELIVERED`: 24 `credits.released`, 22 `payment.confirmed`).

## Unapproved Choices
- `5.1-fix1` left `test_e2e_3a` bypassing `conversation-brain` and omitted several `cases.md` assertions (`e2e#fix1-3`, `#fix1-4`, `#fix1-7`, `#fix1-9`), though `D-076` later formally deferred those follow-ups to allow manual `e2e#7` smoke testing.
- Untracked `.codebase-kb/` directory added without updating `pyproject.toml` `[tool.ruff] exclude`, breaking `make lint`.
- Uncommitted `docs/build/state.json` flips `5.1-fix1` from `awaiting_commit` to `done`.

## Not Checked
- **`uv run pytest tests/e2e/` live execution:** Not run because the active Docker Compose stack is currently in `*_MODE=real` (`D-076` manual `e2e#7` smoke testing), and `tests/e2e/docker-compose.e2e.yml` shares ports `:8001`–`:8007`/`:5433`.
- **`test_4_2_fix1_04`, `test_4_2_fix1_02`, `test_2_2_25`:** Deselected to avoid posting to live `:8004/v1/turns` (which forwards to real-mode WhatsApp) or writing test uploads into live `db_media`.
- **Clean-slate `docker compose down -v && up -d --build`:** Not run to avoid wiping the user's active stack/volumes; verified instead via `alembic upgrade head` on 7 fresh empty temp DBs + `init-dbs.sql` + live `/readyz`.
- **`e2e#7` real external providers:** Manual human checks only.

## Human Checks (`e2e#7` — real providers)
1. Start stack with real credentials (`*_MODE=real`); never run `tests/e2e/` against it.
2. Send real WhatsApp text, voice note, and interactive button reply; verify STT, onboarding, `1080×1350` chart PNG, and delivery receipts (`Accepted → Delivered → Read`).
3. Complete a Razorpay sandbox payment and confirm HMAC verification, atomic credit grant, and reachable `payment.confirmed` Pandit ji reply.
4. Cross-check a Prokerala birth chart (D1/D9/Vimshottari Dasha/Yogas) against a Panchang reference.
5. Listen to Navana/Bolna TTS OGG/Opus voice notes for Devanagari pronunciation and pause stitching.
6. Check live LLM Pandit ji tone, `SAAR` summary accuracy, and zero raw prompt/output leaks in `db_llm.llm_usage_logs` and container logs.

## Proposed DAG Changes
Keep `P10` `in_progress` (do **not** mark `P10` verified while `test_2_3c_17`, `make lint`, and live fake-mode E2E re-run are failing/unrun). Do not reopen `5.1` or `5.1-fix1`. Note `D-076` currently defers `2.3c-fix2` and `5.1-fix2` until after `e2e#7`.
- **Add `2.3c-fix2` (phase `P5`)**: `depends_on: ["2.3c-fix1", "5.1-fix1"]`, `folders: ["services/voice-speech/tests/contract/"]` — with user approval + `D-` entry, update `test_2_3c_17` line 146 from `"/healthz"` to `"/readyz"`, re-lock, and re-run `services/voice-speech/tests/contract/`.
- **Add `5.1-fix2` (phase `P10`)**: `depends_on: ["5.1-fix1"]`, `folders: ["tests/e2e/", "pyproject.toml", "docs/build/phases/P10/5.1-fix1/cases.md"]` —
  1. Exclude `.codebase-kb` in `pyproject.toml` `[tool.ruff] exclude` (if user keeps `.codebase-kb/` in-repo) so `make lint`, `e2e#4b`, `infra#2`, `infra#6b`, and `shared#9` pass.
  2. Resolve `e2e#3a` scope (`test_e2e_3a` full Brain-driven paid-reading turn flow vs `D-` decision narrowing it).
  3. Close remaining assertion/doc drift (`e2e#1`, `e2e#1b` vs `notice_cooldowns`, `e2e#2`, `e2e#3b`, `e2e#4a` + `-f` flags, `e2e#6`, `tests/e2e/README.md`).
  4. Once the user finishes `e2e#7` and switches back to `docker-compose.e2e.yml`, re-run `uv run pytest tests/e2e/` cleanly to close `P10`.
- **Optional:** add a tiny follow-up in `services/conversation-brain/tests/integration/` (or read `.env` in `test_3_3_fix3_08`) so `test_3_3_fix3_08` passes when `.env` sets a custom `INTERNAL_API_KEY`.
- **Tasks to mark `stale`:** None.
