# Task C4.9 — Cases: Decompose `application/dispatch_outbox_use_case.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py` only. Zero new files or subfolders; zero edits to any other `src/` file, test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1`–`C4.8` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 13 unique `src/` files modified across `C4.2`–`C4.8`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `adapters/providers/whatsapp/webhook.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.9`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` target passes, and no locked tests are unlocked.

---

## Approved Decomposition Scope (from `CHG-004/change.md`, `baseline.json` & `D-095`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` and post-`C4.8` counts from `docs/build/phases/C4/C4.8/report.md` (do not read `application/dispatch_outbox_use_case.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target (`code_health.py --require` target in `C4/card.md`):**
  `services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py::DispatchOutboxUseCase.execute_once`
  - Baseline: line `42`, length **`98`**, cyclomatic complexity `≤10` (absent from `complex`)
  - Target: length **`≤50`** (design target `~26`), cyclomatic complexity **`≤10`**
  - Approved helpers (in-place, flat inside `application/dispatch_outbox_use_case.py`):
    - `_settle_event`
    - `_record_delivery_outcome`
  - File/other status: `dispatch_outbox_use_case.py` does not appear in `big_file`, `complex`, `duplicate`, `unused`, `noop`, `stub_class`, or `test_only`.
- **Unchanged public contract & layer boundaries (`00-baseline.md` §4/§6/§7, `01-code-architecture.md` §3, `02-orchestration.md` §4/§6, `messaging-gateway.md` §3a, §3b, §4.10, §6.4, §7.3, §8, §9, §10, §11, `D-006`, `D-009`, `D-011`, `D-012`, `D-014`, `D-015`, `D-095`):**
  - `DispatchOutboxUseCase.execute_once()` claims due `callback_outbox` rows (`status = 'pending' AND run_at <= now() FOR UPDATE SKIP LOCKED`), POSTs `payload_json` verbatim to `conversation-brain` (`target_path` `/v1/turns` or `/v1/callbacks/delivery-status`, `10s` timeout) with `X-Trace-Id`, `X-Turn-Id`, `X-Idempotency-Key = event_id`, `X-Internal-Api-Key`, `X-Caller-Service = messaging-gateway`.
  - Outcome rules (`REQ-MSG-004`, `REQ-MSG-009`, `messaging-gateway.md` §6.4, §7.3, §9, `D-015`):
    - `2xx`: mark `status = 'delivered'`.
    - Permanent `4xx` (except `429`): mark `status = 'dead_letter'` immediately and emit `AlertSink` (`severity="critical"`, `category="brain_callback_dead_letter"`).
    - `429`/`5xx`/timeout/network error: increment `attempts`; if `attempts >= 10`, mark `status = 'dead_letter'` and emit `AlertSink` (`severity="critical"`, `category="brain_callback_dead_letter"`); else schedule exponential backoff (`2s, 4s, 8s, ..., max 60s`).
  - `DispatchOutboxUseCase.execute()` alias **stays intact** per `D-095` (zero integration test unlocks; covered by `C4.1-23` and `C4.1-33b`).
  - Out-of-scope item preserved per `D-095`: unguarded `AlertSink` calls (without `try/except`) in `dispatch_outbox_use_case.py` (`CHG-004/change.md` §Out of scope #4) stay untouched / strictly behaviour-preserving.
  - Architecture & PII hygiene: `application/` must not import `fastapi`, SQLAlchemy ORM models, or `httpx` directly (`01-code-architecture.md` §3, `D-011`, `lint-imports`); structured logs must not leak message bodies or internal API secrets (`messaging-gateway.md` §10).

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.9-01` | `CHG-004#1`, `REQ-MSG-004`, `REQ-MSG-009`, `messaging-gateway.md` §6.4/§7.3/§9/§10, `D-015`, `D-095`, `C4.1` locked golden contract suite (`c4_1_22_23_outbox_dispatch.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; fakes / `httpx.MockTransport` only (zero network) | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots — specifically confirming `C4.1-22` (`execute_once`: `200` delivered, `500`/`429`/transport exception retry backoff deltas, permanent `400`/`404` immediate dead-letter + critical `brain_callback_dead_letter` alert, `attempts == 9` reaching `max_attempts=10` dead-letter + critical alert, verbatim `payload_json` & correlation headers), `C4.1-23` (`.execute()` alias parity), `C4.1-36` (branch edge cases), and `C4.1-37` (OpenAPI & `structlog` PII hygiene) match verbatim |
| `C4.9-02` | `CHG-004#1`, `REQ-MSG-004`, `REQ-MSG-009`, `D-015`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`: `c4_1_33b_db_round_trip.json`, `c4_1_33_prune_records.json`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots — specifically confirming `C4.1-33b`'s Postgres DB round-trip calling `DispatchOutboxUseCase.execute()` alias, outbox state transitions, and `/v1/admin/metrics` gauges match verbatim. If Postgres `:5433` is unavailable in this environment, report honestly as unrunnable — never as passed |
| `C4.9-03` | `CHG-004#2`, `REQ-MSG-004`, `REQ-MSG-009`, `D-015`, `D-095` | unit / contract | `application/dispatch_outbox_use_case.py` decomposed; no test files modified; external providers on fakes/`httpx.MockTransport` | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_1b_clients_signals_contract.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_2_fix1_unit.py`, `test_4_2_fix1_contract.py`, `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py`, `test_c1_2_fix1_unit.py`, `test_c1_2_webhooks_and_config_contract.py`, `test_4_1a_ingest_gating_unit.py`, `test_4_1a_webhooks_admin_contract.py`, `test_4_2_outbound_admin_contract.py`, and `test_fake_whatsapp_media_url.py`) |
| `C4.9-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.9`), `D-095`, `baseline.json` | unit | `DispatchOutboxUseCase.execute_once` decomposed in `application/dispatch_outbox_use_case.py` | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py::DispatchOutboxUseCase.execute_once` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `DispatchOutboxUseCase.execute_once` (`98L -> ≤50`, complexity `≤10`) is absent from `long_function` and `complex` (total `long_function` drops `10 -> 9` vs `baseline.json`'s `20`; total `complex` stays `4` vs `baseline.json`'s `10`); `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1` (`WebhookChallengeUnsupportedError`); neither `_settle_event` nor `_record_delivery_outcome` triggers `long_function`, `complex`, `big_file`, or `duplicate` |
| `C4.9-05` | `CHG-004` §Design, §Stays the same & §Out of scope #4, `01-code-architecture.md` §3, `messaging-gateway.md` §3a/§6.4/§10, `D-011`, `D-015`, `D-095` | unit | `C4.9` edits applied on top of the `C4.2`–`C4.8` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/application/dispatch_outbox_use_case.py` and `git status --short services/messaging-gateway/src/` | Only `application/dispatch_outbox_use_case.py` changes for `C4.9` (all 13 prior modified `src/` files from `C4.2`–`C4.8` remain intact, no other `src/` file touched, no new files or subfolders); `execute_once` delegates to extracted flat helpers `_settle_event` and `_record_delivery_outcome`; `DispatchOutboxUseCase.execute()` alias stays intact; alert-sink calls remain unguarded (no new `try/except`, `CHG-004` §Out of scope #4); backoff schedule, `max_attempts=10`, permanent `4xx` vs `429`/`5xx`/exception semantics, and header propagation are preserved verbatim; zero `fastapi`/ORM/`httpx` imports added; zero raw payload or secret logging added |
| `C4.9-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `D-080`, `D-095` | contract | `C4.9` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports` (incl. layer-direction and WhatsApp isolation contracts), and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md`–`C4.8/report.md` record 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.9` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.9-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.9` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.9-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.9`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass (including `test_4_2_outbound_receipts_pruning_integration.py` covering `DispatchOutboxUseCase.execute()`). Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` (`test_4_2_fix1_integration.py` hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, `test_4_2_20_daily_pruning_worker_idempotent` without `GATEWAY_WHATSAPP__MODE=fake`) is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.9` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.9`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- `services/messaging-gateway/tests/integration/test_4_2_outbound_receipts_pruning_integration.py` (line 940 keeps calling `DispatchOutboxUseCase.execute()` per `D-095`).
- All other locked test files (218 total verified via `tests_lock.py check`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-22`, `C4.1-23`, `C4.1-36`, `C4.1-37` golden contract recordings, `C4.1-33b` golden integration recording, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_1b_clients_signals_contract.py`, `test_4_2_outbound_reachability_receipts_unit.py`, and `test_4_2_outbound_receipts_pruning_integration.py`) already cover `DispatchOutboxUseCase`; after approval, proceed directly to decomposing `DispatchOutboxUseCase.execute_once` into `_settle_event` and `_record_delivery_outcome` (keeping `.execute()` untouched), then running `C4.9-01`..`C4.9-08`.

---

## Unproven / Deferred Beyond `C4.9`
- **Unexercised branch in `dispatch_outbox_use_case.py` (carried from `C4.1/cases.md`):** `application/dispatch_outbox_use_case.py:108->53` (dead-letter path with `alert_sink=None`) remains unexercised by unit + golden contract coverage. No new behaviour test is added in `C4.9` per `refactor.md` / `D-095`.
- Out-of-scope potential bug #4 in `CHG-004/change.md` (alert-sink call without `try/except` in `dispatch_outbox_use_case.py`, `fetch_voice_media_use_case.py`, and `flush_burst_use_case.py`) is untouched per `D-095`.
- Remaining structural hotspots (`fetch_voice_media_use_case.py`, `flush_burst_use_case.py`, `ingest_webhook_use_case.py`, `send_message_use_case.py`, `adapters/db/repositories.py`) are deferred to `C4.10`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md`–`C4.8/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Carried-forward cleanups/risks from `C4.2`–`C4.8` (all outside `C4.9` scope): `ports/repositories.py:228` duplicate `outbox` (`C4.14`); `README.md` (`FAKE_MEDIA_BASE_URL` default `"" -> None`, lines 61/104) and `change.md:103` helper list drift (`C4.15`); optional `bootstrap.py` minor cleanups; `SharedHttpClient` pooling/consistency and `.codebase-kb/` refresh (post-`CHG-004`); optional removal of unreachable `raise RuntimeError` in `download_temp_bytes`; `whatsapp/media.py`, `whatsapp/adapter.py`, `whatsapp/payloads.py`, and `whatsapp/webhook.py` pre-existing risks/cleanups recorded in `C4.6/report.md`–`C4.8/report.md`.

---

## Human Checks
None for `C4.9` (pure internal decomposition with zero observable behaviour change; human checks run at `C4.15`).
