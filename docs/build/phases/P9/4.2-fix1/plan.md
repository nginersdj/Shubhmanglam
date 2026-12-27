# Task 4.2-fix1 — Implementation Plan (`messaging-gateway` P9 Verification Fixes)

**Phase:** P9 (`messaging-gateway`)  
**Decision:** `D-065`  
**Findings:** `docs/build/phases/P9/verify.md` Findings #1–#8

---

## Files to Change (by Layer)

### Contracts & Config Docs
- `docs/tech/contracts/events.md` — align `user.turn.received` `payload.interactive_reply` to canonical `conversation-brain.yaml` schema (`reply_type: "button_reply" | "list_reply" | "flow_response"`, `id`/`title`/`description`, `flow_token`, `response_json`).
- `docs/tech/contracts/api/messaging-gateway.yaml` — align `InteractiveReply` schema to `conversation-brain.yaml` (replace `type` + `flow_reply` with `reply_type` + `flow_response`).
- `docs/tech/services/messaging-gateway.md` — align §4.6/§6.1 `interactive_reply` reference and §5.6 auth note (`403` via `shared.auth`).
- `.env.example` — add documented placeholder entries for `MESSAGING_GATEWAY_PORT`, `WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_API_BASE_URL`, `WHATSAPP_API_VERSION`, `MEDIA_STORAGE_URL`, `VOICE_SPEECH_URL`, `CONVERSATION_BRAIN_URL`.

### Domain (`services/messaging-gateway/src/messaging_gateway/domain/`)
- `rules.py` — update `map_interactive_reply_for_signal` to emit canonical `reply_type` (`"button_reply"`, `"list_reply"`, `"flow_response"`), `id`/`title`/`description`, `flow_token`, `response_json`; tighten `validate_outbound_message_limits` for `list_button_text`, `cta_display_text`, and button/list item `id`/`title` lengths/presence + explicit `subtype in {"buttons", "list", "cta_url", "flow_form"}` check.

### Application (`services/messaging-gateway/src/messaging_gateway/application/`)
- `use_cases/ingest_webhook.py` — accept optional `GatewayMetrics` and increment `inbound_received`, `inbound_deduped`, `inbound_blocked`, `inbound_paused`.
- `use_cases/flush_burst.py` — accept optional `GatewayMetrics` and increment `bursts_flushed`, `stt_succeeded`, `stt_failed`.

### Adapters (`services/messaging-gateway/src/messaging_gateway/adapters/`)
- `clients/media_storage_client.py` — send `"X-Internal-Api-Key": self._internal_api_key` and `"X-Caller-Service": self._caller_service` in `download_temp_bytes` (Finding #1).
- `whatsapp/whatsapp_adapter.py` — in `send_interactive`, forward optional `header_text`, `footer_text`, `flow_token`, `flow_screen`, `flow_data`, and reject unknown subtypes with an explicit `InvalidGatewayInputError` instead of falling through to `flow` (Finding #6).
- `db/repositories.py` — in `claim_due_bursts`, filter `or_(locked_until.is_(None), locked_until <= now)` on `collecting_due` and set `locked_until = stt_lease_until` for text-only due bursts too (Finding #8).

### API & Composition Root (`services/messaging-gateway/src/messaging_gateway/`)
- `api/routes_outbound.py` & `api/routes_admin.py` (or whichever router defines `/v1/messages`, `/v1/activity/typing`, `/v1/users/{channel}/{id}/reachability`, `/v1/admin/metrics`) — replace custom `require_internal_auth` / `require_admin_auth` (`422`) with `shared.auth.verify_internal_api_key` / `shared.auth.verify_admin_api_key` (`403`) matching all 6 other services (`D-007`, `D-065`). Remove unused helpers from `api/dependencies.py`.
- `bootstrap.py` — pass `metrics` into `IngestWebhookUseCase` and `FlushBurstUseCase`; change `connect_args={"timeout": 2}` to `connect_args={"timeout": 5}` (Finding #8).

### Tests (`services/messaging-gateway/tests/`, unlocked & re-locked under `D-065`)
- `unit/test_4_1a_ingest_gating_unit.py` — update fakes for `mypy .` (0 errors).
- `unit/test_4_1b_inbound_burst_stt_unit.py` — update fakes for `mypy .` (0 errors).
- `integration/test_4_1b_workers_postgres_integration.py` — update fakes for `mypy .` and `interactive_reply` assertions if needed.
- `unit/test_4_2_outbound_reachability_receipts_unit.py` — update fakes for `mypy .` + assert `AlertSink` on `4.2#09`.
- `integration/test_4_2_outbound_receipts_pruning_integration.py` — update fakes for `mypy .` + assert `AlertSink` on `4.2#06` and `4.2#14`.
- `contract/test_4_2_outbound_admin_contract.py` — update `test_4_2_17` missing-header assertion from `422` to `403`.
- New test file(s) for `4.2-fix1`: `test_4_2_fix1_unit.py`, `test_4_2_fix1_contract.py`, `test_4_2_fix1_integration.py` covering `4.2-fix1#01`–`#12`.

---

## Contracts, Tables & Migrations
- **Tables / Migrations:** No schema changes or new Alembic migrations (uses existing 10 `db_gateway` tables; runs `alembic upgrade head` on empty `db_gateway` inside Docker container startup).
- **Contracts updated:** `docs/tech/contracts/events.md` and `docs/tech/contracts/api/messaging-gateway.yaml` (aligned to `conversation-brain.yaml`, zero changes to `services/conversation-brain/`).

---

## Order of Work
1. Update `cases.md` / `plan.md` → user approval (`cases_drafted` → `approved`).
2. Refresh `.venv` (`uv sync`) if not already done, or note for user.
3. Amend the 6 locked test files listed in `D-065` + write new `4.2-fix1` tests (`approved` → `tests_written`), lock via `tests_lock.py`.
4. Implement production changes in order: contract docs → `domain/rules.py` → `adapters/` → `application/` → `api/` & `bootstrap.py` → `.env.example`.
5. Rebuild & start `messaging-gateway` container (`docker compose up -d --build messaging-gateway`), confirm `db_gateway` has 10 tables and `:8001/healthz` + `:8001/readyz` return `200`.
6. Run `test-runner` (unit, contract, live integration with `:8007` and `:8004`, repo-wide `mypy .`, `ruff check`, `ruff format --check`, `importlinter`).
7. Run `quality-reviewer`, apply approved cleanups if any, write `report.md`, set `awaiting_commit`.

---

## Open Questions
None (all architectural and contract decisions settled in `D-065`).

---

## Deliberately Not Doing
- No changes to `services/conversation-brain/` or `docs/tech/contracts/api/conversation-brain.yaml` (`P6`–`P8` remain untouched).
- No changes to `services/media-storage/` (`P1`) or `services/voice-speech/` (`P5`).
- No real Meta WhatsApp Cloud API calls in automated tests (`4.1a#19`, `4.1b-25`, `4.2#24` stay human checks).
- No new third-party dependencies.
