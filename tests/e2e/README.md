# End-to-End Integration Suite (`tests/e2e/`)

Full-stack Docker Compose E2E tests exercising PostgreSQL 18 and all 7 microservices together with **every external provider forced to its fake/test double** (`D-068`).

> **Safety guard:** `conftest.py` includes a session-scoped pre-flight check verifying all running service containers have `*_MODE=fake`. Never run `uv run pytest tests/e2e/` against the default `docker compose up` stack (`*_MODE=real`).

## Start the Fake-Mode Stack

Run from the repository root:

```bash
docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d
```

`docker-compose.e2e.yml` forces:
- `LLM_PROVIDER_MODE=fake` (`llm`, `:8003`)
- `RAZORPAY_MODE=fake` (`orders-payments`, `:8006`)
- `PROKERALA_MODE=fake` (`astrology-kundli`, `:8005`)
- `NAVANA_MODE=fake`, `BOLNA_MODE=fake`, `LOCAL_VOICE_MODE=fake` (`voice-speech`, `:8002`)
- `DEFAULT_CHANNEL=whatsapp`, `GATEWAY_WHATSAPP__MODE=fake` (`messaging-gateway`, `:8001`)
- `MEDIA_ALLOW_PRIVATE_SOURCE_URLS=true` (`media-storage`, `:8007`)

Stop the stack when finished:

```bash
docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml down
```

## Run Tests

From the repository root (`test_e2e_4b` invokes `make lint` and `.agents/scripts/*.py` relative to repo root, and `test_e2e_4a` calls `docker compose restart`):

```bash
# Full E2E suite (10 tests)
uv run pytest tests/e2e/ -v

# Single module
uv run pytest tests/e2e/test_e2e_contracts_and_auth.py -v

# Dry-run checks (no stack required)
uv run pytest --collect-only tests/e2e/
uv run ruff check tests/e2e/
uv run ruff format --check tests/e2e/
uv run mypy tests/e2e/
```

## Environment Variables

`conftest.py` reads `os.getenv(...)` directly and does **not** auto-load `.env`. If your local `.env` overrides defaults in `docker-compose.yml`, export the same values into your shell before running `pytest`:

| Variable | Default |
| :--- | :--- |
| `E2E_MESSAGING_GATEWAY_URL` | `http://127.0.0.1:8001` |
| `E2E_VOICE_SPEECH_URL` | `http://127.0.0.1:8002` |
| `E2E_LLM_URL` | `http://127.0.0.1:8003` |
| `E2E_CONVERSATION_BRAIN_URL` | `http://127.0.0.1:8004` |
| `E2E_ASTROLOGY_KUNDLI_URL` | `http://127.0.0.1:8005` |
| `E2E_ORDERS_PAYMENTS_URL` | `http://127.0.0.1:8006` |
| `E2E_MEDIA_STORAGE_URL` | `http://127.0.0.1:8007` |
| `POSTGRES_HOST` / `POSTGRES_PORT` | `127.0.0.1` / `5433` |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` | `postgres` / `postgres` |
| `INTERNAL_API_KEY` | `change-me-internal-api-key` |
| `ADMIN_API_KEY` | `change-me-admin-api-key` |
| `GATEWAY_WHATSAPP__APP_SECRET` | `change-me-whatsapp-app-secret` |
| `RAZORPAY_WEBHOOK_SECRET` | `change-me-razorpay-webhook-secret` |

## Test Files & Side Effects

| File | Cases | Notes |
| :--- | :--- | :--- |
| `test_e2e_contracts_and_auth.py` | `e2e#5` | `/healthz`, `/readyz`, `401`/`403` auth checks on all 7 services |
| `test_e2e_flow1_voice_crisis.py` | `e2e#1`, `e2e#1b` | Synthetic OGG -> STT -> pre-queue crisis bypass (`14416`) & hold release; failed media burst handling |
| `test_e2e_flow2_onboarding_kundli.py` | `e2e#2`, `e2e#2b` | Onboarding consent -> Jaipur kundli + chart -> probing; fingerprint dedup & `kundli_snapshots` PII columns |
| `test_e2e_flow3_payments_and_readings.py` | `e2e#3a`, `e2e#3b` | Razorpay webhook & credit hold; **temporarily toggles global `active_payment_mode` to `manual_upi`** (restores prior value in `finally:`) |
| `test_e2e_flow4_recovery_and_hygiene.py` | `e2e#4a`, `e2e#4b`, `e2e#6` | **Restarts `messaging-gateway`, `conversation-brain`, `orders-payments`**; runs `make lint`, `tests_lock.py check`, `check_dag.py`; checks `llm_usage_logs` columns |

Real-provider smoke checks (`e2e#7`: live WhatsApp, Razorpay sandbox, Prokerala, Navana/Bolna, LLM) are manual human checks listed in `docs/build/phases/P10/5.1/cases.md`.

## Test Lock Note

All `tests/e2e/*.py` files are locked in `docs/build/test-lock.json`. Get approval and use `python3 .agents/scripts/tests_lock.py` before editing them.
