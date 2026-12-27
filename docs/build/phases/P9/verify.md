# Phase P9 Verification — `messaging-gateway`

**Verdict: VERIFIED**

Re-verified Phase P9 (`messaging-gateway`) end to end after commit `71704f0e7f241df521b3e3ff0c0867997a1c47d5` (`4.2-fix1`, marked `done` in `docs/build/state.json`).

## Summary of Automated & Live Checks Run
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 147 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: PASS (`OK`)
- `.venv/bin/ruff check .`: PASS (`All checks passed!`)
- `.venv/bin/ruff format --check .`: PASS (`723 files already formatted`)
- `.venv/bin/mypy .`: PASS (`Success: no issues found in 532 source files`)
- `.venv/bin/lint-imports`: PASS (`Contracts: 14 kept, 0 broken.`)
- `docker compose config -q`: PASS (`compose config OK`)
- `.venv/bin/pytest services/messaging-gateway/tests/ --cov=messaging_gateway.domain --cov=messaging_gateway.application --cov-report=term-missing -v`: PASS (`83 passed in 10.37s`, **92%** coverage on `domain` + `application`, including all 4 live tests in `test_4_2_fix1_integration.py`)
- `.venv/bin/pytest -q --ignore=services/messaging-gateway/tests/integration/test_4_2_fix1_integration.py`: PASS (`636 passed, 1 warning in 134.54s` — combined **640 unique tests passed, 0 failed**)
- Live Docker Compose stack (`docker compose ps -a`): all 8 containers (`postgres`, `media-storage`, `llm`, `orders-payments`, `astrology-kundli`, `voice-speech`, `conversation-brain`, `messaging-gateway`) `Up (healthy)`.
- Health endpoints `:8001`–`:8007`: all `/healthz` and `/readyz` returned HTTP `200`.
- `db_gateway` migration & seed check: container startup logs show `Running upgrade -> 0001_initial_gateway_schema`; `\dt` shows all 10 tables + `alembic_version`; `SELECT count(*) FROM service_config;` returned `18`.
- Live auth & endpoint probes on `:8001` (no external provider calls):
  - `POST /v1/messages` (no key) → `401`
  - `POST /v1/messages` (no `X-Caller-Service`) → `403` (`{"status":"Forbidden",...}`)
  - `POST /v1/activity/typing` (no `X-Caller-Service`) → `403`
  - `GET /v1/users/whatsapp/919800000000/reachability` (no `X-Caller-Service`) → `403`
  - `GET /v1/admin/metrics` (no `X-Operator-Id`) → `403`
  - `GET /v1/admin/metrics` (valid) → `200` (`outbound_window_closed: 3`, reflecting live Brain→Gateway traffic for `trn_fix1_0/1/2`)
  - `GET /v1/admin/config` (valid) → `200` (18 defaults merged)
  - `GET /v1/users/whatsapp/919800000000/reachability` (valid) → `200` (`Window Closed`)
- Live auth probe on `:8007`: `GET /v1/internal/download/nonexistent` (no headers) → `401`, confirming enforcement alongside `test_4_2_fix1_02` passing against `:8007`.

## Previous `P9/verify.md` Findings Status
- **Finding #1 [CRITICAL] (`download_temp_bytes` missing internal auth headers):** CLOSED (`media_storage_client.py:141-145`; `4.2-fix1#01` unit + `4.2-fix1#02` live `:8007` OGG/PNG download passed).
- **Finding #2 [CRITICAL] (3-way `interactive_reply` schema mismatch):** CLOSED (`D-065` canonicalized to `conversation-brain.yaml` `reply_type`/`flow_response`/`response_json` in `rules.py`, `events.md`, `messaging-gateway.yaml`, `messaging-gateway.md`; `4.2-fix1#03` + `4.2-fix1#04` live `:8004/v1/turns` passed; `db_brain.turn_queue_items` shows `trn_fix1_0/1/2` `completed`).
- **Finding #3 [HIGH] (66 `mypy .` errors in 5 locked test files):** CLOSED (`mypy .` returns 0 errors across 532 files).
- **Finding #4 [HIGH] (`:8001` container not running / `db_gateway` unmigrated):** CLOSED (healthy container, 10 tables migrated, 18 config rows seeded).
- **Finding #5 [MEDIUM] (`422` custom auth helpers vs `shared.auth` `403`):** CLOSED (all 4 endpoints switched to `shared.auth`, custom helpers removed from `api/dependencies.py`, live `403` verified, OpenAPI updated with `403` + `"Forbidden"`).
- **Finding #6 [MEDIUM] (metrics wiring, `send_interactive` fields/validation, `AlertSink` assertions):** CLOSED (`GatewayMetrics` wired into `IngestWebhookUseCase` & `FlushBurstUseCase` via `bootstrap.py`; `header_text`/`footer_text`/`flow_token`/`flow_screen`/`flow_data` forwarded, unknown subtype raises `InvalidGatewayInputError`, item/button/CTA limits enforced; `AlertSink` asserted in `4.2#06`, `4.2#09`, `4.2#14`).
- **Finding #7 [LOW] (`.env.example` vars):** CLOSED (all 10 vars present; `VOICE_SPEECH_URL=http://voice-speech:8002`).
- **Finding #8 [LOW] (burst lease & DB connect timeout):** PARTIALLY CLOSED — `connect_args={"timeout": 5}` and `claim_due_bursts` `locked_until` lease are fixed (`4.2-fix1#10` passed), **but `get_collecting_for_user` still lacks a `locked_until` filter** (see Integration Finding #1 below).

## Requirement & Acceptance Test Trace
| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `REQ-MSG-001`, `REQ-MSG-004` / `messaging-gateway#1` | `4.1a#01`, `09`, `10`, `13`, `18`, `4.2-fix1#12` | PASS (`4.1a#19` human) |
| `REQ-MSG-002` / `messaging-gateway#2` | `4.1a#02` | PASS |
| `REQ-MSG-003`, `REQ-MSG-027` / `messaging-gateway#3` | `4.1a#03`, `12`, `14`, `4.2#17`, `4.2#19`, `4.2-fix1#07` | PASS |
| `REQ-MSG-011` / `messaging-gateway#4` | `4.1a#04`, `08`, `16`, `4.2#13` | PASS |
| `REQ-MSG-012` / `messaging-gateway#5` | `4.1a#05`, `16` | PASS |
| `REQ-MSG-013` / `messaging-gateway#6` | `4.1a#06`, `07`, `16`, `4.2#12` | PASS |
| `REQ-MSG-014` / `messaging-gateway#7` | `4.1b-01`, `4.1b-02` | PASS |
| `REQ-MSG-015` / `messaging-gateway#8` | `4.1b-08`, `09`, `20`, `21`, `22`, `23` | PASS |
| `REQ-MSG-005`, `REQ-MSG-020`, `D-013` / `messaging-gateway#9` | `4.1b-07`, `10`, `11`, `12`, `19`, `21`, `4.2-fix1#10` | PASS (see non-blocking Finding #1) |
| `REQ-MSG-010`, `REQ-MSG-016`, `D-013` / `messaging-gateway#10` | `4.1b-13`, `14`, `15`, `16`, `24` | PASS |
| `REQ-MSG-017` / `messaging-gateway#11` | `4.1b-05`, `19`, `4.2-fix1#03`, `4.2-fix1#04` | PASS (see non-blocking Finding #2) |
| `REQ-MSG-018` / `messaging-gateway#12` | `4.1b-03`, `4.1b-04` | PASS |
| `REQ-MSG-019` / `messaging-gateway#13` | `4.1b-06`, `4.1b-21` | PASS |
| `REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-024` / `messaging-gateway#14` | `4.2#01`–`04`, `4.2-fix1#08` | PASS (see non-blocking Finding #3) |
| `REQ-MSG-022`, `REQ-MSG-023` / `messaging-gateway#15` | `4.2#05`–`09`, `4.2-fix1#01`, `4.2-fix1#02`, `4.2-fix1#09` | PASS |
| `REQ-MSG-007` / `messaging-gateway#16` | `4.2#10` | PASS |
| `REQ-MSG-008`, `REQ-MSG-026` / `messaging-gateway#17` | `4.2#11`, `4.2#12` | PASS |
| `REQ-MSG-009`, `REQ-MSG-025` / `messaging-gateway#18` | `4.2#14`–`18`, `22`, `4.2-fix1#06`, `4.2-fix1#09` | PASS |
| Daily `03:00 IST` pruning (`02-orchestration.md` §6) | `4.2#20` | PASS |
| `P9/card.md`: container healthy in Docker Compose | `4.2-fix1#12` + live `docker compose ps` & `/healthz`/`/readyz` | PASS |

## Cross-Service Contracts Verified
- `messaging-gateway` → `media-storage` (`POST /v1/media` source_url mode, `POST /v1/media/{id}/temp-link`, `GET /v1/internal/download/{token}`): headers (`X-Internal-Api-Key`, `X-Caller-Service`, `X-Trace-Id`), fields, and envelopes match; live `:8007` download verified (`4.2-fix1#02`).
- `messaging-gateway` → `voice-speech` (`POST /v1/stt`): headers, fields, timeout (`190s`), and `ApiResponse[SttData]` match `voice_speech/api/router.py` (source-verified + contract test).
- `messaging-gateway` → `conversation-brain` (`POST /v1/turns` incl. all 3 `interactive_reply` variants, `POST /v1/callbacks/delivery-status`): headers (`X-Caller-Service: messaging-gateway`) and canonical envelopes match; live `:8004/v1/turns` verified (`4.2-fix1#04`), and live container-to-container `conversation-brain` → `messaging-gateway:8001/v1/messages` also ran cleanly (`200 OK`, `Window Closed`, masked `***0100..0102`).
- `conversation-brain` → `messaging-gateway` (`POST /v1/messages` buttons/text/voice/image, `POST /v1/activity/typing`, `GET /v1/users/{channel}/{id}/reachability`): verified all `conversation-brain` button builders (`birth_collection_service.py`, `language_rules.py`, `probing_rules.py`) satisfy the tightened `validate_outbound_message_limits` constraints.

## Integration Findings (Non-Blocking Follow-Ups)
1. **[MEDIUM] `get_collecting_for_user` does not exclude locked text-only bursts (`services/messaging-gateway/src/messaging_gateway/adapters/db/repositories.py:256-267`)** — `claim_due_bursts` keeps text-only due bursts in `status='collecting'` while setting `locked_until = stt_lease_until`, preventing double-claim across workers. However, if a new inbound message arrives for the same user in the narrow window between `claim_due_bursts` Tx 1 and `FlushBurstUseCase` Tx 2 (`status='completed'`), `get_collecting_for_user` still returns that locked burst and appends the item to it, after which Tx 2 marks the burst `completed` without delivering the newly appended item. (Already listed as deferred `#2` in `4.2-fix1/report.md`.)
   - **Suggested fix:** Add `or_(BurstBufferModel.locked_until.is_(None), BurstBufferModel.locked_until <= now)` (passing `now`) in `get_collecting_for_user` so concurrent inbound messages start a fresh burst buffer.
2. **[LOW] `WhatsAppAdapter._parse_interactive_payload` drops `flow_token` and keeps internal `type`/`flow_reply` keys (`whatsapp_adapter.py:39,50,79-84`)** — `map_interactive_reply_for_signal` translates `type`/`flow_reply` cleanly at signal time so `conversation-brain` receives valid canonical payloads (`flow_token` is optional in `FlowResponseSchema` and unused in `birth_rules.py`). However, real WhatsApp Flow replies will always emit `flow_token: None`, and `docs/tech/services/messaging-gateway.md` now describes storing `reply_type`/`flow_token`/`flow_response` directly in `burst_items.interactive_reply_json`. (Deferred `#4` in `4.2-fix1/report.md`.)
3. **[LOW] Minor schema/observability/test hygiene items:**
   - `SendMessageRequest.interactive` in `api/schemas.py:37` remains untyped `dict[str, Any] | None = None` (runtime validation works via `validate_outbound_message_limits`, returning `400`, though FastAPI OpenAPI lacks the union schema).
   - `inbound_received` in `ingest_webhook_use_case.py` counts post-gate accepted events only (deferred `#5` in `4.2-fix1/report.md`).
   - `AlertSink` assertions in `4.2#06`, `4.2#09`, and `4.2#14` check `severity in {"warning", "error", "critical"}` and truthy `category` rather than exact values (source confirms `send_message_use_case.py:240-258` emits `severity="critical"`, `category="outbound_send_uncertain"`).
   - `test_4_2_fix1_04` re-runs hit `"Duplicate Turn"` in live `db_brain` because `trn_fix1_0/1/2` persisted from the first run (`completed` in `turn_queue_items`, though FastAPI Pydantic validation still ran and accepted all 3 payloads); `test_4_2_fix1_02` left 2 tiny test media rows in `db_media` (`med_01a2b77e-*`, 20B/67B), and `db_gateway` holds 3 `Window Closed` rows (`outbound_window_closed: 3`). Also a stale test DB `db_astrology_test_31906_6fe80ea5` exists in Postgres from an earlier run.

## Unapproved Choices
None. `D-065`, `D-066`, and `D-067` in `docs/tech/DECISIONS.md` cover `4.2-fix1`, canonical `interactive_reply`, `shared.auth` `403`, retroactive `4.1b`/`4.2` locked test approvals, and `4.2-fix1` test updates. No unapproved third-party dependencies were added. (Minor note: `whatsapp_adapter.py` storing `type`/`flow_reply` differs slightly from `messaging-gateway.md` §4.6/§6.1 wording updated under `D-065`.)

## Not Checked (and Why)
- **Live `messaging-gateway` → `voice-speech` (`:8002`) `POST /v1/stt`:** not executed against the running container because `voice-speech` is configured with `NAVANA_MODE=real` and `BOLNA_MODE=real` (covered by contract + mocked Postgres integration tests and source-to-source check).
- **Live container-to-container `messaging-gateway` (`:8001`) → `media-storage` (`:8007`) `POST /v1/media` (`source_url` mode):** not executed without an external WhatsApp media URL or in-network test server (covered by `4.1b-20` contract + `4.2-fix1#02` live `:8007` temp-link/download).
- **Live inbound webhook through `:8001` worker loops:** not executed because the container runs `WHATSAPP_MODE=real` and real Meta HMAC/media creds are outside automated verification.
- **Real Meta WhatsApp Cloud API (`4.1a#19`, `4.1b-25`, `4.2#24`):** human check outside automated CI.

## Human Checks
1. **Optional cleanup of live test rows:** remove `trn_fix1_0/1/2` artifacts in `db_brain`/`db_gateway`, `med_01a2b77e-*` (20B/67B) in `db_media`, and stale `db_astrology_test_31906_6fe80ea5` before P10/staging use (note: P10 E2E will test clean full-stack flows).
2. **Real Meta WhatsApp Cloud API verification (with real credentials in `.env`, `WHATSAPP_MODE=real`, and a public HTTPS tunnel):**
   - Configure callback `https://<tunnel>/v1/webhooks/whatsapp` + `WHATSAPP_VERIFY_TOKEN` and verify Meta `GET` challenge (`200`). (`4.1a#19`)
   - Send a real WhatsApp text, voice note, button/list/Flow interactive reply, and unsupported image; verify HMAC check, `media-storage` persistence, burst settling + STT, `conversation-brain` turn delivery, and polite image notice. (`4.1b-25`)
   - Send an outbound reply via `POST http://127.0.0.1:8001/v1/messages` (text, voice, image, interactive) and confirm phone receipt plus `db_gateway.outbound_messages` progressing `Accepted → Delivered → Read`. (`4.2#24`)

## Proposed DAG Changes
- **Phase status:** mark `P9` `verified` in `docs/build/state.json` (ready to advance to `P10` task `5.1`, since `5.1.depends_on` already includes `4.2-fix1`).
- **Tasks to mark `stale`:** none.
- **Optional follow-up hardening task (if desired before/after P10, non-blocking for closing P9):** add `4.2-fix2` (`depends_on: ["4.2-fix1"]`, `folders: ["services/messaging-gateway/"]`) to fix `get_collecting_for_user` `locked_until` filtering (Finding #1), extract `flow_token` + align stored `interactive_reply_json` keys in `WhatsAppAdapter._parse_interactive_payload` (Finding #2), and optionally tighten `SendMessageRequest.interactive` typing & `AlertSink` exact-value assertions (Finding #3). Not required to close P9 unless you want the text-only burst race closed before `5.1`.
