# Task C4.8 — Cases: Decompose `whatsapp/webhook.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` only. Zero new files or subfolders; zero edits to `adapter.py`, `media.py`, `payloads.py`, `fake.py`, `settings.py`, `__init__.py`, test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1`–`C4.7` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 12 unique `src/` files modified across `C4.2`–`C4.7`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.8`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` target passes, and no locked tests are unlocked.

---

## Approved Decomposition Scope (from `CHG-004/change.md`, `baseline.json` & `D-095`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` and post-`C4.7` counts from `docs/build/phases/C4/C4.7/report.md` (do not read `whatsapp/webhook.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target file (`code_health.py --require` target in `C4/card.md`):**
  `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py`
  1. `_parse_interactive_payload`
     - Baseline: line `70`, length **`70`**, cyclomatic complexity **`12`**
     - Target: length **`≤50`** (design target `~12`), cyclomatic complexity **`≤10`** (design target `≤5`)
     - Approved helpers: `_parse_button_reply`, `_parse_list_reply`, `_parse_nfm_response_json`, `_parse_nfm_reply`
  2. `_parse_inbound_message`
     - Baseline: line `142`, length **`74`**, cyclomatic complexity `≤10`
     - Target: length **`≤50`** (design target `~32`), cyclomatic complexity **`≤10`** (design target `≤7`)
     - Approved helpers: `_extract_voice_media_id`, `_parse_inbound_body_event`
  3. `parse_whatsapp_webhook`
     - Baseline: line `255`, length `≤50`, cyclomatic complexity **`16`**
     - Target: length **`≤50`** (design target `~10`), cyclomatic complexity **`≤10`** (design target `≤3`)
     - Approved helpers: `_iter_webhook_values`, `_parse_value_events`
  4. Shared helper (in-place, flat inside `webhook.py`):
     - `_parse_unix_timestamp` (shared by inbound and delivery status parsing)
  - File/other status: `webhook.py` does not appear in `big_file`, `duplicate`, `unused`, `noop`, `stub_class`, or `test_only`.
- **Unchanged public & provider-isolation contract (`00-baseline.md` §4/§5, `01-code-architecture.md` §3, `messaging-gateway.md` §3a, §5.1, §5.2, §6.1, §7.2, §10, §13, `D-007`, `D-024`, `D-065`, `D-077`, `D-080`, `D-095`):**
  - `verify_challenge(query_params) -> str`: echoes `hub.challenge` (`200 text/plain`) for valid `hub.mode=subscribe` and matching `hub.verify_token`; raises `403` `ErrorEnvelope` on mismatch/invalid mode (`REQ-MSG-028`, `messaging-gateway.md` §5.1, `D-077`). (`WebhookChallengeUnsupportedError` / `405` stays in `domain/errors.py` per `D-095`.)
  - `verify_webhook_signature(headers, raw_body) -> bool`: verifies `X-Hub-Signature-256` HMAC-SHA256 against `GATEWAY_WHATSAPP__APP_SECRET` using constant-time `hmac.compare_digest`; missing/invalid signature rejects `POST /v1/webhooks/whatsapp` with `401` `ErrorEnvelope` (`REQ-MSG-028`, `messaging-gateway.md` §5.2, §10, `D-007`, `D-077`).
  - `parse_webhook(payload) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]`:
    - Parses inbound messages (`text`, `voice` with `provider_media_id`, `interactive`, `sticker`/`reaction`, unsupported media `image`/`document`/`video`/`location`) verbatim with zero keyword scanning or text rewriting (`REQ-MSG-002`, `REQ-MSG-005`, `REQ-MSG-014`–`REQ-MSG-019`, `REQ-MSG-028`).
    - Canonical `interactive_reply` mapping (`D-065`, `messaging-gateway.md` §6.1): `button_reply` (`{"reply_type": "button_reply", "id": ..., "title": ...}`), `list_reply` (`{"reply_type": "list_reply", "id": ..., "title": ..., "description": ...}`), and `nfm_reply` → `flow_response` (`text = body` if non-empty else canonical JSON string of `response_json`; `interactive_reply_json = {"reply_type": "flow_response", "flow_token": ..., "response_json": ...}`).
    - Parses delivery status events (`Accepted`/`Delivered`/`Read`/`Failed` + failure/error details + timestamps) cleanly for monotonic status tracking (`REQ-MSG-009`, `messaging-gateway.md` §6.1, §7.2).
  - Provider isolation & PII hygiene: all WhatsApp webhook verification, parsing, `flow_reply` mapping, and `"whatsapp"` literals stay strictly inside `adapters/providers/whatsapp/` (`REQ-MSG-028`, `D-077`, `D-080`, `test_c1_2_provider_isolation_unit.py`); zero raw message text or webhook secrets logged (`messaging-gateway.md` §10).
  - Out-of-scope item preserved: unknown WhatsApp inbound message types dropped before `classify_inbound_modality` fallback (`CHG-004/change.md` §Out of scope #3) stays untouched / strictly behaviour-preserving per `D-095`.

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.8-01` | `CHG-004#1`, `REQ-MSG-002`, `REQ-MSG-005`, `REQ-MSG-009`, `REQ-MSG-014`–`REQ-MSG-020`, `REQ-MSG-028`, `D-007`, `D-024`, `D-065`, `D-077`, `D-095`, `C4.1` locked golden contract suite (`c4_1_01_04_webhook_get_challenge.json`, `c4_1_05_06_webhook_post_auth_and_json.json`, `c4_1_07_10_webhook_inbound_gating.json`, `c4_1_11_webhook_modalities_limits_keywords.json`, `c4_1_12_webhook_burst_enqueue.json`, `c4_1_20_21_delivery_status_webhooks.json`, `c4_1_34_whatsapp_adapter.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; fakes / `httpx.MockTransport` only (zero network) | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots — specifically confirming `C4.1-01`..`04` (GET challenge `200`/`403`/`404`/`405`), `C4.1-05`..`06` (POST `404`/`401` missing/invalid HMAC, malformed & non-dict JSON), `C4.1-07`..`10` (dedup, blocklist, `approved_only`, `global_pause`, inbound timestamps), `C4.1-11` (`sticker`/`reaction` silent ignore, unsupported media `image`/`document`/`video`/`location`, oversized `3001`-char vs `3000`-char text, verbatim `"STOP"`/`"human"`), `C4.1-12` (mixed text+voice `provider_media_id`, `button_reply`, `list_reply`, `nfm_reply` non-empty body & empty-body JSON fallback, burst caps), `C4.1-20`..`21` (delivery status parsing, error details, timestamps, monotonic updates/ignores), `C4.1-34` (adapter), `C4.1-36` (branch-coverage edge cases), and `C4.1-37` (OpenAPI & `structlog` PII hygiene) match verbatim |
| `C4.8-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots. If Postgres `:5433` is unavailable in this environment, report honestly as unrunnable — never as passed |
| `C4.8-03` | `CHG-004#2`, `REQ-MSG-005`, `REQ-MSG-009`, `REQ-MSG-014`–`REQ-MSG-019`, `REQ-MSG-028`, `D-065`, `D-077`, `D-080`, `D-095` | unit / contract | `whatsapp/webhook.py` decomposed; no test files modified; external providers on fakes/`httpx.MockTransport` | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests, `test_4_1a_ingest_gating_unit.py`, `test_4_1a_webhooks_admin_contract.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_2_fix1_unit.py`, `test_4_2_fix1_contract.py`, `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py` AST boundary check, `test_c1_2_fix1_unit.py`, and `test_c1_2_webhooks_and_config_contract.py`) |
| `C4.8-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.8`), `D-095`, `baseline.json` | unit | `_parse_interactive_payload`, `_parse_inbound_message`, and `parse_whatsapp_webhook` decomposed in `webhook.py` | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `_parse_interactive_payload` (`70L -> ≤50`, complexity `12 -> ≤10`), `_parse_inbound_message` (`74L -> ≤50`), and `parse_whatsapp_webhook` (complexity `16 -> ≤10`, length `≤50`) are absent from both `long_function` and `complex` (total `long_function` drops `12 -> 10` vs `baseline.json`'s `20`; total `complex` drops `6 -> 4` vs `baseline.json`'s `10`); `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1` (`WebhookChallengeUnsupportedError`); none of the new/updated helpers trigger `long_function`, `complex`, `big_file`, or `duplicate` |
| `C4.8-05` | `CHG-004` §Design, §Stays the same & §Out of scope #3, `messaging-gateway.md` §3a/§5.1/§5.2/§6.1/§10, `D-007`, `D-065`, `D-077`, `D-095` | unit | `C4.8` edits applied on top of the `C4.2`–`C4.7` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` and `git status --short services/messaging-gateway/src/` | Only `adapters/providers/whatsapp/webhook.py` changes for `C4.8` (all 12 prior modified `src/` files from `C4.2`–`C4.7` remain intact, no other `src/` file touched, no new files or subfolders); `_parse_unix_timestamp` is shared by inbound and delivery status parsing; `_parse_interactive_payload` delegates to `_parse_button_reply`, `_parse_list_reply`, `_parse_nfm_response_json`, `_parse_nfm_reply`; `_parse_inbound_message` delegates to `_extract_voice_media_id`, `_parse_inbound_body_event`; `parse_whatsapp_webhook` delegates to `_iter_webhook_values`, `_parse_value_events`; constant-time HMAC check, `verify_challenge` behaviour, canonical `interactive_reply` shapes, timestamp parsing, error behaviour, and out-of-scope unknown-type drop (`CHG-004` §Out of scope #3) are preserved verbatim |
| `C4.8-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `REQ-MSG-028`, `D-080`, `D-095` | contract | `C4.8` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports` (incl. `allow_indirect_imports` WhatsApp isolation contract from `D-080`), and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md`–`C4.7/report.md` record 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.8` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.8-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.8` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.8-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.8`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` (`test_4_2_fix1_integration.py` hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, `test_4_2_20_daily_pruning_worker_idempotent` without `GATEWAY_WHATSAPP__MODE=fake`) is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.8` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.8`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- All other locked test files (218 total verified via `tests_lock.py check`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-01`..`04`, `C4.1-05`..`06`, `C4.1-07`..`10`, `C4.1-11`, `C4.1-12`, `C4.1-20`..`21`, `C4.1-34`, `C4.1-36`, `C4.1-37` golden contract recordings, `C4.1-33b` golden integration recording, `test_4_1a_ingest_gating_unit.py`, `test_4_1a_webhooks_admin_contract.py`, `test_4_2_fix1_unit.py`, `test_c1_2_webhooks_and_config_contract.py`, and `test_c1_2_provider_isolation_unit.py`) already cover `whatsapp/webhook.py`; after approval, proceed directly to decomposing `_parse_interactive_payload`, `_parse_inbound_message`, and `parse_whatsapp_webhook` (with shared `_parse_unix_timestamp`), then running `C4.8-01`..`C4.8-08`.

---

## Unproven / Deferred Beyond `C4.8`
- `C4.1/cases.md` reports **no remaining unexercised lines/branches** in `adapters/providers/whatsapp/webhook.py` after unit + golden contract coverage (the 26 pre-`C4.1` line/branch entries listed in `CHG-004/change.md` §Unproven were exercised by `C4.1` golden contract recordings). No new behaviour tests are added per `refactor.md` / `D-095`.
- Out-of-scope potential bug #3 in `CHG-004/change.md` (unknown WhatsApp inbound message types dropped before `classify_inbound_modality` fallback) is untouched per `D-095`.
- Remaining structural hotspots (`application/*`, `adapters/db/repositories.py`) are deferred to `C4.9`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md`–`C4.7/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Carried-forward cleanups/risks from `C4.2`–`C4.7` (all outside `C4.8` scope): `ports/repositories.py:228` duplicate `outbox` (`C4.14`); `README.md` `FAKE_MEDIA_BASE_URL` default `"" -> None` and `change.md:103` helper list drift (`C4.15`); optional `bootstrap.py` minor cleanups; `SharedHttpClient` pooling/consistency and `.codebase-kb/` refresh (post-`CHG-004`); optional removal of unreachable `raise RuntimeError` in `download_temp_bytes`; `whatsapp/media.py` / `whatsapp/adapter.py` pre-existing risks (`http_429 -> retryable=False`, narrow `TransportError` catch, injected client timeout/pooling, unescaped `provider_media_id`, empty-2xx logging, `_MIME_EXT_MAP` hoist, URL/Bearer repetition); and `whatsapp/payloads.py` pre-existing risks/cleanups from `C4.7/report.md` (loose `https://` prefix check on `cta_url`, `_validate_interactive` silent fallthrough vs builder defensive `else`, unvalidated `header_text`/`footer_text`/`description`/whitespace fields, optional `_require_nonblank_max_len` / `WHATSAPP_MAX_*` / `_validate_interactive_outbound`).

---

## Human Checks
None for `C4.8` (pure internal decomposition with zero observable behaviour change; human checks run at `C4.15`).
