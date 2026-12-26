# Task `1.6b` Build Report

## Round 1 - FAIL

| Check | Command | Result |
|---|---|---|
| Test-lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 65 locked test file(s) unchanged`) |
| Workspace lint gate | `make lint` | FAIL (exit 2 at `uv run ruff check .`) |
| Ruff lint | `uv run ruff check .` | FAIL (5 errors: 4x `E501`, 1x `I001`) |
| Ruff format | `uv run ruff format --check .` | FAIL (`3 files would be reformatted`) |
| Type check (`mypy --strict`) | `uv run mypy .` | FAIL (3 `[var-annotated]` errors in locked integration test file) |
| Layer boundaries | `uv run lint-imports` | PASS (`Contracts: 6 kept, 0 broken`) |
| Task 1.6b unit + contract + coverage | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests/unit services/orders-payments/tests/contract --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80` | PASS (`29 passed`, `91.38%` coverage >= `80%`) |
| Postgres 18 integration tests | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests/integration` | PASS (`27 passed`) |
| Full `orders-payments` regression suite | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests` | PASS (`56 passed`) |
| Full monorepo regression suite | `RAZORPAY_MODE=fake uv run pytest` | FAIL (`217 passed, 3 failed` — all 3 are `make lint` wrappers) |

### Root Causes
1. **Code (fixed):** 4 `E501` line-length violations, 1 `I001` import-sort issue, and 3 unformatted source files in `services/orders-payments/src/`.
2. **Locked Test (requires user approval):** 3 `mypy --strict` `[var-annotated]` errors in `services/orders-payments/tests/integration/test_postgres_manual_claims_admin_expiry_and_anonymize_integration.py` (lines 633, 667, 1135) where `dict((await session.execute(text(...))).all())` lacks explicit `dict[str, str]` / `dict[str, int]` annotations.

## Round 2 - PASS

| Check | Command | Result |
| :--- | :--- | :--- |
| Test-lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 65 locked test file(s) unchanged`) |
| Lint, format, types & boundaries | `make lint` | PASS (`ruff check`: 0 issues; `ruff format --check`: 265 formatted; `mypy .`: 0 issues in 225 files; `lint-imports`: 6 kept, 0 broken) |
| Unit + contract + coverage | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests/unit services/orders-payments/tests/contract -v --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80` | PASS (`29 passed`, `91.39%` coverage >= `80%`) |
| Integration tests (Postgres 18) | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests/integration -v` | PASS (`27 passed`) |
| Full `orders-payments` suite | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests -v` | PASS (`56 passed`) |
| Full monorepo suite | `WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest` | PASS (`220 passed`) |
| Beyond-green audit | `grep` + manual check vs `cases.md` | PASS (`0` skips/xfail/test-detection; `1.6b#01`–`1.6b#11` covered) |

- **Not run:** `1.6b#12` (human Docker Compose smoke check on `:8006`).

## Post-Quality Verification - PASS

Applied behaviour-preserving quality cleanups (#1 version-guarded `ServiceConfigCache` + batch `upsert_many` + cache warm on `get_value` miss; #2 shared `grant_purchase_credits_for_order` helper in `application/_helpers.py`; #9 injected `allowed_keys` into `ConfigUseCase` and removed unused `clock` on `GetMetricsUseCase`; #10 updated `services/orders-payments/README.md`).

| Check | Command | Result |
| :--- | :--- | :--- |
| Test-lock integrity | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 65 locked test file(s) unchanged`) |
| Lint, format, types & boundaries | `make lint` | PASS (`ruff check`: 0 issues; `ruff format --check`: 265 formatted; `mypy .`: 0 issues in 225 files; `lint-imports`: 6 kept, 0 broken) |
| Unit + contract + coverage | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests/unit services/orders-payments/tests/contract -v --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80` | PASS (`29 passed`, `91.35%` coverage >= `80%`) |
| Integration tests (Postgres 18) | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests/integration -v` | PASS (`27 passed`) |
| Full `orders-payments` suite | `RAZORPAY_MODE=fake uv run pytest services/orders-payments/tests -v` | PASS (`56 passed`) |
| Full monorepo suite | `WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest` | PASS (`220 passed`) |

## Task Summary

- **Task:** `1.6b` — `orders-payments` Manual UPI Claims, Admin Refunds/Config, Expiry Workers & Anonymizer
- **Status:** `awaiting_commit`
- **Human checks (`1.6b#12`):**
  1. Run `docker compose up -d --build postgres orders-payments` (with `.env` populated).
  2. Run `docker compose ps orders-payments` -> expect `Up (healthy)`.
  3. Run `curl -s http://127.0.0.1:8006/healthz && curl -s http://127.0.0.1:8006/readyz` -> expect `{"status":"ok"}` for both.
  4. Run `curl -s -H "X-Admin-Api-Key: <ADMIN_API_KEY>" -H "X-Operator-Id: ops_smoke" http://127.0.0.1:8006/v1/admin/config` -> expect `200` `OrdersEnvelope` with `status="Success"` and seeded runtime config.
- **Not done / deferred:**
  - `1.6b#12` human Docker Compose smoke check (not run in automated CI).
  - Non-behaviour-preserving quality-review risk items (#3–#8) left unchanged per behaviour-preservation rule (available for phase verification or follow-up).
- **Commit message:** `feat(orders-payments): add manual UPI claims, admin APIs, expiry workers, anonymizer, and Docker wiring`
