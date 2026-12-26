# Task `1.6a` Report — `orders-payments` Razorpay Payments, Webhooks, Retry Worker & Fallback Toggle

## Round 1 — FAIL
- **Locked test hashes:** PASS (`OK: 62 locked test file(s) unchanged`)
- **Unit + Contract + Coverage:** PASS (`21 passed`, `91.33%` coverage >= `80%`)
- **Postgres Integration:** PASS (`19 passed`)
- **Import-Linter:** PASS (`6 kept, 0 broken`)
- **Failures:**
  - `worker/tasks.py`: duplicate `run_webhook_retry_once` (`ruff F811`, `mypy [no-redef]`).
  - `domain/upi_link.py`: `ruff SIM108` ternary operator preference.
  - `api/webhook_router.py`, `application/payment_use_case.py`: `ruff format --check` formatting diff.
  - 3 monorepo lint-dependent tests failed solely due to `make lint` exit 2.
- **Fix:** Removed duplicate `run_webhook_retry_once` in `worker/tasks.py`, simplified `generate_reference_code` to ternary in `domain/upi_link.py`, and formatted modified files with `uv run ruff format`.

## Round 2 — PASS
- **Locked test hashes:** PASS (`OK: 62 locked test file(s) unchanged`)
- **Lint, format, types & layer boundaries (`make lint`):** PASS (`ruff check .`, `ruff format --check .` (254 files), `mypy --strict` (214 files), `lint-imports` (6 kept, 0 broken))
- **Unit + Contract + Coverage:** PASS (`21 passed`, `91.39%` coverage >= `80%`)
- **Postgres Integration:** PASS (`19 passed`)
- **Full monorepo suite (`uv run pytest`):** PASS (`204 passed`)

## Quality Review & Post-Quality Verification
- Applied quality-reviewer findings #1, #2, #3 (fail-fast `RAZORPAY_MODE` validation), #4, #5, #6, #7, #8, #9, and #10:
  - Inline webhook ingestion inserts `WebhookJob(status=PROCESSING, locked_until=now+60s)` to prevent races with the 5s retry worker.
  - Both `RazorpayAdapter` and `FakeRazorpayAdapter` delegate HMAC verification to `shared.auth.verify_razorpay_signature` (fixing non-ASCII `TypeError`).
  - `bootstrap.py` validates `RAZORPAY_MODE` in `{"real", "fake"}` and adds `OrdersContainer.close()` so `main.py` drops the concrete `RazorpayAdapter` import.
  - `ProcessWebhookJobUseCase` checks currency mismatch and distinct `provider_payment_id` on already-`PAID` orders (`NEEDS_REVIEW` + critical alert), caps `last_error`, and extracts `_grant_credits_for_order()`.
  - `StartPaymentFlowUseCase` catches `PaymentProviderUnavailableError` specifically, expires `CREATED` orders if fallback fails, and extracts `_apply_manual_upi_activation()`.
  - `FakeWebhookJobRepository.claim_due_batch()` aligned with `SqlAlchemyWebhookJobRepository` (`PROCESSING` stale-lock reclaim + status/timestamp update).
  - Extracted shared router DI/trace helpers to `api/_deps.py` and updated `services/orders-payments/README.md`.
- **Post-quality verification (Round 3 -> Round 4):**
  - Fixed 2 minor `ruff` issues introduced during cleanup (`api/router.py` blank import line, `bootstrap.py` 89-char line).
  - Locked test hashes (`python3 .agents/scripts/tests_lock.py check`): PASS (`OK: 62 locked test file(s) unchanged`).
  - Lint, format, types & layer boundaries (`make lint`): PASS (`ruff check .`, `ruff format --check .` (255 files), `mypy --strict` (215 files), `lint-imports` (6 kept, 0 broken)).
  - Unit + Contract + Coverage (`uv run pytest services/orders-payments/tests/unit services/orders-payments/tests/contract --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80`): PASS (`21 passed`, `90.98%` >= `80%`).
  - Postgres Integration (`uv run pytest services/orders-payments/tests/integration`): PASS (`19 passed`).
  - Full monorepo suite (`uv run pytest`): NOT RUN on final pass (unsandboxed permission prompt timed out after 60s; last passed in Round 2 with `204 passed`).
  - Human check (`1.6a#10`): NOT RUN (optional real Razorpay sandbox verification outside automated CI).

## Summary
- **Task:** `1.6a` — `orders-payments` Razorpay Payments, Webhooks, Retry Worker & Fallback Toggle
- **Status:** `awaiting_commit`
- **Commit message:** `feat(orders-payments): add Razorpay payments, webhooks, retry worker, and UPI fallback`
