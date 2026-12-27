# Phase P9 Verification Report

**Verdict: NEEDS FIXES**

## Summary of Automated Checks Run
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 144 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: PASS (`OK`)
- `.venv/bin/ruff check .`: PASS (`All checks passed!`)
- `.venv/bin/ruff format --check .`: PASS (`716 files already formatted`)
- `.venv/bin/python -m mypy .`: **FAIL — 66 errors in 5 files** (all in `services/messaging-gateway/tests/`: `test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_1b_workers_postgres_integration.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_2_outbound_receipts_pruning_integration.py`). Cause: protocol drift after Task `4.2` added `prune_older_than`, `outbound`, `outbox`, `get_temp_link`, `download_temp_bytes`, plus 2 unused `# type: ignore[union-attr]` comments. Task `4.2` only ran `mypy --strict services/messaging-gateway/src`, missing these test errors.
- `importlinter` (via `PYTHONPATH` + `.venv/bin/python`): PASS (`Contracts: 14 kept, 0 broken.`)
- `services/messaging-gateway/tests/` with coverage (via `PYTHONPATH` + `.venv/bin/python -m pytest`): PASS (`71 passed in 7.71s`, **91%** coverage on `messaging_gateway.domain` + `messaging_gateway.application`). Note: `conftest.py` ran `alembic upgrade head` against fresh isolated `db_gateway_test_*` DBs in Postgres 18 (`:5433`).
- Full monorepo pytest (via `PYTHONPATH` + `.venv/bin/python -m pytest -q`): **FAIL (`32 failed, 596 passed, 1 warning`)**. Environment root cause: `.venv/bin/{pytest,alembic,mypy,lint-imports}` shebangs and `*.pth` files still reference `/media/jaindev/Extreme SSD2/...` while the repo is mounted at `/media/jaindev/Extreme SSD3/...`, causing `uv run` / subprocess tests to exit `rc=127` (30 tests across `infra`, `P1`, `P2`, `P5`, `eval-cli`). In addition, `test_infra_2_make_lint_passes` and `test_shared_9_make_lint_passes_with_libs_shared` also hit the 66 real `mypy .` errors above.
- Running stack health & DB check:
  - `:8002`–`:8007` `/healthz` and `/readyz`: all `200` (containers healthy).
  - `:8001` (`messaging-gateway`): **NOT BUILT / NOT RUNNING** (`docker compose ps -a` has no `messaging-gateway` container; curl returns `000`).
  - `db_gateway` in Postgres 18: **0 tables** (`Did not find any tables.`).

---

## Requirement & Acceptance Test Trace

| Requirement / AT | Test | Result |
| :--- | :--- | :--- |
| `REQ-MSG-001`, `REQ-MSG-004` / `messaging-gateway#1` | `4.1a#01`, `4.1a#09`, `4.1a#10`, `4.1a#13`, `4.1a#18` | PASS (unit/contract; live container `:8001` NOT running; `4.1a#19` human) |
| `REQ-MSG-002` / `messaging-gateway#2` | `4.1a#02` | PASS |
| `REQ-MSG-003`, `REQ-MSG-027` / `messaging-gateway#3` | `4.1a#03`, `4.1a#12`, `4.1a#14`, `4.2#17`, `4.2#19` | PARTIAL — config seeding/patch pass, but 7 of 11 `GatewayMetrics` counters are unwired (always `0`); `4.2#19` does not assert all log fields or non-`Accepted` counters |
| `REQ-MSG-011` / `messaging-gateway#4` | `4.1a#04`, `4.1a#08`, `4.1a#16`, `4.2#13` | PASS |
| `REQ-MSG-012` / `messaging-gateway#5` | `4.1a#05`, `4.1a#16` | PASS |
| `REQ-MSG-013` / `messaging-gateway#6` | `4.1a#06`, `4.1a#07`, `4.1a#16`, `4.2#12` | PASS |
| `REQ-MSG-014` / `messaging-gateway#7` | `4.1b-01`, `4.1b-02` | PASS |
| `REQ-MSG-015` / `messaging-gateway#8` | `4.1b-08`, `4.1b-09`, `4.1b-20`, `4.1b-21`, `4.1b-22`, `4.1b-23` | PASS (unit/contract/DB; live `media-storage` `:8007` not tested end-to-end) |
| `REQ-MSG-005`, `REQ-MSG-020`, `D-013` / `messaging-gateway#9` | `4.1b-07`, `4.1b-10`, `4.1b-11`, `4.1b-12`, `4.1b-19`, `4.1b-21` | PASS (text/voice; see Finding #2 for interactive replies) |
| `REQ-MSG-010`, `REQ-MSG-016`, `D-013` / `messaging-gateway#10` | `4.1b-13`, `4.1b-14`, `4.1b-15`, `4.1b-16`, `4.1b-24` | PASS |
| `REQ-MSG-017` / `messaging-gateway#11` | `4.1b-05`, `4.1b-19` | **FAIL (cross-service)** — `user.turn.received` `interactive_reply` rejected with HTTP `422` by live `conversation-brain:8004/v1/turns` (Finding #2) |
| `REQ-MSG-018` / `messaging-gateway#12` | `4.1b-03`, `4.1b-04` | PASS |
| `REQ-MSG-019` / `messaging-gateway#13` | `4.1b-06`, `4.1b-21` | PASS |
| `REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-024` / `messaging-gateway#14` | `4.2#01`, `4.2#02`, `4.2#03`, `4.2#04` | PARTIAL — unit/integration pass with `FakeWhatsAppAdapter`, but `SendMessageRequest.interactive` is untyped `dict`, `validate_outbound_message_limits` omits checks for `list_button_text`, `cta_display_text`, button/list item `id`/`title`, and `WhatsAppAdapter.send_interactive` drops `header_text`, `footer_text`, `flow_token`, `flow_screen`, `flow_data` and falls through unknown subtypes to `flow` (Finding #6) |
| `REQ-MSG-022`, `REQ-MSG-023` / `messaging-gateway#15` | `4.2#05`–`4.2#09`; **`4.2#21` MISSING/UNRUN** | **FAIL (cross-service)** — `HttpMediaStorageClient.download_temp_bytes` omits `X-Internal-Api-Key` and `X-Caller-Service`, failing live `media-storage:8007/v1/internal/download/{token}` with HTTP `401` (Finding #1). Also `4.2#06` does not assert `Storage Unavailable` + `AlertSink`, and `4.2#09` does not assert 2-attempt failure + `AlertSink` |
| `REQ-MSG-007` / `messaging-gateway#16` | `4.2#10` | PASS |
| `REQ-MSG-008`, `REQ-MSG-026` / `messaging-gateway#17` | `4.2#11`, `4.2#12` | PASS |
| `REQ-MSG-009`, `REQ-MSG-025` / `messaging-gateway#18` | `4.2#14`, `4.2#15`, `4.2#16`, `4.2#18`, `4.2#22` | PARTIAL — logic passes, but `4.2#14` does not assert `AlertSink` emission |
| `P9/card.md` Done Criterion: container healthy in Docker Compose | `4.2#23` (only runs `docker compose config`) | **FAIL / NOT DONE** — `messaging-gateway` container is not built/running and `db_gateway` has no tables (Finding #4) |
| Daily `03:00 IST` pruning (`02-orchestration.md` §6) | `4.2#20` | PASS |

---

## Integration Findings

1. **[CRITICAL] Missing internal auth headers on `GET /v1/internal/download/{token}` (`messaging-gateway` → `media-storage`)**
   - **Evidence:** `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py:137` sends only `headers = {"X-Trace-Id": trace_id}`. However, `services/media-storage/src/media_storage/api/router.py:383-387` enforces `Depends(verify_internal_api_key)` (`X-Internal-Api-Key` + `X-Caller-Service`), matching `docs/tech/contracts/api/media-storage.yaml:80-86`.
   - **Live probe:** `GET http://127.0.0.1:8007/v1/internal/download/nonexistent` with no internal headers returned `HTTP/1.1 401 Unauthorized` (`{"code":"UNAUTHORIZED","message":"Invalid or missing internal API key"}`).
   - **Impact:** Every real outbound `voice` and `image` message fails with `401` (`Download Failed`), causing images to fail and voice notes to always fall back to text. (`4.2#21` was never implemented/run.)
   - **Suggested fix:** Add `"X-Internal-Api-Key": self._internal_api_key` and `"X-Caller-Service": self._caller_service` in `HttpMediaStorageClient.download_temp_bytes`, and add a real-`media-storage` integration test (`4.2#21`).

2. **[CRITICAL] 3-way `interactive_reply` schema mismatch (`messaging-gateway` → `conversation-brain`)**
   - **Evidence:**
     - `services/messaging-gateway/src/messaging_gateway/domain/rules.py:249-280` (matching `docs/tech/contracts/events.md` §1) emits `{"subtype": "button_reply"|"list_reply"|"flow_reply", ..., "data": ...}`.
     - `services/conversation-brain/src/conversation_brain/api/schemas.py:12-38` (matching `docs/tech/contracts/api/conversation-brain.yaml:295-315`) requires `reply_type: "button_reply"|"list_reply"|"flow_response"` (and `flow_token`, `response_json` for flows). `conversation_brain/domain/birth_rules.py:423-427` also checks `interactive_reply.get("reply_type") == "flow_response"` and `interactive_reply.get("response_json")`.
     - `docs/tech/contracts/api/messaging-gateway.yaml:394-414` uses a third shape: `type: "button_reply"|"list_reply"|"flow_reply"` with `response_json`.
   - **Live probe:** `POST http://127.0.0.1:8004/v1/turns` with the exact `button_reply` `SignalEnvelope` produced by `messaging-gateway` returned `HTTP/1.1 422 Unprocessable Content` (`Field required: ... reply_type`).
   - **Impact:** Every single button tap, list selection, and WhatsApp Flow reply from `messaging-gateway` dead-letters immediately in `callback_outbox` (`4xx` permanent error).
   - **Suggested fix:** Ask the user to decide the single canonical `interactive_reply` wire schema (recommended: align `messaging-gateway`, `events.md`, and `messaging-gateway.yaml` to `conversation-brain.yaml`'s `reply_type` + `flow_response` + `response_json` so `P6`–`P8` stay untouched; OR align `conversation-brain` + all YAML to `events.md`'s `subtype` + `flow_reply` + `data`), record a `D-` decision, update the diverging side + specs, and add a live Gateway→Brain interactive contract/integration test.

3. **[HIGH] 66 `mypy .` failures across 5 locked `services/messaging-gateway/tests/` files**
   - **Evidence:** `.venv/bin/python -m mypy .` reports 66 errors in `test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_1b_workers_postgres_integration.py`, `test_4_2_outbound_reachability_receipts_unit.py`, and `test_4_2_outbound_receipts_pruning_integration.py` (protocol drift after `4.2` extended `GatewayUnitOfWork`/`BurstRepository`/`InboundDedupRepository`/`MediaStorageClient`, plus 2 unused `# type: ignore[union-attr]`). Also breaks `test_infra_2_make_lint_passes` and `test_shared_9_make_lint_passes_with_libs_shared`.
   - **Suggested fix:** Unlock, update test fakes / remove stale ignores, and re-lock via `tests_lock.py` (with a `D-` entry in `DECISIONS.md`), then verify repo-wide `mypy .` returns 0 errors.

4. **[HIGH] `messaging-gateway` container not built/started; `db_gateway` unmigrated**
   - **Evidence:** `docker compose ps -a` shows no `messaging-gateway` container; `:8001/healthz` and `/readyz` return connection refused; `psql -d db_gateway -c "\dt"` returns `Did not find any tables.`. Directly misses `P9/card.md` Done Criterion ("`messaging-gateway` container healthy in Docker Compose").
   - **Suggested fix:** After Findings #1–#2 are fixed, build and start `messaging-gateway` via `docker compose up -d --build messaging-gateway`, verify Alembic runs cleanly on empty `db_gateway` (all 10 tables), and confirm `:8001/healthz` and `:8001/readyz` return `200`.

5. **[MEDIUM] Inconsistent auth helpers & `422` vs `403` status codes (`D-007`, `D-049`)**
   - **Evidence:** All 6 earlier services use `shared.auth.verify_internal_api_key` and `shared.auth.verify_admin_api_key` (reads `os.environ`, returns `403` on missing `X-Caller-Service`/`X-Operator-Id`). In `messaging-gateway`, `/v1/admin/{config,blocklist,allowlist}` use `shared.auth.verify_admin_api_key` (`403`), whereas `/v1/messages`, `/v1/activity/typing`, `/v1/users/.../reachability`, and `/v1/admin/metrics` use custom `api/dependencies.py` helpers (`require_internal_auth`, `require_admin_auth`) reading `GatewaySettings` and returning `422`. Locked `test_4_2_17` asserts `422`.
   - **Suggested fix:** Either switch those 4 routes to `shared.auth.verify_internal_api_key` / `verify_admin_api_key` (`403`) and update `test_4_2_17` (recommended for cross-service consistency), or document an approved exception in `DECISIONS.md`.

6. **[MEDIUM] `GatewayMetrics` unwired for 7 of 11 counters & `WhatsAppAdapter.send_interactive` omits optional fields / falls through unknown subtypes**
   - **Evidence:** `bootstrap.py:183-216` passes `metrics` only to `SendMessageUseCase` and `GetMetricsUseCase`; `inbound_received`, `inbound_deduped`, `inbound_blocked`, `inbound_paused`, `bursts_flushed`, `stt_succeeded`, `stt_failed` are never incremented (always `0`). In `whatsapp_adapter.py:478-544`, `header_text`, `footer_text`, `flow_token`, `flow_screen`, `flow_data` are dropped from Graph payloads, and unknown subtypes fall through `else:` to `type: "flow"`. `api/schemas.py:37` uses untyped `dict[str, Any]` for `interactive`, and `validate_outbound_message_limits` omits checks for `list_button_text`, `cta_display_text`, and button/list item `id`/`title`.
   - **Suggested fix:** Wire `metrics` into `IngestWebhookUseCase` and `FlushBurstUseCase`; type `SendMessageRequest.interactive` (or validate required fields + explicit `subtype == "flow_form"` check) and forward optional Graph fields in `WhatsAppAdapter.send_interactive`.

7. **[LOW] `.env.example` missing `messaging-gateway` variables**
   - **Evidence:** `.env.example` defines only `WHATSAPP_MODE=real` and omits `MESSAGING_GATEWAY_PORT`, `WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_API_BASE_URL`, `WHATSAPP_API_VERSION`, `MEDIA_STORAGE_URL`, `VOICE_SPEECH_URL`, `CONVERSATION_BRAIN_URL`.
   - **Suggested fix:** Add documented placeholder entries matching `docker-compose.yml` and `messaging-gateway.md` §12.

8. **[LOW] Horizontal multi-worker lease gap on text-only bursts & DB connect timeout**
   - **Evidence:** `adapters/db/repositories.py:421-425` (`claim_due_bursts`) does not set `locked_until` when `voice_count == 0`, so two concurrent worker replicas could claim the same text-only burst before Tx 2 commits `completed` (safe in v1 single container, breaks horizontal scaling note in §11). Also `bootstrap.py:137` uses `connect_args={"timeout": 2}` vs §9 `5s`.
   - **Suggested fix:** Set `locked_until` + filter `locked_until IS NULL OR locked_until <= now` on collecting due bursts, and align connect timeout to `5`.

---

## Verified Matching Cross-Service Contracts
- `messaging-gateway` → `media-storage` `POST /v1/media` (JSON `source_url` mode): fields, headers, `X-Idempotency-Key`, MIME normalization (`; codecs=opus` stripped), and `MediaEnvelope` match `media-storage.yaml` and `media-storage/api/router.py`.
- `messaging-gateway` → `media-storage` `POST /v1/media/{id}/temp-link`: headers and `TempLinkEnvelope` match.
- `messaging-gateway` → `voice-speech` `POST /v1/stt`: fields, headers (`X-Internal-Api-Key`, `X-Caller-Service`, `X-Trace-Id`, `X-Turn-Id`), timeout `190s`, and `SttEnvelope` match `voice-speech.yaml` and `voice-speech/api/router.py`.
- `messaging-gateway` → `conversation-brain` `POST /v1/turns` (text & voice items only) and `POST /v1/callbacks/delivery-status`: envelopes and headers (including `X-Caller-Service="messaging-gateway"` required by `_require_caller`) match `conversation-brain.yaml`.
- `conversation-brain` → `messaging-gateway` `POST /v1/messages` (text, voice, image, `buttons` interactive), `POST /v1/activity/typing`, `GET /v1/users/{channel}/{id}/reachability`: fields and response handling match (`provider_message_id` is additive and ignored cleanly).

---

## Unapproved Choices & Decision Log Gaps
- **Missing `D-` entries in `docs/tech/DECISIONS.md`:** Task `4.1b` (`test_4_1b_inbound_burst_stt_unit.py`, `tests/integration/conftest.py`, etc.) and Task `4.2` (`test_4_2_*` Round 3 unblock amendments) edited and re-locked locked test files without `D-` entries in `DECISIONS.md` (unlike `D-064` for `4.1a`, `D-043`/`D-045`/`D-046`/`D-048`/`D-049`/`D-054`/`D-055`/`D-060`).
- **Deferred deviations in Task `4.2` with no decision record:** custom `422` auth helpers instead of `shared.auth` (`403`), 7 unwired `GatewayMetrics` counters, omitted optional `WhatsAppAdapter.send_interactive` fields, and untyped `SendMessageRequest.interactive`.
- **No new unapproved third-party dependencies:** `services/messaging-gateway/pyproject.toml` uses only `alembic`, `pydantic-settings`, `shared`, and `uvicorn`.

---

## Not Checked (and Why)
- **Full `make lint` and 30 subprocess-based regression tests (`infra#6b`, `P1`, `P2`, `P5`, `eval-cli`):** `.venv` editable pointers and script shebangs still point to `/media/jaindev/Extreme SSD2/...` while the workspace is mounted at `/media/jaindev/Extreme SSD3/...` (`rc=127`). Needs `uv sync` to refresh `.venv` before re-running full `make lint` and `make test`.
- **Live `messaging-gateway` (`:8001`) container health & end-to-end flows through `:8001`:** container is not built/started yet and `db_gateway` is empty (covered by Finding #4).
- **Live `voice-speech` `POST /v1/stt` and `media-storage` `POST /v1/media` (`source_url`) round-trips through `messaging-gateway`:** not executed because `messaging-gateway` is not running and real provider keys are not configured.
- **Real Meta WhatsApp Cloud API verification (`4.1a#19`, `4.1b-25`, `4.2#24`):** human check held outside automated CI.

---

## Human Checks
1. Refresh `.venv` for the `Extreme SSD3` mount path (`uv sync`) and verify `make lint` once `4.2-fix1` lands.
2. With real Meta WhatsApp Cloud API credentials in `.env` (`WHATSAPP_MODE=real`) and a public tunnel URL:
   - Configure callback URL `https://<tunnel>/v1/webhooks/whatsapp` and `WHATSAPP_VERIFY_TOKEN` in Meta App Dashboard and verify `GET` challenge (`200`). (`4.1a#19`)
   - Send a real WhatsApp text, voice note, button/list/Flow interactive reply, and unsupported image; verify HMAC check, `media-storage` persistence, burst settling + STT, `conversation-brain` turn delivery, and polite image notice. (`4.1b-25`)
   - Send an outbound reply via `POST http://127.0.0.1:8001/v1/messages` (text, voice, image, interactive) and confirm phone receipt plus `db_gateway.outbound_messages` progressing `Accepted → Delivered → Read`. (`4.2#24`)

---

## Proposed DAG Changes
1. **Add fix task `4.2-fix1` to `P9`** (`depends_on: ["4.2"]`, keep `P9` `in_progress`):
   - **Folders:** `["services/messaging-gateway/", "docs/tech/contracts/events.md", "docs/tech/contracts/api/messaging-gateway.yaml", "docs/tech/services/messaging-gateway.md", ".env.example"]` *(plus `"services/conversation-brain/"` and `"docs/tech/contracts/api/conversation-brain.yaml"` only if the user chooses `events.md`'s `subtype` schema over `conversation-brain.yaml`'s `reply_type` schema in Finding #2)*
   - **Scope:**
     1. Fix Finding #1 (`X-Internal-Api-Key` + `X-Caller-Service` in `HttpMediaStorageClient.download_temp_bytes`) and add live/contract `4.2#21` integration coverage against `media-storage:8007`.
     2. Fix Finding #2 (resolve 3-way `interactive_reply` contract drift after user decides canonical schema) and add live Gateway→Brain interactive test.
     3. Fix Finding #3 (update the 5 locked `services/messaging-gateway/tests/` files so repo-wide `mypy .` passes with 0 errors; re-lock & record in `DECISIONS.md`).
     4. Fix Finding #4 (build & start `messaging-gateway` container in Docker Compose, verify `alembic upgrade head` on empty `db_gateway`, verify `:8001/healthz` & `:8001/readyz` return `200`).
     5. Fix Finding #5 (standardize on `shared.auth.verify_internal_api_key` / `verify_admin_api_key` returning `403` and update `test_4_2_17`, or record approved exception).
     6. Fix Finding #6 (wire all 7 missing `GatewayMetrics` counters; validate interactive subtypes/required fields + forward optional Graph fields in `WhatsAppAdapter.send_interactive`; tighten missing `AlertSink` assertions in `4.2#06`, `4.2#09`, `4.2#14`).
     7. Fix Findings #7–#8 (add missing `messaging-gateway` vars to `.env.example`; set `locked_until` on text-only collecting bursts in `claim_due_bursts`; DB connect timeout `5s`).
     8. Record retroactive `D-` approval entry for `4.1b` and `4.2` locked-test edits in `docs/tech/DECISIONS.md`.
2. **Update `5.1.depends_on` (`P10`):** add `"4.2-fix1"` alongside `"4.2"`.
3. **Tasks to mark `stale`:** none if Finding #2 aligns `messaging-gateway` + `events.md` + `messaging-gateway.yaml` to `conversation-brain.yaml`; if the user instead chooses to change `conversation-brain.yaml`, mark `3.2c` / `3.3` contract handling stale for update in `4.2-fix1`.
