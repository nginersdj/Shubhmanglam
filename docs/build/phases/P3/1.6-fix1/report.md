# Task 1.6-fix1 — Build & Verification Report

## Test Rounds

### Round 1 — FAIL
- **Locked tests:** PASS (`OK: 67 locked test file(s) unchanged`)
- **DAG check:** PASS (`OK`)
- **Lint & type check (`make lint`):** FAIL (`ruff check .` PASS; `ruff format --check .` PASS; `mypy .` 1 error at `services/orders-payments/src/orders_payments/adapters/db/repositories.py:884` — `ReturningInsert[str]` assigned to `Insert` variable `stmt`)
- **Import linter (`uv run lint-imports`):** PASS (`Contracts: 6 kept, 0 broken`)
- **`orders-payments` tests + coverage:** PASS (`64 passed in 7.80s`; `92.58%` combined coverage >= 80%)
- **Full monorepo regression:** FAIL (`3 failed, 225 passed` — all 3 failures were `make lint` tests failing on the same `mypy` error)
- **Fix applied:** Split `insert_stmt` and `upsert_stmt` variables in `SqlAlchemyIdempotencyRepository.save()` (`services/orders-payments/src/orders_payments/adapters/db/repositories.py`).

### Round 2 — PASS
- **Locked tests:** PASS (`OK: 67 locked test file(s) unchanged`)
- **Lint & type check (`make lint`):** PASS (`ruff check .`, `ruff format --check .`, `mypy .` 0 issues in 227 files, `lint-imports` 6 kept / 0 broken)
- **`orders-payments` tests + coverage:** PASS (`64 passed in 7.63s`; `92.58%` combined coverage — `domain` 95.83%, `application` 91.55%)
- **Full monorepo regression:** PASS (`228 passed in 40.26s`)
- **Not run:** `1.6-fix1#9` (human check for live Docker Compose restart with `.env` secrets and `RAZORPAY_MODE=real`).

### Quality Review & Post-Quality Verification — PASS
- **Applied behaviour-preserving cleanups:**
  1. Updated `services/orders-payments/README.md` to reflect `1.6-fix1` (`verification_source="manual_admin"`, `OrdersSettings` defaults, 72h cutoff, idempotency operation names, and local `uvicorn` env vars).
  2. Extracted `replay_idempotency()` in `services/orders-payments/src/orders_payments/application/_helpers.py` and deduplicated 14 repeated idempotency lookup/replay blocks across `admin_use_case.py`, `hold_use_case.py`, and `spend_use_case.py`.
  3. Added docstring on `IdempotencyRepository.save()` in `services/orders-payments/src/orders_payments/ports/repositories.py`.
- **Post-quality verification:**
  - Initial post-quality run caught a 1-char `E501` line length (89 > 88) on the new `replay_idempotency` docstring in `_helpers.py:113`; shortened and re-ran.
  - Final post-quality run: **PASS** — `python3 .agents/scripts/tests_lock.py check` (`OK: 67 locked test file(s) unchanged`), `make lint` (`ruff`, `ruff format`, `mypy` 0 issues in 227 files, `lint-imports` 6 kept / 0 broken), `orders-payments` (`64 passed`, combined coverage `93%` — `domain` `95.83%`, `application` `91.59%`), full monorepo suite (`228 passed in 39.43s`).

---

## Final Summary

- **Task:** `1.6-fix1` — `orders-payments` Contract Alignment, Concurrent Idempotency, 72h Cutoff, Client/CLI Tests & Settings Defaults
- **Result:**
  - **Unit + Contract + Postgres Integration (`orders-payments`):** PASS (`64 passed`; `domain` `95.83%`, `application` `91.59%`, combined `93%`) — `WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest services/orders-payments/tests --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing`
  - **Full Monorepo Regression:** PASS (`228 passed`) — `WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest`
  - **Lint / Format / Typecheck / Import Contracts:** PASS — `make lint`
  - **Locked Tests:** PASS — `python3 .agents/scripts/tests_lock.py check` (`OK: 67 locked test file(s) unchanged`)
  - **Human (`1.6-fix1#9`):** PASS (confirmed by user)
- **Human Checks (`1.6-fix1#9`):**
  1. Copy `.env.example` to `.env` (or update existing `.env`) with non-empty `APPROVAL_TOKEN_SECRET` and `ANONYMIZATION_SALT` (plus optional Razorpay test keys).
  2. Run `docker compose up -d --force-recreate orders-payments`.
  3. Run `docker compose ps orders-payments` and `curl -s http://localhost:8006/readyz` → expect `Up (healthy)` and `200 {"status":"ok"}`.
- **Not Done (Deferred per `D-040` / quality review non-behaviour-preserving items):**
  - Deferred in `D-040`: `00:15 IST` lot-expiry cron alignment, `RazorpayAdapter` HTTP `429` retry policy, per-hold UoW isolation in orphan sweep, cross-user UTR DB-race ops alert, splitting `credits_refunded` metrics.
  - Deferred behaviour/interface items from quality review (#3 required repo kwargs, #4 explicit-`order_id` 72h cutoff / strict `>`, #5 re-read on `save() == False`, #6 startup warning for empty `APPROVAL_TOKEN_SECRET`, #7 integration fixture deduplication requiring lock updates).
- **Suggested Commit Message:** `fix(orders-payments): align manual_admin contract, concurrent idempotency, 72h cutoff, and settings defaults`
