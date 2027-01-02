# Phase C4: CHG-004 — Refactor messaging-gateway service

## Scope
Strictly behaviour-preserving refactor of `services/messaging-gateway/src/messaging_gateway/` to bring every source file within `lld-rules.md` limits (file ≤400 lines, function ≤50 lines, cyclomatic complexity ≤10), remove confirmed unused code, and consolidate near-duplicates.

Baseline: `docs/build/changes/CHG-004/baseline.json` (55 files, 7,091 lines, 2 big files, 20 long functions, 10 complex functions, 5 unused names, 1 test-only name kept).
Decision: `D-095`.

## Out of scope
- Any endpoint, status code, reply wording, event, contract, database model, or Alembic migration change.
- `DispatchOutboxUseCase.execute()` alias (kept — zero integration test unlocks).
- `WebhookChallengeUnsupportedError` (kept — backs documented HTTP `405` contract).
- Potential bugs listed in `docs/build/changes/CHG-004/change.md` §Out of scope (e.g., `LOG_LEVEL`, unguarded alert-sink calls, unknown WhatsApp message types, allowlist-remove test).

## Tasks in order (each depends on the previous)
| Task | Focus | `--require` target(s) for `code_health.py` |
|------|-------|---------------------------------------------|
| `C4.1` | Record golden behaviour on untouched code (no source edits) | *(none — baseline proof)* |
| `C4.2` | Delete approved unused code (Groups A & B; unlock 3 unit test fakes) | `--require services/messaging-gateway/src/messaging_gateway/ports/repositories.py --require services/messaging-gateway/src/messaging_gateway/domain/state_machine.py` |
| `C4.3` | Decompose `domain/rules.py::validate_config_patch` | `--require services/messaging-gateway/src/messaging_gateway/domain/rules.py::validate_config_patch` |
| `C4.4` | Decompose `bootstrap.py::build_container` | `--require services/messaging-gateway/src/messaging_gateway/bootstrap.py::build_container` |
| `C4.5` | Consolidate HTTP helpers & decompose `adapters/clients/` | `--require services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py --require services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py` |
| `C4.6` | Decompose `whatsapp/media.py` & `whatsapp/adapter.py` | `--require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py::resolve_whatsapp_media_download --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py::WhatsAppAdapter._post_message_payload` |
| `C4.7` | Decompose `whatsapp/payloads.py` | `--require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` |
| `C4.8` | Decompose `whatsapp/webhook.py` | `--require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` |
| `C4.9` | Decompose `application/dispatch_outbox_use_case.py` | `--require services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py::DispatchOutboxUseCase.execute_once` |
| `C4.10` | Decompose `application/fetch_voice_media_use_case.py` | `--require services/messaging-gateway/src/messaging_gateway/application/fetch_voice_media_use_case.py::FetchVoiceMediaUseCase.execute_once` |
| `C4.11` | Decompose `application/flush_burst_use_case.py` (+ `burst_notifications.py`) | `--require services/messaging-gateway/src/messaging_gateway/application/flush_burst_use_case.py` |
| `C4.12` | Decompose `application/ingest_webhook_use_case.py` (+ `burst_enqueue.py`) | `--require services/messaging-gateway/src/messaging_gateway/application/ingest_webhook_use_case.py` |
| `C4.13` | Split `application/send_message_use_case.py` (+ `outbound_delivery.py`) | `--require services/messaging-gateway/src/messaging_gateway/application/send_message_use_case.py` |
| `C4.14` | Split `adapters/db/repositories.py` (+ `burst_repository.py`, `outbound_repositories.py`) | `--require services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py --require services/messaging-gateway/src/messaging_gateway/adapters/db/burst_repository.py --require services/messaging-gateway/src/messaging_gateway/adapters/db/outbound_repositories.py` |
| `C4.15` | Final check: full `code_health.py`, golden recordings, tests (incl. Postgres `:5433`), `make lint`, contract/migration diff check, human checks | All targets above (`--allow` only if user approves an exception) |

## Contracts used and produced
- No changes to `docs/tech/contracts/` or `services/messaging-gateway/alembic/versions/`.
- Provider-isolation AST contract (`tests/unit/test_c1_2_provider_isolation_unit.py`) and `import-linter` contracts must keep passing.

## Test strategy
- **Golden baseline (`C4.1`):** record scenarios from `change.md` §Proof on untouched code before any edit.
- **Unit & contract:** run after every task; external providers remain on fakes/test doubles.
- **Integration (Postgres `:5433`):** required for `C4.14` and `C4.15`. If Postgres is unavailable when running a task, report those tests honestly as unrunnable — never as passed.
- **Human checks (`C4.15`):** verify gateway health (`/healthz`, `/readyz`), inbound/outbound smoke test with fakes or staging WhatsApp if desired.

## Done criteria
- `CHG-004#1`: Golden recordings identical before and after.
- `CHG-004#2`: All `messaging-gateway` unit, contract, and integration tests + `make lint` pass.
- `CHG-004#3`: `git diff` clean on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`.
- `CHG-004#4`: `code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require ...` prints `PASSED`.
