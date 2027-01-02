# Task C4.6 — Cases: Decompose `whatsapp/media.py` & `whatsapp/adapter.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py` and `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py` only. Zero new files or subfolders; zero edits to `payloads.py`, `webhook.py`, `fake.py`, `settings.py`, `__init__.py`, test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1`–`C4.5` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 9 unique `src/` files modified across `C4.2`–`C4.5`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.6`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` targets pass, and no locked tests are unlocked.

---

## Approved Decomposition Scope (from `CHG-004/change.md`, `baseline.json` & `D-095`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` (do not read `whatsapp/media.py` or `whatsapp/adapter.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target functions (`code_health.py --require` targets in `C4/card.md`):**
  1. `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py::resolve_whatsapp_media_download`
     - Baseline: line `30`, length **`73`** lines, cyclomatic complexity `≤10`
     - Target: length **`≤50`** lines (design target `~35`), cyclomatic complexity **`≤10`**
  2. `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py::WhatsAppAdapter._post_message_payload`
     - Baseline: line `117`, length **`53`** lines, cyclomatic complexity `≤10`
     - Target: length **`≤50`** lines (design target `~30`), cyclomatic complexity **`≤10`**
  - File/other status: neither `whatsapp/media.py` nor `whatsapp/adapter.py` appears in `big_file`, `complex`, `duplicate`, `unused`, `noop`, `stub_class`, or `test_only`.
- **Approved helpers (in-place inside `adapters/providers/whatsapp/`, no new files or subfolders):**
  - `media.py`: extract `_parse_media_resolve_response`.
  - `adapter.py`: extract `_messages_request_target` (shared with `mark_read_and_typing`) and `_parse_send_success_response`.
- **Unchanged public & provider-isolation contract (`00-baseline.md` §4/§5, `01-code-architecture.md` §3, `messaging-gateway.md` §3a, §6.1, §6.5, §9, §10, §12, `D-014`, `D-077`, `D-080`, `D-081`, `D-095`):**
  - `resolve_media_download(provider_media_id) -> MediaResolveResult`: returns structured `{ok, retryable, error_code, source}` (`404` non-retryable, `429`/`500`/timeout retryable, invalid JSON / missing URL handled cleanly); catches `httpx.HTTPError` and never raises uncaught HTTP/parse exceptions (`REQ-MSG-028`, `D-077`, `D-081`).
  - Outbound `send_text` / `send_voice` / `send_image` / `send_interactive`: Graph API URL/method/headers/JSON payload unchanged; `GATEWAY_WHATSAPP__TIMEOUT_SEC` (`9.0s` default) respected; upload failures remain retryable; definite 4xx/5xx map to `Failed`; timeout/transport drop after send maps to `Uncertain` with **0 retries** (`REQ-MSG-025`, `D-014`, `D-077`, `D-081`).
  - `mark_read_and_typing(channel_user_id, provider_message_id) -> None`: best-effort; catches `httpx.HTTPError` and logs failure (`REQ-MSG-007`, `D-077`, `D-081`). Do **not** alter `ShowActivityUseCase` reporting `{"sent": True}` on swallowed adapter error (`CHG-004/change.md` §Out of scope #7, `D-095`).
  - Ephemeral media & PII hygiene: internal temp links never passed to WhatsApp; media bytes discarded after upload; zero raw message text or access tokens logged (`REQ-MSG-022`, `REQ-MSG-023`, `F-023`, `messaging-gateway.md` §10).
  - Provider isolation: all WhatsApp-specific helpers and `"whatsapp"` literals stay strictly inside `adapters/providers/whatsapp/` (`REQ-MSG-028`, `D-077`, `test_c1_2_provider_isolation_unit.py`).

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.6-01` | `CHG-004#1`, `REQ-MSG-007`, `REQ-MSG-015`, `REQ-MSG-022`, `REQ-MSG-023`, `REQ-MSG-025`, `REQ-MSG-028`, `D-014`, `D-077`, `D-081`, `D-095`, `C4.1` locked golden contract suite (`c4_1_13_14_voice_media_relay.json`, `c4_1_24_outbound_send_happy.json`, `c4_1_27_28_outbound_media_failures.json`, `c4_1_29_31_health_reachability_typing.json`, `c4_1_34_whatsapp_adapter.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; `WhatsAppAdapter` backed by `httpx.MockTransport` (zero network) | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots — specifically confirming `C4.1-34` (`resolve_media_download` `200` ok, `404` non-retryable, `429`/`500`/timeout retryable, invalid JSON/missing URL; `send_text`, `send_voice`, `send_image`, 4 `send_interactive` subtypes, upload errors, send `4xx`/timeout; `mark_read_and_typing` `200` ok and `500`/transport error swallowed), `C4.1-13`/`C4.1-14` (voice media relay), `C4.1-24`/`C4.1-27`/`C4.1-28` (outbound send & failure/fallback/`Uncertain`), `C4.1-31` (typing), `C4.1-36` (edges), and `C4.1-37` (OpenAPI & `structlog` PII hygiene) match verbatim |
| `C4.6-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots. If Postgres `:5433` is unavailable in this environment, report honestly as unrunnable — never as passed |
| `C4.6-03` | `CHG-004#2`, `REQ-MSG-028`, `D-077`, `D-080`, `D-081`, `D-095` | unit / contract | `whatsapp/media.py` and `whatsapp/adapter.py` decomposed; no test files modified; external providers on fakes/`httpx.MockTransport` | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests, `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py` AST boundary check, `test_c1_2_fix1_unit.py`, `test_c1_2_webhooks_and_config_contract.py`, and `test_fake_whatsapp_media_url.py`) |
| `C4.6-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.6`), `D-095`, `baseline.json` | unit | `resolve_whatsapp_media_download` and `WhatsAppAdapter._post_message_payload` decomposed | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py::resolve_whatsapp_media_download --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py::WhatsAppAdapter._post_message_payload` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `resolve_whatsapp_media_download` (`73 → ≤50`) and `WhatsAppAdapter._post_message_payload` (`53 → ≤50`) are absent from `long_function` (total `long_function` drops `16 → 14` vs `baseline.json`'s `20`); `complex` stays `9` (vs baseline `10`), `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `test_only` stays `1` (`WebhookChallengeUnsupportedError`); none of the new/updated helpers trigger `long_function`, `complex`, `big_file`, or `duplicate` |
| `C4.6-05` | `CHG-004` §Design, §Stays the same & §Out of scope #7, `messaging-gateway.md` §3a/§6.1/§6.5/§9/§10, `D-014`, `D-077`, `D-081`, `D-095` | unit | `C4.6` edits applied on top of the `C4.2`–`C4.5` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/` and `git status --short services/messaging-gateway/src/` | Only `adapters/providers/whatsapp/media.py` and `adapters/providers/whatsapp/adapter.py` change for `C4.6` (earlier edits from `C4.2`–`C4.5` remain intact, no other `src/` file touched, no new files or subfolders); `media.py` extracts `_parse_media_resolve_response`; `adapter.py` extracts `_messages_request_target` (shared by `_post_message_payload` and `mark_read_and_typing`) and `_parse_send_success_response`; `httpx.HTTPError` handling (`D-081`), `MediaResolveResult` structure, send-timeout `Uncertain`/0-retry behaviour, `mark_read_and_typing` best-effort swallowing (and `ShowActivityUseCase` untouched), zero temp-link exposure, and zero raw body/token logging are preserved |
| `C4.6-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `REQ-MSG-028`, `D-080`, `D-095` | contract | `C4.6` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports` (incl. `allow_indirect_imports` WhatsApp isolation contract from `D-080`), and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md`–`C4.5/report.md` record 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.6` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.6-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.6` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.6-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.6`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` (`test_4_2_fix1_integration.py` hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, `test_4_2_20_daily_pruning_worker_idempotent` without `GATEWAY_WHATSAPP__MODE=fake`) is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.6` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.6`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- All other locked test files (218 total per `C4.5/report.md`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-34`, `C4.1-13`/`C4.1-14`, `C4.1-24`, `C4.1-27`/`C4.1-28`, `C4.1-31`, `C4.1-36`, `C4.1-37` golden contract recordings, `C4.1-33b` golden integration recording, `test_c1_2_provider_isolation_unit.py`, and `test_c1_2_fix1_unit.py`) already cover `whatsapp/media.py` and `whatsapp/adapter.py`; after approval, proceed directly to decomposing `resolve_whatsapp_media_download` and `WhatsAppAdapter._post_message_payload`, then running `C4.6-01`..`C4.6-08`.

---

## Unproven / Deferred Beyond `C4.6`
- Unexercised lines/branches recorded by `C4.1/cases.md`: `adapters/providers/whatsapp/adapter.py:103, 153->161` (`owns_client` real client close; non-list `messages` on `2xx`). No new behaviour tests are added per `refactor.md` / `D-095`.
- Remaining structural hotspots (`whatsapp/payloads.py`, `whatsapp/webhook.py`, `application/*`, `adapters/db/repositories.py`) are deferred to `C4.7`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md`–`C4.5/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Deferred cleanups/docs from `C4.2/report.md`–`C4.5/report.md`: `ports/repositories.py:228` duplicate `outbox` (`C4.14`), `README.md` `FAKE_MEDIA_BASE_URL` default `"" -> None` and `change.md:103` helper list drift (`C4.15`), optional `bootstrap.py` minor cleanups (`C4.15` / follow-up), `SharedHttpClient` pooling/consistency and `.codebase-kb/` refresh (post-`CHG-004`), and optional removal of unreachable `raise RuntimeError` in `download_temp_bytes`.
- Pre-existing out-of-scope potential bugs listed in `docs/build/changes/CHG-004/change.md` §Out of scope (notably #7: `ShowActivityUseCase` reports `{"sent": True}` even when WhatsApp adapter swallows errors) are untouched per `D-095`.

---

## Human Checks
None for `C4.6` (pure internal decomposition with zero observable behaviour change; human checks run at `C4.15`).
