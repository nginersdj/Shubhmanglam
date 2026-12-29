# Phase C1 Verification Report

Phase C1: NEEDS FIXES

Reason: Unrun required checks — Postgres (`127.0.0.1:5433`), Docker daemon, and gateway (`:8001`) were unavailable in the verifier environment, so `services/messaging-gateway/tests/integration/` (19 tests, `CHG-001#10`), clean-stack Docker startup, empty-DB migrations, `/healthz`+`/readyz` live probes, and `tests/e2e/` (10 tests) could not be executed. Per `phase-verify`, a phase is not verified with unrun required checks. All checks that could run offline passed except the pre-existing deferred `voice-speech` `2.3c-fix2` test and DB-unreachable tests in earlier phases.

## Requirement & Acceptance Test Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `CHG-001#1` (`/v1/webhooks/whatsapp` 200; unknown channel 404) | `test_chg_001_1_2_3_parameterized_webhooks_contract` | PASS |
| `CHG-001#2` (channel without GET challenge → 405) | `test_chg_001_1_2_3_parameterized_webhooks_contract` | PASS |
| `CHG-001#3` (wrong verify token GET → 403; bad/missing sig POST → 401) | `test_chg_001_1_2_3_parameterized_webhooks_contract` | PASS |
| `CHG-001#4` (mock 2nd `ChannelAdapter` end-to-end w/o router/domain/app edits) | `test_chg_001_4_mock_sms_provider_works_end_to_end`, `test_chg_001_4_custom_session_window_hours_12` | PASS (partial: no valid authenticated `POST /v1/webhooks/sms` or `GET /v1/users/sms/{id}/reachability` assertions) |
| `CHG-001#5` (AST + `import-linter` isolation; zero `"whatsapp"` literals/imports outside `adapters/providers/whatsapp/` & `bootstrap.py`) | `test_chg_001_5_provider_isolation_ast_and_import_linter`, `uv run lint-imports`, `grep` scan | PASS |
| `CHG-001#6` (`resolve_media_download` structured `MediaResolveResult`, upload fail=`Failed`, send timeout=`Uncertain`) | `test_chg_001_6a_resolve_media_download_returns_structured_errors`, `test_chg_001_6b_resolve_media_download_success`, `test_chg_001_6c_upload_failure_returns_failed_not_uncertain`, `test_chg_001_6d_message_post_timeout_returns_uncertain`, `test_chg_001_same_3_fetch_voice_media_handles_resolve_failure_and_ok` | PASS |
| `CHG-001#7` (`mark_read_and_typing` best-effort error tolerance) | `test_chg_001_7_mark_read_and_typing_tolerates_errors`, `test_chg_001_same_4_show_activity_tolerates_typing_error` | PASS (see LOW finding on `sent: True`) |
| `CHG-001#8` (typed `Interactive*Payload`; 422 shape vs 400 adapter limits vs 200 valid) | `test_chg_001_8a_valid_interactive_subtypes_and_send_command`, `test_chg_001_8b_malformed_interactive_shapes_raise_validation_error`, `test_chg_001_8c_whatsapp_validate_outbound_limits`, `test_chg_001_same_1_interactive_validation_422_vs_400_and_200` | PASS |
| `CHG-001#9` (`GATEWAY_WHATSAPP__*`, `DEFAULT_CHANNEL`, fail-fast validation, `.env.example`/Compose/`conftest.py`) | `test_c1_1_wa_settings_and_factory`, `test_chg_001_9_settings_fail_fast_and_deploy_env_refs`, `test_4_2_fix1_11_env_example_documents_messaging_gateway_vars`, `docker compose config -q` | PASS |
| `CHG-001#10` (all gateway unit/contract/integration tests updated & passing) | `services/messaging-gateway/tests/unit` + `tests/contract` (96 passed, 89% cov); `tests/integration` (19 collected) | NOT RUN (integration DB unavailable) |
| `messaging-gateway#19` (unknown channel 404 across 5 endpoints + admin omitted `channel` fallback) | `test_messaging_gateway_19_unknown_channel_404_across_endpoints` (+ `test_4_1a_16` integration) | PARTIAL (404 across all 5 endpoints PASS; omitted-`channel` fallback only covered in unrun integration test `test_4_1a_16`) |
| `REQ-MSG-028` (provider isolation end-to-end) | Combined C1.1/C1.2 suites above | PARTIAL (pending `CHG-001#10` integration + live stack check) |
| `Stays the same`: hexagonal layering | `uv run lint-imports` (`15 kept, 0 broken`) | PASS |
| `Stays the same`: shared blocklist/allowlist schema (no migration) | `git diff 0be2812..HEAD -- services/messaging-gateway/alembic/` (empty) | PASS |
| `Stays the same`: WhatsApp blocklist, 24h window, `Uncertain` zero-retry | `test_chg_001_same_2_blocklist_window_and_uncertain_safety`, `test_4_1a_*`, `test_4_1b_*`, `test_4_2_*` | PASS (unit/contract; DB integration not run) |
| `Stays the same`: `conversation-brain` HTTP contract (`POST /v1/messages`, `/v1/activity/typing`, `GET /v1/users/{ch}/{id}/reachability`, `InteractiveButtonsPayload`) | Static inspection of `services/conversation-brain/src/conversation_brain/adapters/clients/gateway_client.py` and `domain/probing_rules.py:227-237` (unchanged in C1) | PASS (static; live cross-service flow not run) |
| `Stays the same`: `POST /v1/messages` idempotency & outbox guarantees | Unit/contract tests pass; Postgres integration tests not run | NOT RUN (Postgres path) |

## Regression Checks Run

- `python3 .agents/scripts/tests_lock.py check` — PASS (`OK: 163 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py` — PASS (`OK`)
- `make lint` — PASS (`ruff check .`: All checks passed; `ruff format --check .`: 773 formatted; `mypy .`: 553 source files clean; `lint-imports`: 15 kept, 0 broken)
- `docker compose config -q` — PASS
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -v --cov=messaging_gateway.domain --cov=messaging_gateway.application --cov-report=term-missing` — PASS (`96 passed in 2.22s`, `89%` coverage, `1142 stmts, 125 miss`, threshold `>=80%`)
- Full non-integration repo suite (`libs/ infra/ tools/ services/*/{unit,contract}`) — `515 passed, 8 failed, 18 errors in 16.11s`: 1 pre-existing known failure (`services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract`, tracked as `2.3c-fix2` per `D-078`/`D-079`), plus 7 DB failures (`libs/shared/tests/integration/*`, `infra/tests/integration/*`) and 18 DB setup errors (`tools/eval-cli/tests/integration/*`, `services/astrology-kundli/tests/{unit,contract}/*`) because Postgres `:5433` was unreachable.
- `uv run pytest --collect-only services/messaging-gateway/tests/integration/ -q` — `19 tests collected` (not executed).
- `uv run pytest --collect-only tests/e2e/ -q` — `10 tests collected` (not executed).

## Integration Findings

- **HIGH (unrun verification gate):** `services/messaging-gateway/tests/integration/` (`19` tests, `CHG-001#10`), clean-stack Docker Compose startup, Alembic migration on an empty DB, `/healthz` & `/readyz` live checks, and live cross-service / E2E flows (`tests/e2e/`) could not run because Docker daemon and Postgres `:5433` are unavailable in the sandbox. Suggested fix: run them on a host with Docker + Postgres (and confirm `test_4_2_fix1_02`, `test_4_2_fix1_04`, `test_4_2_fix1_12`, `test_4_2_23` pass against live `:8001`/`:8004`/`:8007`).
- **LOW (misleading response on typing error):** `services/messaging-gateway/src/messaging_gateway/application/show_activity_use_case.py:39-49` catches exceptions from `adapter.mark_read_and_typing(...)`, logs `activity_typing_failed`, and still returns `{"sent": True}` (and `WhatsAppAdapter.mark_read_and_typing` returns `None`, so swallowed HTTP 500s also report `sent: True`). Suggested fix: return `{"sent": False}` in the `except` branch (and optionally return `bool` from `mark_read_and_typing` if accurate reporting is wanted).
- **LOW (test coverage gaps in C1.2):**
  - `services/messaging-gateway/tests/unit/test_c1_2_provider_isolation_unit.py`: `test_chg_001_4_mock_sms_provider_works_end_to_end` does not exercise a valid authenticated `POST /v1/webhooks/sms` or `GET /v1/users/sms/{id}/reachability`.
  - `services/messaging-gateway/tests/contract/test_c1_2_webhooks_and_config_contract.py`: `test_messaging_gateway_19_unknown_channel_404_across_endpoints` does not assert `POST /v1/admin/blocklist` & `POST /v1/admin/allowlist` with `channel` omitted use `DEFAULT_CHANNEL`'s normalizer (currently only in unrun integration test `test_4_1a_16`).
- **LOW (narrow exception catch in adapter helpers):** `adapters/providers/whatsapp/media.py:45` (`resolve_whatsapp_media_download`) and `adapters/providers/whatsapp/adapter.py:261` (`mark_read_and_typing`) catch `httpx.TransportError` only, not broader `httpx.HTTPError` (e.g., `httpx.InvalidURL` on malformed base URL). Calling use cases catch `Exception`, so runtime requests/workers remain safe, but direct adapter callers could see `httpx.InvalidURL`.
- **LOW (spec/doc/repo hygiene drift):**
  - `docs/tech/services/messaging-gateway.md` §12 still lists `DEFAULT_CHANNEL` as `Required: Yes, Default: whatsapp` rather than `default_channel=""` resolved to `"whatsapp"` in `bootstrap.py` (`D-080`), and omits `GATEWAY_WHATSAPP__TIMEOUT_SEC` (present in `WhatsAppSettings` and `README.md`).
  - `docs/build/changes/CHG-001/change.md:3` still reads `Status: planned`.
  - Orphaned `.pyc` files for deleted `whatsapp_adapter.py` and `fake_whatsapp_adapter.py` remain in local gitignored `__pycache__/`.
  - Unrelated docs included in C1 commits (`docs/build/phases/P10/5.1-fix2/cases.md` in `7353855`, `docs/brain-chat-changes.md` in `449159b`).
- **LOW (pre-existing deferred issue, unrelated to C1):** `services/voice-speech/tests/contract/test_admin_and_deploy_contract.py::test_2_3c_17_dockerfile_compose_and_health_contract` fails expecting `/healthz` instead of `/readyz` (`2.3c-fix2`, `todo` per `D-078`/`D-079`).

## Unapproved Choices

- `WhatsAppSettings.timeout_sec` exposed as `GATEWAY_WHATSAPP__TIMEOUT_SEC` (default `9.0`, matching §9 timeout budget) is documented in `README.md` but absent from `docs/tech/services/messaging-gateway.md` §12 and `.env.example`.
- `ShowActivityUseCase` returning `{"sent": True}` after swallowing a provider error from `mark_read_and_typing` (minor deviation from `messaging-gateway.md` §5.4 intent; not covered by a specific `D-` entry).
- Note: `GatewaySettings.default_channel = ""` with `bootstrap.py` fallback to `"whatsapp"`, `import-linter` `allow_indirect_imports = true`, unlocking/updating locked gateway tests, direct cutover to `/v1/webhooks/{channel}`, shared blocklist/allowlist table, `GATEWAY_WHATSAPP__*` env vars, and reusing `shared.auth.verify_whatsapp_signature` are all approved in `D-077` / `D-080`.

## Not Checked

- `services/messaging-gateway/tests/integration/` (19 tests, `CHG-001#10`) — Postgres `127.0.0.1:5433` and Docker daemon unavailable.
- Earlier-phase DB integration tests in `libs/shared`, `infra`, `tools/eval-cli`, and `services/astrology-kundli` (7 failed, 18 setup errors) — Postgres `127.0.0.1:5433` unavailable.
- Clean stack startup (`docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build`), empty-DB Alembic migrations, live `/healthz` & `/readyz` probes across all 7 services, and live cross-service flows / `uv run pytest tests/e2e/` — Docker daemon unavailable and `:8001` not running.
- Real Meta WhatsApp Cloud API behavior (`e2e#7`) — automated tests must use fakes only.

## Human Checks

1. Migrate your local `.env` from flat `WHATSAPP_*` variables to `DEFAULT_CHANNEL=whatsapp` and `GATEWAY_WHATSAPP__*` (`GATEWAY_WHATSAPP__MODE`, `GATEWAY_WHATSAPP__APP_SECRET`, `GATEWAY_WHATSAPP__ACCESS_TOKEN`, `GATEWAY_WHATSAPP__PHONE_NUMBER_ID`, `GATEWAY_WHATSAPP__VERIFY_TOKEN`, `GATEWAY_WHATSAPP__API_BASE_URL`, `GATEWAY_WHATSAPP__API_VERSION`, `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL`).
2. Start the fake-mode stack from clean: `docker compose -f docker-compose.yml -f tests/e2e/docker-compose.e2e.yml up -d --build` and confirm `/healthz` and `/readyz` return `200` on all 7 services (`:8001`–`:8007`) and `messaging-gateway` runs `alembic upgrade head` cleanly.
3. Run the Postgres integration suite and fake-mode E2E suite:
   - `uv run pytest services/messaging-gateway/tests/integration -v` (19 tests, `CHG-001#10`)
   - `uv run pytest tests/e2e/ -v` (10 tests; note pre-existing `5.1-fix2` drift if any assertions differ per `D-079`).
4. Run the real-provider smoke check (`e2e#7`, deferred from `P10`) against the refactored `messaging-gateway` with `GATEWAY_WHATSAPP__MODE=real` and updated `GATEWAY_WHATSAPP__*` secrets: Meta GET webhook challenge on `/v1/webhooks/whatsapp`, signed POST inbound text/voice/interactive (`nfm_reply` flow response), outbound text/voice/image/interactive, and delivery receipt callbacks (`Accepted -> Delivered -> Read`).

## Proposed DAG Changes

- **New fix task `C1.2-fix1`** (phase `C1`, `depends_on: ["C1.2"]`, folders: `["services/messaging-gateway/", "docs/tech/services/messaging-gateway.md", "docs/build/changes/CHG-001/change.md", ".env.example"]`):
  1. Return `{"sent": False}` when `ShowActivityUseCase` catches a provider exception; catch `httpx.HTTPError` in `resolve_whatsapp_media_download` and `mark_read_and_typing`.
  2. Add missing assertions in `test_chg_001_4_mock_sms_provider_works_end_to_end` (valid authenticated `POST /v1/webhooks/sms`, `GET /v1/users/sms/{id}/reachability`) and `test_messaging_gateway_19_unknown_channel_404_across_endpoints` (omitted-`channel` admin blocklist/allowlist fallback).
  3. Update `docs/tech/services/messaging-gateway.md` §12 (`DEFAULT_CHANNEL` default/D-080, `GATEWAY_WHATSAPP__TIMEOUT_SEC` in spec & `.env.example`).
  4. Gate `C1` verification on executing `services/messaging-gateway/tests/integration/` (19 tests), clean Docker startup/migrations, and live `/healthz`+`/readyz` checks on a host with Docker + Postgres.
- **Tasks to mark `stale`:** None (`2.3c-fix2` remains `todo` / deferred per `D-078`/`D-079`; `5.1-fix2` remains waived/skipped per `D-079`).
