
## Round 1 - FAIL

- Test lock integrity: PASS (`OK: 163 locked test file(s) unchanged`)
- Git status scope: PASS
- Ruff lint: FAIL (10 errors: `E501`, `I001`, `SIM102`)
- Ruff format: FAIL (5 files would be reformatted)
- Mypy strict: FAIL (118 errors in 7 `services/messaging-gateway/tests/` files; 0 in `src/`)
- Import-linter: FAIL (14 kept, 1 broken: `messaging_gateway.main -> messaging_gateway.bootstrap -> messaging_gateway.adapters.providers.whatsapp`)
- C1.2 new tests: FAIL (3 failed, 7 passed)
- Gateway unit & contract + coverage: FAIL (33 failed, 63 passed; `domain/`+`application/` coverage 76% < 80%)
- Gateway integration: NOT RUN (Postgres unreachable on `127.0.0.1:5433`)

Key issues:
1. Code: `pyproject.toml` `import-linter` contract needs `allow_indirect_imports = true` (since `main -> bootstrap -> whatsapp` is transitive).
2. Code: `adapters/providers/whatsapp/payloads.py:219-225` needs explicit `elif isinstance(interactive, InteractiveFlowFormPayload):` and `else: raise InvalidGatewayInputError(...)`.
3. Code: `send_message_use_case.py` & `ingest_webhook_use_case.py` ruff line-length/format issues.
4. Code vs Spec: `settings.py:18` has `default_channel: str = "whatsapp"` (per `messaging-gateway.md` §12), which trips `test_chg_001_5_provider_isolation_ast_and_import_linter` checking for `"whatsapp"` outside `adapters/providers/whatsapp/` and `bootstrap.py`.
5. Locked tests (cannot edit without user approval):
   - 5 test files in C1.2 scope (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_fix1_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_1b_workers_postgres_integration.py`, plus ruff/format in `test_4_2_outbound_receipts_pruning_integration.py`) still use pre-C1.2 `channel_adapter` / `IngestWebhookUseCase.execute(payload)` / `dict` `send_interactive`.
   - 2 new C1.2 test files (`test_c1_2_provider_isolation_unit.py`, `test_c1_2_webhooks_and_config_contract.py`) have type/assertion mismatches (`fetched` vs `stored`, missing `_DummySession.upsert`, `NormalizedInboundEvent` kwargs, `MediaSourceInfo.auth_header=None`, lint/format).
   - 1 C1.1 locked test (`test_c1_1_provider_isolation_unit.py:706-709`) fails because it creates `real` mode without `PHONE_NUMBER_ID`/`ACCESS_TOKEN`.

## Round 2 - PASS (C1.2 unit/contract/lint/types/import-linter); Integration NOT RUN (no Postgres)

- Test lock integrity: PASS (`OK: 163 locked test file(s) unchanged`)
- `uv run ruff check .`: PASS (`All checks passed!`)
- `uv run ruff format --check .`: PASS (`772 files already formatted`)
- `uv run mypy .`: PASS (`Success: no issues found in 553 source files`)
- `uv run lint-imports`: PASS (`Contracts: 15 kept, 0 broken.`)
- `services/messaging-gateway/tests/unit` + `contract`: PASS (`96 passed in 2.87s`, coverage `89%` >= 80%)
- Full unit & contract suite: `507 passed`, 16 DB setup errors (Postgres `:5433` down), 1 pre-existing known failure (`voice-speech` `2.3c-fix2` `/healthz` vs `/readyz`).
- `services/messaging-gateway/tests/integration` (`CHG-001#10`): NOT RUN (Postgres `127.0.0.1:5433` & Docker unavailable in sandbox).
- Minor missing-coverage notes from `test-runner`:
  - `CHG-001#4`: `test_chg_001_4_mock_sms_provider_works_end_to_end` does not yet exercise valid authenticated `POST /v1/webhooks/sms` or `GET /v1/users/sms/{id}/reachability`.
  - `messaging-gateway#19`: `test_messaging_gateway_19_unknown_channel_404_across_endpoints` does not yet assert `POST /v1/admin/blocklist` & `POST /v1/admin/allowlist` with `channel` omitted use `DEFAULT_CHANNEL`'s normalizer.

## Round 3 (Post-Quality Review) - PASS (C1.2 unit/contract/make lint); Integration NOT RUN (no Postgres)

Applied all 9 quality-review findings (`UnknownChannelError` guards in workers, `retryable` in voice-media logs/alerts, removed duplicate `RegisteredChannelAdapter` and annotated `main.py`/`bootstrap.py` with `ports/` protocol, tightened `SendMessageCommand.interactive` and extracted `_safe_call_provider` / `_fallback_or_fail`, logged `canonical_channel`, cleaned stale WhatsApp comments, updated `services/messaging-gateway/README.md` and `tests/e2e/README.md`).

- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 163 locked test file(s) unchanged`)
- `make lint` (`ruff check .`, `ruff format --check .`, `mypy .`, `uv run lint-imports`): PASS (772 formatted, 553 mypy source files, 15/15 import-linter contracts kept)
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -v`: PASS (`96 passed in 2.16s`)
- Coverage (`domain/` + `application/`): PASS (`89%`, 1142 stmts, 125 miss; threshold >= 80%; overall `messaging_gateway` 81%)
- Full non-integration suite: `513 passed`, 1 pre-existing known failure (`voice-speech` `2.3c-fix2`), 16 setup errors (`astrology-kundli` Postgres unreachable)
- `services/messaging-gateway/tests/integration/` (`CHG-001#10`): NOT RUN (Postgres unreachable on `localhost:5433`, Docker socket unavailable in sandbox)
