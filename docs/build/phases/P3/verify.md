# Phase P3 Verification Report

**Verdict:** `Phase P3: VERIFIED`

All Phase P3 tasks (`1.5a`, `1.5b`, `1.6a`, `1.6b`, `1.6-fix1`) are verified end to end against the specs, `docs/build/phases/P3/card.md`, earlier verified phases (`P0`, `P1`, `P2`), and `D-040`. All HIGH and MEDIUM findings from the prior `docs/build/phases/P3/verify.md` report are resolved, with zero blocking issues remaining. No files were modified by the verifier.

## Check 1 — Regression & Integrity Gates
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 67 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: PASS (`OK`)
- `make lint`: PASS (`ruff check .`: All checks passed; `ruff format --check .`: 267 files already formatted; `mypy .`: Success, no issues found in 227 source files; `lint-imports`: 6 kept, 0 broken — `media_storage`, `llm_service`, and `orders_payments` domain & application contracts all KEPT)
- Full monorepo suite (`WHATSAPP_MODE=fake VOICE_PROVIDER_MODE=fake LLM_PROVIDER_MODE=fake PROKERALA_MODE=fake RAZORPAY_MODE=fake STORAGE_MODE=fake uv run pytest -v`): PASS (`228 passed in 42.45s` against live Postgres 18 on `localhost:5433`)
- `orders-payments` standalone coverage (`... uv run pytest services/orders-payments/tests --cov=orders_payments.domain --cov=orders_payments.application --cov-report=term-missing --cov-fail-under=80 -v`): PASS (`64 passed in 8.43s`, `92.62%` combined coverage >= 80%)
  - Note: an initial run executed in parallel with the full suite hit a transient Postgres restart triggered by `infra/tests/integration/` (`the database system is shutting down`); re-running standalone passed `64/64`.
- Working tree (`git status -s`): only `docs/build/state.json` was modified before verification (`1.6-fix1` marked `done`, commit `bec943a2b8e04d84e1c452b7b689d0152f9da9da`, `current_task: null`). `services/orders-payments/pyproject.toml` adds no unapproved dependencies (`alembic`, `pydantic-settings`, `shared`, `uvicorn`).

## Check 2 — Requirement & Acceptance Test Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `AT-PAY-01` (`REQ-PAY-009`, `REQ-PAY-006`) | `test_1_5a_01_lazy_wallet_and_welcome_credit_once` | PASS |
| `AT-PAY-02` (`REQ-PAY-020`, `REQ-PAY-021`) | `test_1_5b_01_reserve_hold_idempotency_hash_mismatch_and_single_active_hold`, `test_1_5b_10_postgres_concurrency_single_active_hold_and_commit_vs_release` | PASS |
| `AT-PAY-03` (`REQ-PAY-022`, `D-014`) | `test_1_5b_02_release_orphan_holds_worker_timeout_and_ceiling` | PASS |
| `AT-PAY-04` (`REQ-PAY-022`, `D-014`) | `test_1_5b_03_heartbeat_active_ceiling_terminal_and_unknown_holds` | PASS |
| `AT-PAY-05` (`REQ-PAY-010`, `REQ-PAY-011`) | `test_1_5a_06_direct_spend_free_then_paid_post_confirm_edit` | PASS |
| `AT-PAY-06` (`REQ-PAY-011`) | `test_1_5b_04_atomic_profile_unlock_and_reading_lifecycle`, `test_1_5b_05_release_profile_unlock_hold_does_not_unlock_profile` | PASS |
| `AT-PAY-07` (`REQ-PAY-007`) | `test_1_5a_08_fifo_lot_allocation_skips_expired_and_orders_nulls_last`, `test_1_5a_08_direct_spend_consumes_credit_lots_in_fifo_order`, `test_1_5b_06_fifo_lot_allocation_release_and_commit` | PASS |
| `AT-PAY-08` (`REQ-PAY-012`–`014`, `D-021`) | `test_1_5a_11_catalog_offers_ordering_active_filter_and_noop_discounts`, `test_1_6a_01_razorpay_payment_start_30m_reuse_price_snapshot_and_expiry` | PASS |
| `AT-PAY-09` (`REQ-PAY-005`, `REQ-PAY-015`) | `test_1_6a_01_razorpay_payment_start_30m_reuse_price_snapshot_and_expiry` | PASS |
| `AT-PAY-10` (`REQ-PAY-018`) | `test_1_6a_02_razorpay_unavailable_no_fallback_and_adapter_retry` | PASS |
| `AT-PAY-11` (`REQ-PAY-016`, `REQ-PAY-019`) | `test_1_6a_04_concurrent_duplicate_webhooks_and_second_event_idempotent_grant` | PASS |
| `AT-PAY-12` (`REQ-PAY-017`) | `test_1_6b_01_manual_claims_submit_replay_duplicate_and_validation` | PASS |
| `AT-PAY-13` (`REQ-PAY-017`) | `test_1_6b_04_expire_stale_claims_orders_and_credit_lots` | PASS |
| `AT-PAY-14` (`REQ-PAY-024`, `REQ-PAY-028`) | `test_1_6b_07_admin_adjust_credits_positive_negative_fifo_and_guards`, `test_1_6b_09_anonymize_user_financials_all_8_tables_and_guards` | PASS |
| `AT-PAY-15` (`REQ-PAY-003`, `004`, `008`, `023`, `025`–`027`) | `test_1_6b_08_admin_config_kill_switch_release_override_and_metrics`, `test_1_6b_11_status_codes_admin_auth_validation_logs_and_docker`, `test_1_5a_13_balance_history_virtual_unknown_wallet_and_cursor_pagination`, `test_1_5a_15_auth_validation_service_disabled_and_8_status_mappings`, `test_1_5b_08_service_disabled_kill_switch_on_holds` | PASS |
| `AT-PAY-16` (`REQ-PAY-016`, `D-021`) | `test_1_6a_05_webhook_transient_failure_retry_backoff_and_recovery`, `test_1_6a_06_expired_order_amount_mismatch_and_unknown_order_needs_review` | PASS |
| `AT-PAY-17` (`REQ-PAY-018`) | `test_1_6a_03_razorpay_fallback_to_manual_upi_and_upi_deep_link` | PASS |
| `AT-PAY-18` (`REQ-PAY-017`, `D-025`, `D-040`) | `test_1_6b_03_manual_claim_signed_token_approve_and_admin_reject`, `test_1_6_fix1_01_manual_claim_approve_emits_manual_admin_verification_source` | PASS (`verification_source == "manual_admin"`) |
| `AT-PAY-19` (`REQ-PAY-024`, `D-020`) | `test_1_6b_05_admin_refund_payment_order_strict_policy_and_idempotency`, `test_1_6b_10a_refund_exact_one_hour_boundary` | PASS |
| `orders#fix1` (`1.6-fix1#1`–`#5`, `D-040`) | `test_1_6_fix1_01` through `test_1_6_fix1_05` (`test_postgres_fix1_contract_idempotency_and_cutoff_integration.py`) | PASS |
| `orders#fix1` (`1.6-fix1#6`–`#8`, `D-040`) | `test_1_6_fix1_06_http_callback_client_headers_and_errors`, `test_1_6_fix1_07_anonymize_cli_main_success_force_and_failure`, `test_1_6_fix1_08_orders_settings_defaults_and_env_example` | PASS |
| `REQ-PAY-001`, `002`, `004`–`012`, `015`–`028` | `test_1_5a_14_alembic_schema_partial_indexes_and_idempotent_seed` + `lint-imports` + above | PASS |

## Check 3 & 4 — Integration, Contracts & Live Stack Run
- **Prior `P3/verify.md` findings closure:**
  1. `HIGH` `payment.confirmed` `verification_source` mismatch — **RESOLVED**: `manual_claim_use_case.py:282` emits `"manual_admin"`, `webhook_use_case.py:295` emits `"automatic_gateway"`, `docs/tech/contracts/events.md:77` and `docs/tech/services/orders-payments.md:247,326,395` match `docs/tech/contracts/api/conversation-brain.yaml:385` (`[automatic_gateway, manual_admin]`), and both `test_1_6b_03` and `test_1_6_fix1_01` assert `"manual_admin"`.
  2. `MEDIUM` concurrent idempotency race (`admin_use_case.py`) — **RESOLVED**: `RefundPaymentOrderUseCase`, `ReverseServiceOrderUseCase`, and `AdjustCreditsUseCase` all re-check `replay_idempotency(..., now=now)` after acquiring row locks; `SqlAlchemyIdempotencyRepository.save()` uses `ON CONFLICT (operation, idempotency_key) DO UPDATE ... WHERE expires_at <= record.created_at RETURNING operation`; `save_idempotency_200` raises `InvalidInputError` (`400`) on `False`; verified on live Postgres by `test_1_6_fix1_02` and `test_1_6_fix1_03`.
  3. `MEDIUM` expired `idempotency_records` TTL filter — **RESOLVED**: `SqlAlchemyIdempotencyRepository.get()` filters `expires_at > now`, mirrored in `FakeIdempotencyRepository`, applied uniformly across `admin_use_case.py`, `hold_use_case.py`, and `spend_use_case.py`, and verified by `test_1_6_fix1_04`.
  4. `MEDIUM` `order_id=null` 72h cutoff — **RESOLVED**: `SubmitManualClaimUseCase` reads `manual_claim_expiry_hours` prior to lookup and passes `created_after=now - timedelta(hours=expiry_hours)` to `find_latest_awaiting_manual_upi_for_update()`, mirrored in `FakePaymentOrderRepository`, verified by `test_1_6_fix1_05`.
  5. `MEDIUM` missing `HttpConversationBrainCallbackClient` & `worker/anonymize.py` CLI tests — **RESOLVED**: `test_1_6_fix1_06` verifies paths, `SignalEnvelope` JSON, headers (`X-Internal-Api-Key`, `X-Caller-Service: orders-payments`, `X-Trace-Id`, optional `X-Turn-Id`), and `200`/`400`/`422`/`429`/`500`/`ConnectTimeout` handling via `httpx.MockTransport`; `test_1_6_fix1_07` verifies CLI args, `--force`, JSON `anon_id` output, and sanitized error exit code `1` on `DomainError`.
  6. `LOW` `OrdersSettings` defaults & `.env.example` — **RESOLVED**: `settings.py` defaults `razorpay_mode="real"` and `""` for `internal_api_key`, `admin_api_key`, `approval_token_secret`, `anonymization_salt`; `.env.example` documents all 8 `orders-payments` keys; verified by `test_1_6_fix1_08`.
- **OpenAPI & `events.md` contract check:**
  - Live FastAPI OpenAPI vs `docs/tech/contracts/api/orders-payments.yaml`: all 19 `/v1/*` operations match (`Only in live: []`, `Only in spec: ['/healthz', '/readyz']` verified directly over HTTP).
  - `HttpConversationBrainCallbackClient` matches `events.md` §3–§4 and `conversation-brain.yaml` (`payment.confirmed` and `credits.released`).
- **Live Docker Compose stack & `db_orders`:**
  - `docker compose config --quiet`: PASS.
  - `docker compose ps` (re-verified after full pytest suite finished): `postgres` `Up (healthy)` (`127.0.0.1:5433`), `llm` `Up (healthy)` (`:8003`), `media-storage` `Up (healthy)` (`:8007`), `orders-payments` `Up (healthy)` (`:8006`, recreated cleanly).
  - Health checks: `GET :8006/healthz` -> `200 {"status":"ok"}`, `GET :8006/readyz` -> `200 {"status":"ok"}`, `GET :8007/readyz` -> `200 {"status":"ready","db":true,"storage":true}`, `GET :8003/readyz` -> `200 {"status":"ready"}`.
  - Container env flags (values not read): `RAZORPAY_MODE=real`, `PORT=8006`, `CONVERSATION_BRAIN_BASE_URL=http://conversation-brain:8004`, `PUBLIC_ADMIN_BASE_URL=http://localhost:8006`, and `INTERNAL_API_KEY=SET`, `ADMIN_API_KEY=SET`, `APPROVAL_TOKEN_SECRET=SET`, `ANONYMIZATION_SALT=SET`.
  - `db_orders` state: 15 tables (all 14 domain tables + `alembic_version`), all 4 partial unique indexes (`uq_credit_holds_single_active`, `uq_discount_rules_code`, `uq_manual_claims_active_order`, `uq_manual_claims_active_utr`), 8 `catalog_items`, 11 `service_config` rows.

## Integration Findings
- **LOW / Info (non-blocking, already noted in `1.6-fix1/report.md`):** `save_idempotency_200()` raises `InvalidInputError` (`400`) whenever `uow.idempotency.save()` returns `False`. On all currently implemented operations, same-resource duplicates serialize on the row lock before post-lock `replay_idempotency()`, so `save() == False` only occurs on cross-resource hash mismatch — where `400` is right. Re-reading on `False` would only matter if a future operation lacked a shared row lock.
- **LOW / Info (non-blocking):** `docs/build/dag.json` still omits `REQ-PAY-002`, `REQ-PAY-013`, `REQ-PAY-014`, `REQ-PAY-026` from P3 task `requirements` arrays (all implemented and covered).
- **LOW / Info (non-blocking):** `RefundPaymentOrderUseCase._OPERATION` and `ReverseServiceOrderUseCase._OPERATION` were renamed from `"admin_refund_order"`/`"admin_reverse_service_order"` to `"refund_payment_order"`/`"reverse_service_order"` in `1.6-fix1`; internal DB-only strings, consistent with `services/orders-payments/README.md`.
- **Deferred LOW deviations explicitly approved in `D-040`:** `pyproject.toml` mypy exclusions (`alembic/`, `conftest.py`), `RazorpayAdapter` single retry on HTTP `429`, `credit_lot_expiry` `86400s` interval loop, single-UoW `ReleaseOrphanHoldsUseCase` batch, cross-user UTR DB-race ops alert omission, and `credits_refunded` metrics aggregation.

## Unapproved Choices
None. All `1.6-fix1` changes and deferred LOW deviations are covered by `D-040`; `libs/shared` ID prefixes are covered by `D-039`; no unapproved dependencies were added.

## Not Checked
- Real Razorpay Payment Links API and live Razorpay webhook delivery (requires sandbox/live credentials — human check only).
- Live cross-service HTTP delivery from `orders-payments` to `conversation-brain` (`P6`–`P8` not built yet).
- Authenticated smoke requests against live `:8006` endpoints (skipped to avoid reading `.env` secrets; covered against live Postgres 18 via integration tests).
- Real shell subprocess invocation of `python -m orders_payments.worker.anonymize <user_id>` inside Docker (unit-tested via `main([...])` and integration-tested at use-case/DB layer).
- `alembic downgrade base` round-trip (avoided destructive downgrade against `db_orders`).

## Human Checks
- Already observed green in live stack: `1.6-fix1#9` — `orders-payments` is running `Up (healthy)` with `RAZORPAY_MODE=real`, all 4 secrets set, and `GET :8006/readyz` returning `200 {"status":"ok"}`.
- Optional Razorpay sandbox test (`1.6a#10`): configure test `RAZORPAY_KEY_ID`/`RAZORPAY_KEY_SECRET`/`RAZORPAY_WEBHOOK_SECRET`, call `POST /v1/payments/start`, complete a test payment via `short_url` with webhook forwarded to `/v1/webhooks/razorpay`, and confirm `PAID`, single credit grant, and `payment.confirmed` in `callback_outbox`.
- Optional CLI smoke test on a disposable user: `docker compose exec orders-payments python -m orders_payments.worker.anonymize <test_user_id>`.

## Proposed DAG Changes
- None. No new fix tasks needed; no tasks to mark stale.
