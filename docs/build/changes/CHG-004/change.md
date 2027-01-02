# CHG-004: Refactor messaging-gateway service

Status: verified
Size: Full
Date: 2027-01-02

## Request
`/change refactor Message gateway service.`

## Why
`messaging-gateway` works, but several files and functions have grown past maintainable size and complexity limits (2 files over 400 lines, 20 functions over 50 lines, 10 functions with complexity over 10), and a small amount of dead code and near-duplication remains. This refactor brings every source file within the repo's design limits (`lld-rules.md`) without changing any observable behaviour.

## Today
Baseline measured on `services/messaging-gateway/src` via `code_health.py` (`docs/build/changes/CHG-004/baseline.json`):
- **55 source files, 7,091 lines**
- **2 files over 400 lines:** `adapters/db/repositories.py` (904 lines), `application/send_message_use_case.py` (549 lines)
- **20 functions over 50 lines** (see Numbers below)
- **10 functions with complexity over 10** (see Numbers below)
- **5 unreferenced names** (`has_pending_voice_items` × 2, `set_many` × 2, `can_transition_burst`), **1 test-only name** (`WebhookChallengeUnsupportedError`)
- **0 AST-identical function bodies**, **0 stub classes**, **0 no-op functions**
- **Tests:** 99 unit + contract tests pass. 19 integration tests could not run because local Postgres on port `5433` is not listening. Branch coverage from the 99 passing tests is 80% (2,703 stmts, 469 miss, 534 branch, 95 brpart).

## After the change
- Every source file is ≤400 lines, every function is ≤50 lines, and every function has cyclomatic complexity ≤10.
- Confirmed unused code and near-duplication are removed or consolidated.
- Layer boundaries (`api/`, `application/`, `domain/`, `ports/`, `adapters/`, `worker/`), `import-linter` contracts, and provider-isolation AST rules remain intact.
- Zero behaviour changes: replies, status strings, endpoints, OpenAPI description, database rows, events, and migrations are unchanged.

## Stays the same
- All HTTP endpoints, status codes, headers, and OpenAPI schema (`docs/tech/contracts/api/messaging-gateway.yaml`).
- All database models and Alembic migrations (`alembic/versions/`).
- All outbound events, webhook parsing, gating, burst settling, STT relay, delivery receipts, outbox dispatch, alerts, and metrics.
- `WebhookChallengeUnsupportedError` (`domain/errors.py:59`) stays — it backs the documented HTTP `405` contract for channels without GET challenge support (`REQ-MSG-028`).
- `SendMessageCommand` stays in `application/send_message_use_case.py` (and `_media_storage_client` / `_alert_sink` attribute names stay intact) to avoid unnecessary churn on callers and locked tests.
- `worker/tasks.py`, `admin_use_cases.py`, `ports/repositories.py::OutboxEventLike`, `adapters/providers/registry.py`, and `adapters/providers/whatsapp/fake.py` stay as-is.
- `DispatchOutboxUseCase.execute()` stays unless the user chooses Option B (remove it and update 1 line in locked `test_4_2_outbound_receipts_pruning_integration.py:940`).

## Numbers (baseline → target)

### Files over 400 lines
| File | Baseline | Target |
|---|---:|---:|
| `adapters/db/repositories.py` | 904 | ≤400 (~265) |
| `application/send_message_use_case.py` | 549 | ≤400 (~295) |

### Functions over 50 lines / complexity over 10
| Function | Lines (base → target) | Complexity (base → target) |
|---|---:|---:|
| `adapters/clients/media_storage_client.py::store_media_from_url` | 53 → ≤50 (~30) | ≤10 |
| `adapters/clients/media_storage_client.py::download_temp_bytes` | 57 → ≤50 (~26) | ≤10 |
| `adapters/clients/voice_speech_client.py::transcribe` | 58 → ≤50 (~35) | ≤10 |
| `adapters/db/repositories.py::SqlAlchemyBurstRepository.claim_due_bursts` | 77 → ≤50 (~28) | ≤10 |
| `adapters/providers/whatsapp/adapter.py::WhatsAppAdapter._post_message_payload` | 53 → ≤50 (~30) | ≤10 |
| `adapters/providers/whatsapp/media.py::resolve_whatsapp_media_download` | 73 → ≤50 (~35) | ≤10 |
| `adapters/providers/whatsapp/payloads.py::validate_whatsapp_outbound` | ≤50 (~16) | 12 → ≤10 (≤5) |
| `adapters/providers/whatsapp/payloads.py::_validate_interactive` | 60 → ≤50 (~14) | 19 → ≤10 (≤6) |
| `adapters/providers/whatsapp/payloads.py::build_interactive_payload` | 93 → ≤50 (~24) | 11 → ≤10 (≤7) |
| `adapters/providers/whatsapp/webhook.py::_parse_interactive_payload` | 70 → ≤50 (~12) | 12 → ≤10 (≤5) |
| `adapters/providers/whatsapp/webhook.py::_parse_inbound_message` | 74 → ≤50 (~32) | ≤10 (≤7) |
| `adapters/providers/whatsapp/webhook.py::parse_whatsapp_webhook` | ≤50 (~10) | 16 → ≤10 (≤3) |
| `domain/rules.py::validate_config_patch` | ≤50 (~8) | 14 → ≤10 (≤3) |
| `bootstrap.py::build_container` | 126 → ≤50 (~45) | ≤10 |
| `application/dispatch_outbox_use_case.py::DispatchOutboxUseCase.execute_once` | 98 → ≤50 (~26) | ≤10 |
| `application/fetch_voice_media_use_case.py::FetchVoiceMediaUseCase.execute_once` | 168 → ≤50 (~10) | 14 → ≤10 (≤2) |
| `application/flush_burst_use_case.py::FlushBurstUseCase._process_burst` | 156 → ≤50 (~26) | 12 → ≤10 (≤5) |
| `application/flush_burst_use_case.py::FlushBurstUseCase.sweep_stuck_voice` | 59 → ≤50 (~28) | ≤10 |
| `application/ingest_webhook_use_case.py::IngestWebhookUseCase._handle_delivery_status` | 57 → ≤50 (~28) | ≤10 |
| `application/ingest_webhook_use_case.py::IngestWebhookUseCase._enqueue_burst_item` | 70 → ≤50 (~30) | ≤10 |
| `application/ingest_webhook_use_case.py::IngestWebhookUseCase._handle_inbound` | 170 → ≤50 (~30) | 13 → ≤10 (≤5) |
| `application/send_message_use_case.py::SendMessageUseCase.execute` | 167 → ≤50 (~45) | 11 → ≤10 (≤5) |
| `application/send_message_use_case.py::SendMessageUseCase._fetch_and_send_media` | 78 → ≤50 (~30) | ≤10 |

## Deletions

### Group A: Unused repository protocol & SQL methods
| Item | Evidence |
|---|---|
| `ports/repositories.py:81` `WorkerBurstRepository.has_pending_voice_items` & `adapters/db/repositories.py:387-396` `SqlAlchemyBurstRepository.has_pending_voice_items` | Repo-wide `git grep has_pending_voice_items`: only defined in port, SQL repo, and unit-test fake `test_4_1b_inbound_burst_stt_unit.py:385`. 0 callers anywhere. `claim_due_bursts` checks pending items in SQL via `~exists(...)`. |
| `ports/repositories.py:192-194` `ConfigRepository.set_many` & `adapters/db/repositories.py:797-821` `SqlAlchemyConfigRepository.set_many` | Repo-wide `git grep set_many`: only defined in port, SQL repo, and 3 unit-test fakes (`test_4_1a_ingest_gating_unit.py:261`, `test_4_1b_inbound_burst_stt_unit.py:643`, `test_4_2_outbound_reachability_receipts_unit.py:385`). `libs/shared` uses `upsert_many`. 0 callers anywhere. |

### Group B: Dead domain helper, alias shim, and unreachable return
| Item | Evidence |
|---|---|
| `domain/state_machine.py:52-54` `can_transition_burst` & `31-43` `_BURST_TRANSITIONS` | Repo-wide `git grep`: 0 callers for `can_transition_burst`; `_BURST_TRANSITIONS` is only referenced inside `can_transition_burst`. |
| `domain/rules.py:248` `_format_utc_iso` alias shim | Only used in 3 internal calls (`rules.py:260, 274, 338`); replace with `format_utc_iso` directly. |
| `adapters/clients/media_storage_client.py:187-191` unreachable trailing `return` | `for attempt in range(2):` returns unconditionally on `attempt == 1` in both exception and HTTP status branches. |

## Design (new files & decompositions)
All layers stay flat inside `api/`, `application/`, `domain/`, `ports/`, `adapters/`, `worker/` (no new subfolders).

**New files (5):**
- `adapters/db/burst_repository.py` (~345L): `SqlAlchemyBurstRepository` + `_to_burst_buffer`, `_to_burst_item`, and decomposed `claim_due_bursts` helpers (`_build_due_bursts_stmt`, `_load_items_by_burst`, `_apply_burst_claim`).
- `adapters/db/outbound_repositories.py` (~280L): `SqlAlchemyOutboundMessageRepository`, `SqlAlchemyOutboxRepository`, `_to_outbound_message`, `_to_outbox_event`.
- `application/burst_notifications.py` (~65L): `send_burst_notice_if_registered`, `emit_burst_alert`, `notify_stuck_burst`.
- `application/burst_enqueue.py` (~75L): `_prepare_burst_buffer`, `enqueue_burst_item`.
- `application/outbound_delivery.py` (~215L): `build_outbound_envelope`, `metric_key_for_outbound_status`, `safe_emit_alert`, `safe_call_provider`, `fallback_or_fail`, `_download_outbound_media`, `fetch_and_send_media`, `dispatch_to_provider`.

**In-place decompositions:**
- `domain/rules.py`: split `validate_config_patch` into `_validate_access_mode`, `_validate_bool_config`, `_validate_int_config`, `_validate_str_config`, `_validate_config_entry`; remove `_format_utc_iso` alias.
- `bootstrap.py`: extract `_resolve_registry_and_default_channel`, `_build_clients`, `_build_worker_stack`.
- `adapters/clients/_http.py`, `media_storage_client.py`, `voice_speech_client.py`, `brain_client.py`: add `build_internal_headers` and `post_api_envelope` in `_http.py`; extract `_download_attempt` in `media_storage_client.py` and delete unreachable line 187.
- `adapters/providers/whatsapp/media.py`: extract `_parse_media_resolve_response`.
- `adapters/providers/whatsapp/adapter.py`: extract `_messages_request_target` (shared with `mark_read_and_typing`) and `_parse_send_success_response`.
- `adapters/providers/whatsapp/payloads.py`: split `validate_whatsapp_outbound` (`_validate_text_outbound`, `_validate_voice_outbound`, `_validate_image_outbound`), `_validate_interactive` (4 subtype validators), and `build_interactive_payload` (4 subtype builders).
- `adapters/providers/whatsapp/webhook.py`: add `_parse_unix_timestamp` (shared by inbound & delivery status), split `_parse_interactive_payload` (`_parse_button_reply`, `_parse_list_reply`, `_parse_nfm_response_json`, `_parse_nfm_reply`), split `_parse_inbound_message` (`_extract_voice_media_id`, `_parse_inbound_body_event`), split `parse_whatsapp_webhook` (`_iter_webhook_values`, `_parse_value_events`).
- `application/dispatch_outbox_use_case.py`: extract `_settle_event`, `_record_delivery_outcome`.
- `application/fetch_voice_media_use_case.py`: add `_VoiceFetchOutcome`; extract `_claim_item_contexts`, `_fetch_item_media`, `_persist_fetch_outcome`, `_notify_fetch_failure`, `_process_claimed_item`.
- `application/flush_burst_use_case.py`: move notice/alert helpers to `burst_notifications.py`; extract `_handle_media_store_failure`, `_run_burst_stt`, `_handle_stt_failure`, `_complete_burst`.
- `application/ingest_webhook_use_case.py`: move burst enqueue to `burst_enqueue.py`; add `_InboundOutcome`; extract `_enqueue_delivery_status_update`, `_log_inbound`, `_handle_allowed_inbound`, `_handle_inbound_tx`.
- `application/send_message_use_case.py`: move delivery/media/fallback helpers to `outbound_delivery.py` (reusing `fallback_or_fail` on provider `Failed`); extract `_prepare_command`, `_reserve_and_check_window`, `_error_for_send_status`, `_emit_uncertain_alert`.

**Doc update after approval:**
- Update `docs/tech/services/messaging-gateway.md` §3a folder tree for the 5 new files.

## Proof (golden scenarios to record on untouched code first)
1. Webhook GET challenge (`200`, `403`, `404`, `405` via `WebhookChallengeUnsupportedError`).
2. Webhook POST inbound gating & burst enqueue (invalid HMAC, malformed/non-dict JSON, dedup, blocked, `approved_only`, `global_pause` notice+cooldown/active/tester, `sticker`/`reaction`, unsupported media, oversized text `>3000` vs `3000`, mixed text+voice+interactive subtypes).
3. Voice media relay (`FetchVoiceMediaUseCase.execute_once`): happy path, missing `provider_media_id`, unknown channel, resolve failure (`retryable=True/False`), store failure/exception.
4. Burst flush & stuck-voice sweep (`FlushBurstUseCase`): text-only, parallel multi-voice STT, `media_fetch_status="failed"`, STT `Needs Clarification` (no alert), STT `Provider Failed`/exception/missing `audio_media_id` (alert+notice), `sweep_stuck_voice`.
5. Delivery status webhooks: monotonic transitions, backward/duplicate ignored, `Read -> Failed` ignored, unknown id ignored, outbox row enqueued.
6. Outbox dispatch (`DispatchOutboxUseCase.execute_once` & `.execute()`): `2xx`, `5xx`/`429`/transport retry backoff, `4xx` dead-letter+alert, `max_attempts` dead-letter+alert.
7. Outbound send (`SendMessageUseCase.execute`): text/voice/image/4 interactive subtypes + validation limits, idempotency replay & `409`, blocked, window closed, temp-link alerting vs non-alerting failure, download retry+alert+fallback, provider `Failed` fallback, provider exception `Uncertain`, `last_activity_at`.
8. Reachability, typing, admin, pruning, health, WhatsApp adapter responses (`/healthz`, `/readyz`, `CheckReachabilityUseCase`, `ShowActivityUseCase`, `GetMetricsUseCase`, `GetConfigUseCase`, `PatchConfigUseCase`, `ManageBlocklistUseCase`, `ManageAllowlistUseCase`, `PruneRecordsUseCase` once DB is up, `WhatsAppAdapter` resolve/upload/post/typing).

## Unproven (lines/branches not covered by current unit+contract run)
**Integration-only (needs local Postgres on `:5433`):**
- `adapters/db/repositories.py` (24%, 206 miss — excluding dead `388-396`, `800-821`)
- `adapters/db/uow.py` (37%, 26 miss)
- `application/prune_records_use_case.py` (52%, 10 miss)
- `bootstrap.py:157`, `main.py:31-38`, `api/health_router.py:26`, `api/admin_router.py:41-43,59`
- `application/admin_use_cases.py:47,60-61,94-96`
- `application/dispatch_outbox_use_case.py:40` (`.execute()` alias)
- `application/send_message_use_case.py:155-170,395-409,453-456,482-483`
- `worker/runner.py:106-144,152-157` and `worker/tasks.py:20,24,28,32`

**Genuinely unexercised even by integration tests:**
- `domain/state_machine.py:68` (`should_advance_delivery_status` returning `False` for statuses outside `_DELIVERY_RANK`)
- `application/admin_use_cases.py:137-139` (`ManageAllowlistUseCase` `"remove"` action)
- `worker/runner.py:38-42,77-87,90-99` and `worker/tasks.py:36-37` (`_seconds_until_next_0300_ist`, poll loop exception, daily prune loop)
- `adapters/clients/_http.py:31-32`; `brain_client.py:49->52,60-61,70-71`; `media_storage_client.py:68-69,111-112,129,150->184,153-157`; `voice_speech_client.py:55,65-66`
- `adapters/providers/registry.py:20->exit`; `whatsapp/__init__.py:50`; `whatsapp/adapter.py:103,144-150,153->161,159->161,166,271->exit`; `whatsapp/fake.py:111-113,125-127,145`; `whatsapp/media.py:75-76,139-145`
- `whatsapp/payloads.py:58,69,74,83,104,107->102,111,124-131,156->158,209,226->228,228->235,230->232,232->234`
- `whatsapp/webhook.py:35,74,79,91,106,112,117-120,139,148,152-153,161-162,184,196,215,225,233-234,239-241,262,266,269,272,275,280,282->278,288,292->286`
- `api/dependencies.py:18`; `api/router.py:53-54,57`
- `application/_helpers.py:71-81,83`; `dispatch_outbox_use_case.py:108->53`; `fetch_voice_media_use_case.py:34-40,93-94,96-98,102-104,133-135,166->181,213->79`; `flush_burst_use_case.py:68-76,120,133-134,152-174,224->231,346->360,360->367`; `ingest_webhook_use_case.py:81->77,99-100,104-106,181`; `metrics.py:31`; `send_message_use_case.py:183->188,234-235,326-327,369,472,513->526`; `show_activity_use_case.py:36`
- `domain/rules.py:126,162,172,187,194,196-201,209-217,236,315,317,321`

## Locked tests to unlock
| File | Line(s) | Old check → New check | Requirement |
|---|---|---|---|
| `services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py` | 261 | Remove dead `FakeConfigRepository.set_many(...)` | Inbound gating / config protocol parity |
| `services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py` | 385, 643 | Remove dead `FakeBurstRepository.has_pending_voice_items(...)` and `FakeConfigRepository.set_many(...)` | Burst / STT / config protocol parity |
| `services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py` | 385 | Remove dead `FakeConfigRepository.set_many(...)` | Outbound / reachability config protocol parity |

*(Conditional — only if user chooses to delete `DispatchOutboxUseCase.execute()` alias:)*
| `services/messaging-gateway/tests/integration/test_4_2_outbound_receipts_pruning_integration.py` | 940 | `dispatch_outbox.execute()` → `dispatch_outbox.execute_once()` | `4.2` outbox dispatch + metrics |

## Acceptance criteria
| ID | Given | When | Then |
|----|-------|------|------|
| CHG-004#1 | Golden behaviour recordings captured on untouched code | Recordings re-run after all refactor tasks | Identical HTTP statuses, bodies, DB/fake mutations, adapter/client calls, alerts, and metrics |
| CHG-004#2 | All source edits complete | Full `messaging-gateway` test suite (unit, contract, integration with Postgres `:5433`) and `make lint` run | All pass |
| CHG-004#3 | Refactor complete | `git diff` checked on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/` | No changes to API contracts or migrations |
| CHG-004#4 | Refactor complete | `code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require ...` | Prints `PASSED` (0 files >400L, 0 functions >50L, 0 functions complexity >10) |

## Impact
- **Services and folders:** `services/messaging-gateway/src/messaging_gateway/` (only) + 3 locked unit test files (+ 1 integration test if `execute()` alias removed)
- **Specs and contracts:** `docs/tech/services/messaging-gateway.md` §3a folder tree only; no API/event contract changes
- **Database or stored data:** None
- **Money, safety, personal data:** None
- **Approved tests that will have to change:** Listed under "Locked tests to unlock" above

## Risks and undo
- **Risk:** Splitting `repositories.py` and `send_message_use_case.py` while Postgres `:5433` is stopped could hide SQL or integration regressions. Mitigation: start Postgres `:5433` before running Task 1 / Task 14 / Final check.
- **Risk:** Provider-isolation AST test (`test_c1_2_provider_isolation_unit.py`) rejects `"whatsapp"` literals or imports outside `adapters/providers/whatsapp/` and `bootstrap.py`. Mitigation: keep all WhatsApp helpers inside `adapters/providers/whatsapp/`.
- **Undo:** Each task is small and committed independently by the user; reverting a task restores the prior state.

## Questions and answers
| Question | Answer | Decision (`D-`) |
|----------|--------|-----------------|
| Keep or delete `DispatchOutboxUseCase.execute()` alias? | Keep it (zero integration test changes) | `D-095` |
| Keep `WebhookChallengeUnsupportedError`? | Keep it (backs documented HTTP `405` contract) | `D-095` |
| Keep 5 new helper files flat inside `application/` & `adapters/db/` (no subfolders)? | Yes — keep flat, no new subfolders | `D-095` |
| Track potential bugs found separately (not in CHG-004)? | Yes — strictly behaviour-preserving | `D-095` |

## Out of scope
Potential bugs / doubtful behaviour discovered during analysis (do NOT fix in CHG-004):
1. `LOG_LEVEL` silently ignored (`libs/shared/src/shared/logging.py:42-59` hardcodes `INFO`).
2. `GatewaySettings.admin_api_key` / `internal_api_key` unused for inbound auth (`libs/shared/src/shared/auth.py` reads `os.environ`).
3. Unknown WhatsApp inbound message types dropped before `classify_inbound_modality` fallback (`webhook.py:209` vs `rules.py:222-236`).
4. Alert-sink calls without `try/except` in `fetch_voice_media_use_case.py`, `flush_burst_use_case.py`, and `dispatch_outbox_use_case.py`.
5. Double-write on failed voice fetch claim (`repositories.py:454-467` vs `flush_burst_use_case.py:152-174`).
6. Silent upsert in `SqlAlchemyBurstRepository.update_buffer`.
7. `ShowActivityUseCase` reports `{"sent": True}` even when WhatsApp adapter swallows errors.
8. Inconsistent `notice_category` log field in `ingest_webhook_use_case.py:362`.
9. Implicit `else` → `"image"` in `SendMessageUseCase._dispatch_to_provider`.
10. Same class name `SendMessageCommand` in `domain/messages.py` and `application/send_message_use_case.py`.
11. Unreachable defensive `else` in `payloads.py:240-243`, magic `timeout=3.0` constants, temp-link alerting asymmetry, untyped `PATCH /v1/admin/config` body, and missing test for `ManageAllowlistUseCase` `"remove"`.
