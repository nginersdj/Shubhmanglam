# Task C4.5 — Cases: Consolidate HTTP Helpers & Decompose `adapters/clients/`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/adapters/clients/` only (`_http.py`, `media_storage_client.py`, `voice_speech_client.py`, `brain_client.py`). Zero new files or subfolders; zero changes to test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1`–`C4.4` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 6 unique `src/` files modified across `C4.2`–`C4.4`: `adapters/clients/media_storage_client.py`, `adapters/db/repositories.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.5`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` targets pass, and no locked tests are unlocked.

---

## Approved Consolidation & Decomposition Scope (from `CHG-004/change.md`, `D-095` & `C4.2/report.md`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` (do not read `adapters/clients/*.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target functions (`code_health.py --require` targets in `C4/card.md`):**
  1. `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py::HttpMediaStorageClient.store_media_from_url`
     - Baseline: line `36`, length **`53`** lines, cyclomatic complexity `≤10`
     - Target: length **`≤50`** lines (design target `~30`), cyclomatic complexity **`≤10`**
  2. `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py::HttpMediaStorageClient.download_temp_bytes`
     - Baseline: line `135`, length **`57`** lines, cyclomatic complexity `≤10`
     - Target: length **`≤50`** lines (design target `~26`), cyclomatic complexity **`≤10`**
  3. `services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py::HttpVoiceSpeechClient.transcribe`
     - Baseline: line `32`, length **`58`** lines, cyclomatic complexity `≤10`
     - Target: length **`≤50`** lines (design target `~35`), cyclomatic complexity **`≤10`**
  - File/other status: none of `adapters/clients/*.py` appear in `big_file`, `complex`, `duplicate`, `unused`, `noop`, `stub_class`, or `test_only`.
- **Approved helpers (in-place inside `adapters/clients/`, no new files or subfolders):**
  - `_http.py`: add `build_internal_headers` and `post_api_envelope` (shared across `media_storage_client.py`, `voice_speech_client.py`, and `brain_client.py`).
  - `media_storage_client.py`: extract `_download_attempt`; keep the unreachable trailing `return` (baseline lines `187–191`) deleted from `C4.2`.
  - **Deferred `C4.2` quality-review cleanup (`C4.2/report.md`):** restore a bounded 2-attempt loop and drop dead initial `last_error = "download_failed"` in `media_storage_client.py`.
- **Unchanged public & cross-service contract (`00-baseline.md` §4, `01-code-architecture.md` §3, `messaging-gateway.md` §3a, §6.1, §6.4, §6.5, §9, §10, `D-006`, `D-007`, `D-013`, `D-014`, `D-065`, `D-077`, `D-095`):**
  - Internal headers propagated on internal HTTP calls: `X-Trace-Id`, `X-Turn-Id` (when turn-scoped), `X-Idempotency-Key` (mandatory on mutations), `X-Caller-Service`, `X-Internal-Api-Key` (including on `download_temp_bytes` per `D-065`).
  - `media-storage` client: inbound `store_media_from_url` (`POST /v1/media`, `category="user_voice_notes"`, `35s` timeout, 0 gateway retries, preserves caller's `X-Idempotency-Key` `{channel}-voice:{item.provider_message_id}` recorded in `C4.1-13`); outbound `get_temp_link` catches network errors and returns `Storage Unavailable` (baseline note in `C4.1-27(a)`); `download_temp_bytes` uses `3s` timeout per attempt, 1 retry = 2 bounded attempts total (`6s` max), and never exposes temp links to providers/end users (`REQ-MSG-022`, `REQ-MSG-023`, `F-023`).
  - `voice-speech` client: `transcribe` (`POST /v1/stt`, `audio_media_id`, `turn_id`, `part_index`, `190s` timeout, 0 gateway retries per `D-013`/`D-014`).
  - `conversation-brain` client: `deliver_turn` (`/v1/turns`) and `deliver_status` (`/v1/callbacks/delivery-status`), verbatim `payload_json`, `10s` timeout (`callback_outbox` owns retries per `D-014`/`D-015`).
  - Layer & provider isolation: `adapters/clients/` implements `ports/clients.py` using `httpx`, contains no cross-entity business orchestration, and contains zero `"whatsapp"` literals or imports (`D-077`, `REQ-MSG-028`).

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.5-01` | `CHG-004#1`, `D-065`, `D-095`, `REQ-MSG-015`, `REQ-MSG-016`, `REQ-MSG-022`, `REQ-MSG-023`, `C4.1` locked golden contract suite (`C4.1-13`, `C4.1-14`, `C4.1-16`, `C4.1-18`, `C4.1-22`, `C4.1-23`, `C4.1-27`, `C4.1-37`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; external providers on fakes/`httpx.MockTransport` | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots — specifically confirming `C4.1-13`/`C4.1-14` (`store_media_from_url` args/idempotency key/errors), `C4.1-16`/`C4.1-18` (`transcribe` parallel calls/error statuses/alerts), `C4.1-22`/`C4.1-23` (`brain_client` paths, verbatim `payload_json`, correlation headers, `2xx`/`4xx`/`429`/`5xx`/transport errors), `C4.1-27` (`get_temp_link` catching network error as `Storage Unavailable`, `download_temp_bytes` 2-attempt retry on transient failure and failure after both attempts), and `C4.1-37` (`structlog` PII hygiene) match verbatim |
| `C4.5-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots. If Postgres `:5433` is unavailable in this environment, report honestly as unrunnable — never as passed |
| `C4.5-03` | `CHG-004#2`, `D-006`, `D-007`, `D-013`, `D-014`, `D-065`, `D-077`, `D-095`, `REQ-MSG-028` | unit / contract | `adapters/clients/` helpers consolidated and methods decomposed; no test files modified; external providers on fakes/`httpx.MockTransport` | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests, existing `adapters/clients/` mock-transport tests covering internal auth headers/`D-065`/timeouts/retries, and `test_c1_2_provider_isolation_unit.py` AST boundary check) |
| `C4.5-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.5`), `D-095`, `baseline.json` | unit | `media_storage_client.py` and `voice_speech_client.py` decomposed and `_http.py` helpers consolidated | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py --require services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `store_media_from_url` (`53 → ≤50`), `download_temp_bytes` (`57 → ≤50`), and `transcribe` (`58 → ≤50`) are all absent from `long_function` (total `long_function` drops `19 → 16` vs `baseline.json`'s `20`); `complex` stays `9` (vs baseline `10`); none of the new/updated functions in `_http.py`, `media_storage_client.py`, `voice_speech_client.py`, or `brain_client.py` trigger `long_function`, `complex`, `big_file`, or `duplicate`; `unused` stays `0` and `test_only` stays `1` (`WebhookChallengeUnsupportedError`) |
| `C4.5-05` | `CHG-004` §Design & §Stays the same, `C4.2/report.md` (deferred cleanup), `00-baseline.md` §4 (`D-006`, `D-007`), `01-code-architecture.md` §3 (`D-011`, `D-012`), `messaging-gateway.md` §6.1/§6.4/§6.5/§9/§10, `D-065`, `D-077`, `D-095` | unit | `C4.5` edits applied on top of the `C4.2`–`C4.4` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/clients/` and `git status --short services/messaging-gateway/src/` | Only files under `adapters/clients/` (`_http.py`, `media_storage_client.py`, `voice_speech_client.py`, `brain_client.py`) change for `C4.5` (earlier edits from `C4.2`–`C4.4` remain intact, no other `src/` file touched, no new files or subfolders); `_http.py` exposes `build_internal_headers` and `post_api_envelope` reused across the clients; `media_storage_client.py` extracts `_download_attempt`, restores a bounded 2-attempt loop, drops dead initial `last_error = "download_failed"`, and keeps the unreachable trailing `return` deleted; timeouts/retry counts (`media-storage` `35s`/0 inbound retries, `3s`/1 outbound retry; `voice-speech` `190s`/0 retries; `brain` `10s`/outbox retries), `D-065` internal auth headers on `download_temp_bytes`, and `get_temp_link` network-error → `Storage Unavailable` handling are preserved; zero `"whatsapp"` literals or imports and zero raw body/token logging |
| `C4.5-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `REQ-MSG-028`, `D-095` | contract | `C4.5` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports` (incl. `allow_indirect_imports` WhatsApp isolation contract from `D-080`), and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md`–`C4.4/report.md` record 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.5` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.5-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.5` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.5-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.5`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` (`test_4_2_fix1_integration.py` hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, `test_4_2_20_daily_pruning_worker_idempotent` without `GATEWAY_WHATSAPP__MODE=fake`) is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.5` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.5`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- All other locked test files (218 total per `C4.4/report.md`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-13`, `C4.1-14`, `C4.1-16`, `C4.1-18`, `C4.1-22`, `C4.1-23`, `C4.1-27`, `C4.1-37` golden contract recordings, `C4.1-33b` golden integration recording, and `test_c1_2_provider_isolation_unit.py`) already cover `adapters/clients/`; after approval, proceed directly to consolidating `_http.py` and decomposing `media_storage_client.py` / `voice_speech_client.py` / `brain_client.py`, then running `C4.5-01`..`C4.5-08`.

---

## Unproven / Deferred Beyond `C4.5`
- `adapters/clients/media_storage_client.py:150->184, 187` (loop-exit / unreachable trailing return from `C4.1/cases.md` §Unproven) is resolved structurally by `C4.2` + `C4.5`'s bounded 2-attempt loop cleanup (`C4.5-05`); no new behaviour tests are added per `refactor.md` / `D-095`.
- Remaining structural hotspots (`whatsapp/*`, `application/*`, `adapters/db/repositories.py`) are deferred to `C4.6`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md`–`C4.4/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Deferred cleanups/docs from `C4.2/report.md`–`C4.4/report.md`: `ports/repositories.py:228` duplicate `outbox` (`C4.14`), `README.md` `FAKE_MEDIA_BASE_URL` default `"" -> None` and `change.md:103` helper list drift (`C4.15`), optional `bootstrap.py` minor cleanups (`C4.15` / follow-up), and `.codebase-kb/` refresh (post-`CHG-004`).
- Pre-existing out-of-scope potential bugs listed in `docs/build/changes/CHG-004/change.md` §Out of scope (incl. magic `timeout=3.0` constants and temp-link alerting asymmetry) are untouched per `D-095`.

---

## Human Checks
None for `C4.5` (pure internal helper consolidation and decomposition with zero observable behaviour change; human checks run at `C4.15`).
