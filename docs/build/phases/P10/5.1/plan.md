# Plan — Task 5.1: End-to-End Integration Suite (`docker compose up`)

*Scoped strictly to `tests/e2e/` per `dag.json`. No production service code is modified under this task.*

## 1. Files to Create (`tests/e2e/`)

Because this task is an E2E verification suite (no service `domain/`/`application/`/`adapters/` changes), files are organized by test responsibility inside `tests/e2e/`:

- `tests/e2e/__init__.py` — package marker (keeps `mypy --strict` and `pytest --import-mode=importlib` clean).
- `tests/e2e/docker-compose.e2e.yml` — Compose override switching **every** external provider to its test double without modifying the root `docker-compose.yml`:
  - `llm`: `LLM_PROVIDER_MODE=fake`
  - `orders-payments`: `RAZORPAY_MODE=fake`
  - `astrology-kundli`: `PROKERALA_MODE=fake`
  - `voice-speech`: `NAVANA_MODE=fake`, `BOLNA_MODE=fake`, `LOCAL_VOICE_MODE=fake`
  - `messaging-gateway`: `WHATSAPP_MODE=fake`, `WHATSAPP_APP_SECRET=e2e-whatsapp-secret`, `WHATSAPP_VERIFY_TOKEN=e2e-verify-token`
  - `media-storage`: `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true` (so inbound voice bursts can fetch synthetic OGG/Opus bytes from a local HTTP test fixture server on the host/bridge network, never from the internet).
- `tests/e2e/conftest.py` — session/function fixtures:
  - Service base URLs (`http://127.0.0.1:8001`..`:8007`) and Postgres DSNs (`db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`) reading from env with local Compose defaults.
  - Pre-flight safety assertion: verifies `/healthz` & `/readyz` on all 7 services and **fails fast** if any service is not running in `fake` mode (prevents accidentally hitting real providers).
  - HTTP client helpers with propagated `X-Internal-Api-Key`, `X-Admin-Api-Key`, `X-Caller-Service`, `X-Operator-Id`, `X-Trace-Id`, and `X-Idempotency-Key`.
  - HMAC-SHA256 signers for WhatsApp (`X-Hub-Signature-256`) and Razorpay (`X-Razorpay-Signature`).
  - Minimal synthetic OGG/Opus audio HTTP fixture server (ephemeral port, reachable by `media-storage` during `e2e#1`).
  - Async polling helper (`wait_until`) with clear timeout diagnostics.
  - Isolated per-test user/phone generator (`9199000...`) so tests never collide with each other or leave ambiguous state.
- `tests/e2e/test_e2e_health_and_auth.py` — covers `e2e#5` (all 7 `/healthz` + `/readyz` `200`, missing API key `401`, missing `X-Caller-Service` / `X-Operator-Id` `403`).
- `tests/e2e/test_e2e_flow1_voice_crisis.py` — covers `e2e#1` (inbound voice burst → `media-storage` → parallel `voice-speech` STT → pre-queue deterministic Crisis Gate bypass `14416` while paid hold is active, 30m check-in scheduled, hold released via outbox) and `e2e#1b` (failed voice media fetch → parent burst `failed`, no partial forward, rate-limited retry notice + ops alert).
- `tests/e2e/test_e2e_flow2_onboarding_kundli.py` — covers `e2e#2` (consent → birth collection for `Jaipur` → gazetteer + `knd_xxx` + `1080×1350` PNG in `media-storage` → durable probing w/ 0 hold → lazy welcome credit → overview + chart delivery + commit) and `e2e#2b` (fingerprint dedup + zero PII in `db_astrology` / `db_media`).
- `tests/e2e/test_e2e_flow3_payments_reading.py` — covers `e2e#3a` (in-context follow-up at 0 credits → new paid genre paywall → Razorpay webhook `payment_link.paid` → `payment.confirmed` reachability-gated callback → paid reading + heartbeat + TTS split + `SAAR` + commit on Part 1 `Accepted`) and `e2e#3b` (Manual UPI UTR claim → admin approve → `payment.confirmed` w/ `verification_source="manual_admin"`, plus cross-user duplicate UTR `409` + critical alert).
- `tests/e2e/test_e2e_flow4_recovery_and_privacy.py` — covers `e2e#4a` (container restart recovery for overdue burst in `db_gateway`, overdue 30m crisis check-in in `db_brain`, and >10m orphan hold auto-release in `db_orders` via `docker compose restart`) and `e2e#6` (zero raw user prompts/outputs in `db_llm.llm_usage_logs`).

## 2. Contracts, Tables & Migrations Involved
- **No migrations or schema changes.**
- **HTTP Contracts Exercised:** `messaging-gateway.yaml`, `voice-speech.yaml`, `llm.yaml`, `conversation-brain.yaml`, `astrology-kundli.yaml`, `orders-payments.yaml`, `media-storage.yaml`.
- **Events Exercised:** `user.turn.received`, `message.delivery.updated`, `payment.confirmed`, `credits.released`, `ops.alert.emitted` (`docs/tech/contracts/events.md`).
- **DBs Inspected (read-only assertions + test-only seed for `e2e#4a`):** `db_gateway`, `db_voice`, `db_llm`, `db_brain`, `db_astrology`, `db_orders`, `db_media`.

## 3. Order of Work
1. Write `tests/e2e/docker-compose.e2e.yml`, `tests/e2e/__init__.py`, and `tests/e2e/conftest.py`.
2. Write the 5 test modules covering `e2e#1`, `e2e#1b`, `e2e#2`, `e2e#2b`, `e2e#3a`, `e2e#3b`, `e2e#4a`, `e2e#5`, `e2e#6` (leaving `e2e#7` documented as human check in `cases.md`).
3. Lock all test files with `python3 .agents/scripts/tests_lock.py lock tests/e2e/*.py`.
4. Bring up the stack with the fake-mode override (`docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d`) and run `test-runner` on `pytest tests/e2e/` plus `e2e#4b` (`make lint`, `tests_lock.py check`, `check_dag.py`).
5. Restore/report stack state cleanly after the run.

## 4. Deliberately Not Doing
- No changes to any service source code, Dockerfiles, root `docker-compose.yml`, `pyproject.toml`, or `Makefile`.
- No real external provider calls (`WHATSAPP_MODE`, `RAZORPAY_MODE`, `PROKERALA_MODE`, `NAVANA_MODE`, `BOLNA_MODE`, `LLM_PROVIDER_MODE` are all forced to `fake`).
- No automatic execution of `e2e#7` (real-provider smoke checks remain human checks).

## 5. Decision Recorded (`D-068`)
- **Selected Option A:** Run `docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d` during the E2E run (reusing local ports `:8001`–`:8007`, forcing all external providers to `fake`, leaving root `docker-compose.yml` and `.env` untouched).
