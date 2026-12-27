# Test Cases — Task 5.1: End-to-End Integration Suite (`docker compose up`)

*Designed strictly from `docs/tech/00-baseline.md`, `docs/tech/01-code-architecture.md`, `docs/tech/02-orchestration.md`, `docs/tech/DECISIONS.md`, `docs/tech/contracts/flows.md`, `docs/tech/contracts/events.md`, and `docs/build/phases/P10/card.md`.*

## External Provider Test-Double Matrix (Mandatory Before Automated Runs)

Per team rules, automated E2E runs never call real external providers. All services must be started with test doubles:

| Service | Env Switch(es) | Notes |
| :--- | :--- | :--- |
| `llm` (`:8003`) | `LLM_PROVIDER_MODE=fake` | Uses `FakeProviderAdapter`; zero external API calls |
| `orders-payments` (`:8006`) | `RAZORPAY_MODE=fake` | Uses `FakeRazorpayAdapter` + local HMAC webhook signing |
| `astrology-kundli` (`:8005`) | `PROKERALA_MODE=fake` | Falls back / calculates locally via `pyswisseph` |
| `voice-speech` (`:8002`) | `NAVANA_MODE=fake`, `BOLNA_MODE=fake`, `LOCAL_VOICE_MODE=fake` | Deterministic fake STT/TTS |
| `messaging-gateway` (`:8001`) | `WHATSAPP_MODE=fake` | Uses `FakeWhatsAppAdapter` (in-memory/DB outbound; no Meta Graph calls) |
| `media-storage` (`:8007`) | `MEDIA_STORAGE_BACKEND=local_volume` | Local Docker volume `/data/media`; optional `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true` if serving test audio over local HTTP |

---

## Case List

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `e2e#1` | `P10/card.md`, `BUILD.md` Task 5.1, `flows.md` §1, `02-orchestration.md` §2, `D-013`, `D-018` | `integration` | All 8 containers healthy with fake providers; allowlisted user has an active paid reading / `ACTIVE` credit hold (`hld_xxx`) in `db_orders` and `db_brain` | Signed WhatsApp webhook delivers a multi-item burst containing voice note(s) + text expressing self-harm/crisis; `messaging-gateway` fetches audio into `media-storage` (`med_xxx`), settles burst, calls `voice-speech` `POST /v1/stt` in parallel, and posts `user.turn.received` to `conversation-brain` | Webhook ACKs `200` (`<500ms`); audio persists in `db_media.media_records`; STT transcript reaches `conversation-brain` with `original_modality="voice"`; pre-queue deterministic Crisis Gate bypasses the turn queue (0 LLM, 0 Voice), sends Tele-MANAS `14416` text via `messaging-gateway`, schedules 30m check-in in `db_brain`, emits urgent alert, and releases the active hold (`safety_turn`) via outbox so `db_orders` shows hold released |
| `e2e#1b` | `flows.md` §1, `events.md` §1, `D-013`, `D-024` | `integration` | All 8 containers healthy with fake providers; allowlisted user exists | Signed WhatsApp webhook delivers a burst where one voice note's `media-storage` download fails (invalid/unreachable `source_url`) | `messaging-gateway` marks the parent `burst_buffers` row `failed`, does **not** forward a partial burst to `conversation-brain`, and sends a rate-limited retry notice (`voice_store_error`) with an ops alert |
| `e2e#2` | `P10/card.md`, `BUILD.md` Task 5.1, `flows.md` §2 & §3, `D-014`, `D-023` | `integration` | All 8 containers healthy with fake providers; brand-new allowlisted user (no `db_brain` user or `db_orders` wallet) | User sends first message → accepts onboarding consent → provides birth details (`Jaipur`, date, time, accuracy) via WhatsApp turns → replies to durable probing question(s) | `astrology-kundli` resolves `Jaipur` via bundled gazetteer, creates immutable `knd_xxx` (using `pyswisseph`/fake Prokerala), renders `1080×1350` parchment PNG and uploads to `media-storage` (`med_chart`, permanent TTL); probing completes with `0` credit hold; `orders-payments` lazily grants welcome credit on `entitlements/check` and reserves hold; `conversation-brain` generates overview, sends chart image + Part 1 via `messaging-gateway`, and commits hold on Part 1 `Accepted` |
| `e2e#2b` | `flows.md` §2, `00-baseline.md` §5, `REQ-ASTRO-*` | `integration` | `knd_xxx` and `med_chart` created in `e2e#2` | Caller submits identical normalized birth details again to `POST /v1/kundlis` and checks `db_astrology` / `db_media` tables | Returns existing `knd_xxx` (fingerprint dedup); `db_astrology` and `db_media` contain zero user PII (no phone number, WhatsApp ID, or user name) |
| `e2e#3a` | `P10/card.md`, `BUILD.md` Task 5.1, `flows.md` §3 & §4, `events.md` §3, `D-014`, `D-021`, `D-022` | `integration` | User from `e2e#2` has already received initial overview (fetched chart context) and has `0` remaining credits | 1) User asks an in-context follow-up → 2) User asks a new paid astrology genre → 3) Receives precautionary notice & paywall link (`POST /v1/payments/start`) → 4) Signed Razorpay webhook (`payment_link.paid`) arrives at `orders-payments` → 5) `payment.confirmed` callback reaches `conversation-brain` → 6) User confirms/asks paid reading | Step 1 answers at `0` credits; Step 2 triggers `entitlements/check` (`eligible: false`, HTTP `200`) and paywall link; Step 4 grants pack credits atomically (ledger + FIFO lot) and enqueues `payment.confirmed`; Step 5 verifies `reachability` via `messaging-gateway` before replying; Step 6 reserves hold, heartbeats, calls `astrology-kundli` + `llm` (`paid_reading` + `SAAR`) + `voice-speech` TTS (self-contained split), sends Part 1 (+ `SAAR`), and commits hold on Part 1 `Accepted` |
| `e2e#3b` | `flows.md` §4, `events.md` §3, `D-025` | `integration` | User has `AWAITING_PAYMENT` Manual UPI order in `db_orders` | User submits a valid UTR via turn/API → `orders-payments` creates `PENDING_VERIFICATION` claim → operator approves claim via `POST /v1/admin/manual-claims/{clm_id}/approve` (`X-Admin-Api-Key` + `X-Operator-Id`) | Claim becomes `APPROVED`, order `PAID`, credits granted atomically, and `payment.confirmed` callback with `verification_source="manual_admin"` reaches `conversation-brain`, which checks `reachability` and sends confirmation. Duplicate UTR submitted by a different user is rejected with `409` + critical alert |
| `e2e#4a` | `P10/card.md`, `BUILD.md` Task 5.1, `02-orchestration.md` §6, `D-015` | `integration` | All 8 containers healthy with fake providers | Seed/create: (i) an overdue collecting burst in `db_gateway.burst_buffers`, (ii) an overdue 30m crisis check-in job in `db_brain` (`run_at <= now()`), and (iii) an active hold in `db_orders.credit_holds` with `last_heartbeat_at < now() - 10 minutes`; restart `messaging-gateway`, `conversation-brain`, and `orders-payments` containers | After containers return healthy, `messaging-gateway` resumes and delivers the overdue burst, `conversation-brain` executes the overdue crisis check-in (reachability-gated), and `orders-payments` auto-releases the orphan hold (`timeout_auto_release`) and delivers `credits.released` to `conversation-brain` |
| `e2e#4b` | `00-baseline.md` §7, `02-orchestration.md` §6, `P10/card.md` | `integration` | Running monorepo stack after E2E suite | Run `make lint` (`ruff` + `mypy --strict` + `import-linter`) plus `tests_lock.py check` and `check_dag.py` | All lint, type-check, architecture boundary, test-lock, and DAG checks exit `0` |
| `e2e#5` | `00-baseline.md` §4–5, §7 | `contract` | Running containers `:8001`–`:8007` | Hit `/healthz` and `/readyz` on all 7 services; send unauthenticated request to an internal endpoint and missing `X-Operator-Id` to an `/v1/admin/*` endpoint on each service | All 7 `/healthz` and `/readyz` return `200`; missing API key returns `401`; missing `X-Caller-Service` / `X-Operator-Id` returns `403` |
| `e2e#6` | `00-baseline.md` §5, `DECISIONS.md` (`F-023`) | `integration` | E2E flows `e2e#1`–`e2e#3` have completed | Inspect `db_llm.llm_usage_logs` and container logs for `llm` | Zero raw user prompt text or LLM output appears in `db_llm.llm_usage_logs` |
| `e2e#7` | `00-baseline.md` §6, `P10/card.md` | `human` | Stack configured with real provider credentials (`*_MODE=real`) | 1) Send a real WhatsApp text + voice note + interactive reply from a test phone; 2) Complete a real Razorpay sandbox test payment and verify webhook credit grant; 3) Confirm Prokerala chart matches Panchang reference; 4) Listen to Navana/Bolna TTS audio quality and Devanagari pronunciation; 5) Confirm live LLM Pandit ji tone and `SAAR` | All 5 real-provider smoke checks behave accurately end to end |

---

## Notes & Coverage Mapping
- Covers all 4 acceptance test IDs in `dag.json`: `e2e#1`, `e2e#2`, `e2e#3`, `e2e#4` (sub-cases `1b`, `2b`, `3a`, `3b`, `4a`, `4b` keep each test focused and debuggable).
- Covers auth enforcement (`e2e#5`), PII-free logs (`e2e#6`), and real-provider human smoke checks (`e2e#7`).
- Written strictly inside `tests/e2e/` (matches `dag.json` `folders`).
- **Locked Test Files (`tests_lock.py lock`):**
  - `tests/e2e/__init__.py`
  - `tests/e2e/conftest.py`
  - `tests/e2e/test_e2e_contracts_and_auth.py` (`e2e#5`)
  - `tests/e2e/test_e2e_flow1_voice_crisis.py` (`e2e#1`, `e2e#1b`)
  - `tests/e2e/test_e2e_flow2_onboarding_kundli.py` (`e2e#2`, `e2e#2b`)
  - `tests/e2e/test_e2e_flow3_payments_and_readings.py` (`e2e#3a`, `e2e#3b`)
  - `tests/e2e/test_e2e_flow4_recovery_and_hygiene.py` (`e2e#4a`, `e2e#4b`, `e2e#6`)
- **Baseline run (before stack startup):** `9 failed, 1 passed` — all 9 service/DB tests fail with `ConnectError`/`ConnectionRefusedError` because the Docker Compose stack is not running inside this environment; `test_e2e_4b_monorepo_lint_test_lock_and_dag` already passes because `make lint`, `tests_lock.py check`, and `check_dag.py` pass on the current monorepo.
- **Pending decision before running against Docker Compose:** verify whether `docker-compose.yml` is already running with `*_MODE=real` and how `tests/e2e/` should handle container env overrides (e.g., a dedicated `docker-compose.e2e.yml` override file or `pytest` fixture env check) — to be decided in `plan.md`.
