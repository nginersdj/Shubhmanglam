Phase P10: NEEDS FIXES

Verified independently against `docs/build/phases/P10/card.md`, `docs/build/phases/P10/5.1/cases.md`, `docs/tech/contracts/flows.md`, `docs/tech/contracts/events.md`, `docs/tech/contracts/api/*.yaml`, `docs/tech/DECISIONS.md` (`D-068`–`D-072`), live Docker Compose containers (`:8001`–`:8007`, `:5433`), and live Postgres 18 state. No files were modified.

## 1. Regression Checks
- `python3 .agents/scripts/tests_lock.py check`: **PASS** (`OK: 154 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: **PASS** (`OK`)
- `make lint`: **PASS** (`ruff check .` passed; `ruff format --check .` 734 files formatted; `mypy .` 538 source files clean; `lint-imports` 14/14 contracts kept)
- `uv run pytest tests/e2e/ -v --tb=short` (against running fake-mode stack): **PASS** (`10 passed in 53.47s`) — **however, see trace/integration gaps below proving multiple required flows were bypassed or silently skipped**
- Empty-DB migrations (`alembic upgrade head` on 7 fresh temp Postgres 18 DBs, then dropped): **PASS** (`rc=0` for all 7 services; `infra/postgres/init-dbs.sql` contains all 7 DBs)
- Alembic heads check (`services/*`): **PASS** (all 7 services have a single head matching live `alembic_version`)
- Non-DB unit tests (sandbox): **379 passed**; 4 failed + 11 errors were solely Postgres `:5433` connection refused inside sandbox (`libs/shared/tests/integration/`, `tools/eval-cli/tests/integration/`, `services/astrology-kundli/tests/unit/test_transits_and_renderer.py`)
- Non-DB contract tests (sandbox): **95 passed**; 7 errors were solely Postgres `:5433` connection refused inside sandbox (`services/astrology-kundli/tests/contract/`)
- Container health & fake-mode env check (before and after `test_e2e_4a` restarts): **PASS** — all 8 containers `running (healthy)` with `LLM_PROVIDER_MODE=fake`, `RAZORPAY_MODE=fake`, `PROKERALA_MODE=fake`, `NAVANA_MODE=fake`, `BOLNA_MODE=fake`, `LOCAL_VOICE_MODE=fake`, `WHATSAPP_MODE=fake`, `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true`

## 2. Requirement / AT Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `e2e#1` — Inbound voice burst → `media-storage` → parallel `voice-speech` STT → pre-queue Crisis bypass (`14416`) while paid reading active (hold released as `safety_turn`, alert emitted, delivery suppressed) | `tests/e2e/test_e2e_flow1_voice_crisis.py::test_e2e_1_voice_burst_stt_crisis_bypass_releases_hold` | **FAIL (gap)** — Test passes, but **bypasses** `messaging-gateway` webhook → `media-storage` → `voice-speech` STT → `conversation-brain`, **accepts `422` from `POST /v1/stt`** (`assert stt_resp.status_code in (200, 422)`), and live `voice-speech` logs show `POST /v1/stt` actually returned **`422 Unprocessable Content`** (0 `stt` rows in `db_voice.voice_usage_logs`), falling back to `"I need help"`. Does not assert `crisis_self_harm` urgent alert or `release_reason`/`note` (`safety_turn`) |
| `e2e#1b` — Failed voice media fetch marks burst `failed`, no partial forward, rate-limited `voice_store_error` notice + ops alert | `tests/e2e/test_e2e_flow1_voice_crisis.py::test_e2e_1b_voice_media_download_failure_no_partial_burst` | **PARTIAL** — Verifies `burst_buffers.status == 'failed'` and `turn_queue_items == 0`. Does not assert the rate-limited retry notice (`voice_store_error`) or ops alert |
| `e2e#2` — Onboarding consent → birth collection → `astrology-kundli` gazetteer + chart + `1080×1350` PNG → durable probing → lazy welcome credit hold → free overview + chart image delivery + commit | `tests/e2e/test_e2e_flow2_onboarding_kundli.py::test_e2e_2_onboarding_birth_kundli_chart_and_overview` | **FAIL (gap)** — Test passes, but **stops at `probe_count=1`** (`max_free_probes=2`). `r5` never completed probing, never triggered lazy welcome credit hold, never called `llm` (`free_reading`), never sent a chart `image` message, and never committed a hold. `len(rows) >= 4` passed on onboarding/readback/probe messages before `r5` even flushed into `conversation-brain` (logs show `r5` arrived at `16:09:42`, during `test_e2e_4a`!). Live `db_gateway.outbound_messages` has **0 `image` rows**; `db_brain.conversation_states` has **0 `post_overview` rows** |
| `e2e#2b` — Fingerprint dedup on `POST /v1/kundlis` + permanent TTL + zero PII in `db_astrology` / `db_media` | `tests/e2e/test_e2e_flow2_onboarding_kundli.py::test_e2e_2b_kundli_fingerprint_dedup_and_zero_pii` | **PASS** (minor note: asserts PII column absence on `db_astrology.kundli_snapshots` only; does not inspect `db_media.media_records` columns, though permanent `ttl_seconds IS NULL` is asserted) |
| `e2e#3a` — In-context follow-up (0 credits) → new paid genre → precautionary notice → paywall link → Razorpay webhook → `payment.confirmed` (reachable) → paid reading + 60s heartbeat + TTS split + `SAAR` + commit on Part 1 `Accepted` | `tests/e2e/test_e2e_flow3_payments_and_readings.py::test_e2e_3a_paywall_razorpay_webhook_and_paid_reading_hold` | **FAIL (gap)** — Test passes, but **only calls `orders-payments` REST APIs directly** (`entitlements/check`, `holds`, `commit`, `payments/start`, `webhooks/razorpay`, `callback_outbox` `DELIVERED`, direct `holds`+`commit`). `conversation-brain` logged `payment_confirmed_dropped_window_closed`. Zero in-context follow-up, zero precautionary notice, zero reachability-open confirmation, zero `llm` `paid_reading`/`SAAR`, zero heartbeat, zero `voice-speech` TTS split, zero gateway-driven Part 1 `Accepted` commit |
| `e2e#3b` — Manual UPI UTR submission → approve → `payment.confirmed` (`manual_admin`, reachable); cross-user duplicate UTR → `409` + critical alert | `tests/e2e/test_e2e_flow3_payments_and_readings.py::test_e2e_3b_manual_upi_utr_approval_and_cross_user_duplicate` | **PARTIAL** — Verifies `manual-claims`, cross-user dup `409`, admin approve, and `manual_admin` callback `DELIVERED`. However, `conversation-brain` logged `payment_confirmed_dropped_window_closed` (never tested reachable reply), and the test does not assert the `critical` duplicate-UTR alert or WhatsApp turn-based UTR submission |
| `e2e#4a` — Restart recovery: overdue `db_gateway.burst_buffers` + overdue 30m `crisis_checkin_jobs` + >10m orphan hold auto-release + `credits.released` delivered | `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py::test_e2e_4a_restart_recovery_orphan_hold_and_overdue_jobs` | **FAIL (gap)** — Verifies orphan hold `EXPIRED_RELEASED` (`timeout_auto_release`) and `credits.released` `DELIVERED`. **Completely omits overdue `db_gateway.burst_buffers` recovery** (required by `P10/card.md`, `5.1/cases.md`, and `D-069`). Also uses weak `job_status != "pending"` (accepts `failed`; live DB shows `skipped_unreachable`) |
| `e2e#4b` — Full-monorepo `make lint`, `tests_lock.py check`, `check_dag.py` | `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py::test_e2e_4b_monorepo_lint_test_lock_and_dag` | **PASS** |
| `e2e#5` — All 7 `/healthz` + `/readyz` `200`, `401` missing internal key, `403` missing `X-Caller-Service`, `403` missing `X-Operator-Id`, `200` valid admin | `tests/e2e/test_e2e_contracts_and_auth.py::test_e2e_5_health_readyz_and_auth_enforcement` | **PASS** |
| `e2e#6` — Zero raw user prompts/outputs in `db_llm.llm_usage_logs` and `llm` container logs | `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py::test_e2e_6_llm_usage_logs_contain_no_pii` | **PARTIAL** — Checks `information_schema.columns` for 7 forbidden column names only; never checks row values or `llm` container logs, and **`llm` served 0 generation requests during the E2E run** |
| `e2e#7` — Real-provider smoke checklist (WhatsApp, Razorpay sandbox, Prokerala, Navana/Bolna, LLM) | Manual human check | **HUMAN CHECK** (not run) |

## 3. Integration Findings

1. **HIGH — `FakeWhatsAppAdapter` breaks full inbound voice flow in fake mode**
   - **Evidence:** `services/messaging-gateway/src/messaging_gateway/adapters/providers/fake_whatsapp_adapter.py:42-47` returns `https://fake.whatsapp.test/media/{provider_media_id}`, causing `media-storage` to return `502 Bad Gateway` during `test_e2e_1b` and preventing `e2e#1` from exercising `messaging-gateway` webhook → `media-storage` → `voice-speech` STT → `conversation-brain`.
   - **Suggested fix:** Allow `FakeWhatsAppAdapter` to resolve configured local/test media bytes (or an env-configured fake media base URL served by the E2E fixture server, with `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true` already set in `docker-compose.e2e.yml`), keeping `force_media_fetch_error_*` returning an unreachable URL for `e2e#1b`.

2. **HIGH — `e2e#1` silently accepts `voice-speech` `POST /v1/stt` HTTP `422`**
   - **Evidence:** `tests/e2e/test_e2e_flow1_voice_crisis.py:127-132` allows `(200, 422)` and substitutes `"I need help"`. Live `voice-speech` log: `POST /v1/stt HTTP/1.1 422 Unprocessable Content`. Live `db_voice.voice_usage_logs`: `[('tts', 'Success', 2)]` — **zero `stt` rows**. Cause: the synthetic 68-byte `fake_ogg` payload fails `ffprobe` duration probing (`audio_processor.py`).
   - **Suggested fix:** Supply a real minimal valid OGG/Opus fixture (e.g. ~1s silent clip generated with `ffmpeg` or committed small fixture in `tests/e2e/`) and assert `stt_resp.status_code == 200` and non-empty `transcript`.

3. **HIGH — Full P10 E2E suite never exercised `llm` generation, `voice-speech` TTS, chart image delivery, reading overview, paid reading, hold heartbeat, or `SAAR`**
   - **Evidence (live container logs from this run):**
     - `llm-1` handled only `401`, `403`, `403`, `200` (`/v1/admin/config`) from `e2e#5` — **zero `POST /v1/generate` calls**.
     - `voice-speech-1` handled only `401`, `403`, `403`, `200`, and one `422` `POST /v1/stt` — **zero `POST /v1/tts` calls**.
   - **Evidence (cumulative live DB counts):**
     - `db_brain.conversation_states`: `[('onboarding', 13), ('probing', 4), ('birth_collection', 4)]` (0 users ever reached `overview_delivered`/`post_overview`).
     - `db_gateway.outbound_messages`: `[('text', 'Window Closed', 7), ('interactive', 'Accepted', 4), ('text', 'Accepted', 26)]` (0 `image`, 0 `voice`).
     - `db_llm.llm_usage_logs`: `[('script_rewrite', 'Success', 9), ('evaluation', 'Service Disabled', 2), ('quality_judge', 'Invalid Input / Limit Exceeded', 1), ('evaluation', 'Success', 1), ('live_agent', 'Invalid Input / Limit Exceeded', 1), ('chat', 'Success', 1)]` (0 `free_reading`, 0 `paid_reading`, 0 `context_empathy`).
   - **Suggested fix:** Advance `e2e#2` through probing completion (`max_free_probes=2` replies) to assert welcome credit grant, `llm` `free_reading`, chart `image` message + Part 1 `Accepted`, and hold `COMMITTED`. Extend `e2e#3a` to open a WhatsApp 24h window and drive 0-credit follow-up, new paid genre precautionary notice, paywall link, Razorpay webhook, reachable `payment.confirmed` reply, paid reading (`llm` `paid_reading` + `SAAR` + `voice-speech` TTS split + hold heartbeat + Part 1 commit).

4. **MEDIUM — `e2e#4a` omits overdue `db_gateway.burst_buffers` restart recovery and weakens check-in assertion**
   - **Evidence:** `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py` never touches `db_gateway.burst_buffers` (despite `P10/card.md`, `5.1/cases.md`, and approved `D-069`). Also checks `job_status != "pending"`, which accepts `failed`.
   - **Suggested fix:** Seed an overdue `burst_buffers` row (plus item) before `docker compose restart`, assert it flushes to `completed` and delivers to `conversation-brain`, and assert `crisis_checkin_jobs.status` equals the exact expected terminal status (e.g. `sent` with an open window, or `skipped_unreachable` explicitly when testing unreachable).

5. **MEDIUM — `payment.confirmed` and `credits.released` callbacks only hit `dropped_unreachable` in live E2E**
   - **Evidence:** `conversation-brain-1` logged `credits_released_dropped_window_closed` (for `e2e#1` and `e2e#4a`) and `payment_confirmed_dropped_window_closed` (for `e2e#3a` and `e2e#3b`) because those tests never opened a 24h WhatsApp session in `db_gateway.channel_session_states`.
   - **Suggested fix:** Send an inbound WhatsApp message for test users in `e2e#3a`/`e2e#3b` (and optionally check both reachable and unreachable paths) so the reachability-open reply path is verified live.

6. **MEDIUM — `test_e2e_2` races `r5` across test boundary into `test_e2e_4a`**
   - **Evidence:** `test_e2e_2` passed `_overview_and_chart_sent()` using `len(rows) >= 4` from onboarding/readback/probe messages before `r5` flushed. `conversation-brain` logs show `r5` (`trn_01a2b843-a18e-72b1-a710-96cf2a1fc5e2`) arrived at `16:09:42`, **after** `test_e2e_4a` restarted `conversation-brain`.
   - **Suggested fix:** Wait specifically on `r5`'s turn/reply (e.g. `probing_question_sent` / `chat_messages` inbound count or `outbound_messages` `message_type == 'image'`) before returning from `test_e2e_2`.

7. **MEDIUM — `media-storage` and `voice-speech` integration tests lack isolated test-DB `conftest.py`**
   - **Evidence:** `services/media-storage/tests/integration/*.py` and `services/voice-speech/tests/integration/test_budgets_admin_cleanup_integration.py` default to live `db_media` / `db_voice` and run `TRUNCATE TABLE ...` unless `MEDIA_TEST_DATABASE_URL` / `VOICE_TEST_DATABASE_URL` are set (unlike the other 5 services and `tools/eval-cli`, which create ephemeral per-session DBs).
   - **Suggested fix:** Add session-scoped isolated test-DB `conftest.py` fixtures matching the other 5 services so `make test` can never wipe live `db_media` or `db_voice`.

8. **LOW — `docker-compose.yml:183` `voice-speech` healthcheck hits `/healthz` instead of `/readyz`** (all 6 other services check `/readyz`).

9. **LOW — Assertion gaps & commit hygiene:**
   - `e2e#1`: does not assert `crisis_self_harm` alert or `release_reason`/`note` = `safety_turn`.
   - `e2e#1b`: does not assert rate-limited `voice_store_error` notice or ops alert.
   - `e2e#3b`: does not assert `critical` ops alert on cross-user duplicate UTR.
   - `e2e#6`: checks column names only, not row contents or `llm` container logs (and `llm` handled 0 generation calls during this run).
   - `db_orders.callback_outbox` retains 3 historical `FAILED_PERMANENT` rows from earlier Round 1/2 test runs (`payment.confirmed`: 1, `credits.released`: 2).
   - Static audit of all cross-service HTTP client adapters (`gateway_client`, `llm_client`, `orders_client`, `astrology_client`, `voice_client`, `media_client`, `brain_callback_client`, `media_storage_client`, `voice_speech_client`, `brain_client`) against `docs/tech/contracts/api/*.yaml` found no payload/header mismatch. Live cross-service hops actually observed succeeding in this run: `media-storage` ↔ `voice-speech` (`200`/`200`/`200`), `messaging-gateway` ↔ `conversation-brain` (`200`, including `consent_accept` and `birth_confirm` interactive button replies), `conversation-brain` ↔ `astrology-kundli` (`200`/`200`), `conversation-brain` ↔ `orders-payments` (`credits.released` `200`), `orders-payments` ↔ `conversation-brain` (`payment.confirmed` `automatic_gateway` + `manual_admin` `200`).

## 4. Unapproved Choices
- **`test_e2e_1` accepting HTTP `422` from `voice-speech` `POST /v1/stt` and substituting `"I need help"`:** `D-070` approved driving `e2e#1` via `media-storage` → `voice-speech /v1/stt` → `conversation-brain /v1/turns`, NOT silently accepting STT `422` failure.
- **`D-069` partially unimplemented:** `D-069` explicitly required overdue `burst_buffers` recovery in `e2e#4a`, which is missing from `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py`.
- **Commit `a686ccd` (`5.1`) scope drift:** Modified `docs/build/phases/P9/verify.md` and `docs/tech/BUILD.md` alongside `5.1` (outside `5.1.folders: ["tests/e2e/"]`; looks like leftover P9 closeout files committed together).
- **DAG note:** `5.1.depends_on` omits `1.2-fix1`, `1.4-fix1`, `1.6-fix1` (all are `done` in `docs/build/state.json`).
- **Working tree state:** `.agents/*`, `AGENTS.md`, and `docs/build/state.json` (setting `5.1` to `done` with commit `a686ccd`) currently have uncommitted modifications.

## 5. Not Checked
- **Full unsandboxed P0–P9 Postgres-backed regression suite** (`uv run pytest libs/ infra/ tools/ services/llm/ services/orders-payments/ services/astrology-kundli/ services/conversation-brain/ services/messaging-gateway/`): permission prompt timed out after 60s waiting for user response, so it was not run.
- **`media-storage` and `voice-speech` Postgres integration tests:** deliberately not run against live `db_media` / `db_voice` because they `TRUNCATE` live tables when `*_TEST_DATABASE_URL` is unset (see Finding #7).
- **`e2e#7` real external providers** (WhatsApp Cloud, Razorpay sandbox, Prokerala, Navana/Bolna, live LLM keys): manual human checks per team rules.
- **Note on `structured_json` under `LLM_PROVIDER_MODE=fake`:** `FakeProviderAdapter` always returns plain text `"Namaste! Aapka din shubh ho."`. Because `llm` received 0 `POST /v1/generate` calls during E2E, `scripture_remedy_enrichment` and `context_empathy` (which request `structured_json`) were not exercised live in fake mode.

## 6. Human Checks (`e2e#7` — real providers, run manually)
1. Configure real credentials (`*_MODE=real`) and start stack with `docker compose up -d` (never run `tests/e2e/` against real providers).
2. Send a real WhatsApp text, voice note, and interactive button reply from a test phone; verify STT transcript, onboarding, kundli chart PNG playback, and delivery receipts (`Accepted → Delivered → Read`).
3. Complete a Razorpay sandbox test payment and verify webhook HMAC validation, atomic credit grant, and reachable `payment.confirmed` Pandit ji reply.
4. Confirm a Prokerala-generated birth chart (D1/D9/Vimshottari Dasha/Yogas) matches a trusted Panchang reference within tolerance.
5. Listen to Navana/Bolna TTS voice notes (`audio/ogg; codecs=opus`) for Devanagari pronunciation, pause stitching, and audio clarity.
6. Confirm live LLM Pandit ji tone, `SAAR` summary accuracy, and absence of raw prompts/outputs in `db_llm.llm_usage_logs` and container logs.

## 7. Proposed DAG Changes
- Keep `P10` status `in_progress` (do **not** mark `P10` verified). Do not silently reopen `5.1`.
- **Add `5.1-fix1` (phase `P10`)**:
  - `depends_on`: `["5.1"]`
  - `folders`: `["services/messaging-gateway/", "services/llm/", "tests/e2e/", "docker-compose.yml"]` (narrow to drop `services/llm/` if `structured_json` fake-mode handling is deferred, and drop `docker-compose.yml` if `/readyz` is deferred)
  - Scope:
    1. Make `FakeWhatsAppAdapter` able to serve a real local/fixture voice URL in fake mode so `e2e#1` runs end-to-end through `messaging-gateway` webhook → `media-storage` → `voice-speech` STT (`200`) → `conversation-brain` (keeping `force_media_fetch_error_*` failing for `e2e#1b`).
    2. Use a real minimal valid OGG/Opus fixture in `e2e#1`; require HTTP `200` from `/v1/stt`; assert `crisis_self_harm` alert and `safety_turn` hold release note.
    3. Make `e2e#2` complete probing (`max_free_probes=2`), wait deterministically on `r5` (fixing the race into `e2e#4a`), and assert welcome credit grant, `llm` `free_reading`, `image` chart delivery, Part 1 `Accepted`, and `COMMITTED` hold.
    4. Extend `e2e#3a` with open 24h window: 0-credit follow-up, new paid genre precautionary notice, paywall link, Razorpay webhook, reachable `payment.confirmed` reply, paid reading (`llm` `paid_reading` + `SAAR` + `voice-speech` TTS split + hold heartbeat + Part 1 commit). (Also add schema-valid JSON fallback in `FakeProviderAdapter` if `context_empathy` / `scripture_remedy_enrichment` `structured_json` calls run in fake mode.)
    5. Open 24h window in `e2e#3b` and assert reachable `manual_admin` notice + duplicate-UTR `critical` alert (and `voice_store_error` notice/alert in `e2e#1b`).
    6. Add overdue `db_gateway.burst_buffers` recovery to `e2e#4a` (`D-069`) and tighten `crisis_checkin_jobs` terminal-status assertion.
    7. Make `e2e#6` inspect `llm` logs and actual `llm_usage_logs` rows after `llm` has served real fake-mode generation calls.
    8. Fix `docker-compose.yml:183` `voice-speech` healthcheck to `/readyz` (optional).
- **Optional hygiene fix tasks (outside P10 core E2E, recommend before relying on `make test` against live Compose):**
  - `1.2-fix2` (`services/media-storage/tests/`) and `2.3c-fix1` (`services/voice-speech/tests/`): add session-scoped isolated test-DB `conftest.py` fixtures so `make test` cannot `TRUNCATE` live `db_media` / `db_voice`.
- **Tasks to mark `stale`:** None currently. (If `FakeWhatsAppAdapter` signature/behavior changes in `5.1-fix1`, add targeted unit coverage for it inside `5.1-fix1`.)
- **DAG cleanup:** Optionally add `1.2-fix1`, `1.4-fix1`, `1.6-fix1` to `5.1.depends_on` for completeness.
