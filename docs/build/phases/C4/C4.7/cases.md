# Task C4.7 — Cases: Decompose `whatsapp/payloads.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Acceptance test(s) (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard under `Stays the same`)
- **Task scope:** `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` only. Zero new files or subfolders; zero edits to `adapter.py`, `media.py`, `webhook.py`, `fake.py`, `settings.py`, `__init__.py`, test files, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`.
- **Shared working-tree note:** `C4.1`–`C4.6` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 11 unique `src/` files modified across `C4.2`–`C4.6`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). All 24 golden files and all other locked tests remain locked and untouched during `C4.7`.
- **Refactor rule (`test-design/SKILL.md`):** Later tasks in a refactor phase add **no new behaviour tests**. Cases verify that golden recordings match, existing tests pass, the task's `code_health.py --require` target passes, and no locked tests are unlocked.

---

## Approved Decomposition Scope (from `CHG-004/change.md`, `baseline.json` & `D-095`)

*Baseline metrics are from `docs/build/changes/CHG-004/baseline.json` and post-`C4.6` counts from `docs/build/phases/C4/C4.6/report.md` (do not read `whatsapp/payloads.py` while drafting cases; the builder verifies exact lines before editing).*

- **Target file (`code_health.py --require` target in `C4/card.md`):**
  `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py`
  1. `validate_whatsapp_outbound`
     - Baseline: line `24`, length `≤50`, cyclomatic complexity **`12`**
     - Target: length **`≤50`** (design target `~16`), cyclomatic complexity **`≤10`** (design target `≤5`)
     - Approved helpers: `_validate_text_outbound`, `_validate_voice_outbound`, `_validate_image_outbound`
  2. `_validate_interactive`
     - Baseline: line `72`, length **`60`**, cyclomatic complexity **`19`**
     - Target: length **`≤50`** (design target `~14`), cyclomatic complexity **`≤10`** (design target `≤6`)
     - Approved helpers: 4 subtype validators (in-place, flat inside `payloads.py`)
  3. `build_interactive_payload`
     - Baseline: line `166`, length **`93`**, cyclomatic complexity **`11`**
     - Target: length **`≤50`** (design target `~24`), cyclomatic complexity **`≤10`** (design target `≤7`)
     - Approved helpers: 4 subtype builders (in-place, flat inside `payloads.py`)
  - File/other status: `payloads.py` does not appear in `big_file`, `duplicate`, `unused`, `noop`, `stub_class`, or `test_only`.
- **Unchanged public & provider-isolation contract (`00-baseline.md` §4/§5, `01-code-architecture.md` §3, `messaging-gateway.md` §3a, §5.3, §6.5, §10, §13 #14, `D-006`, `D-025`, `D-077`, `D-095`):**
  - `validate_outbound` / `validate_whatsapp_outbound`: enforces WhatsApp limits raising `InvalidGatewayInputError` (`400 Invalid Input` via `ErrorEnvelope`, never truncating and never calling WhatsApp): `text` non-empty and `<= 4096` chars; `voice` `media_id` required and optional `fallback_text <= 4096` chars; `image` `media_id` required and optional `caption <= 1024` chars; `interactive` `buttons` `1..3` items, `list` `1..10` items, `cta_url` valid HTTPS URL, `flow_form` `flow_id` and `flow_cta` required, plus exact title/limit checks (`REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-023`, `REQ-MSG-024`, `REQ-MSG-028`, `D-077`). Malformed shapes remain `422` at the Pydantic boundary.
  - `build_interactive_payload`: produces identical WhatsApp Cloud API JSON structures for all 4 subtypes (`buttons`, `list`, `cta_url`, `flow_form`), including optional header/footer/description/flow token/screen/data fields (`REQ-MSG-024`, `D-077`).
  - Provider isolation: all WhatsApp payload validators, builders, and `"whatsapp"` literals stay strictly inside `adapters/providers/whatsapp/` (`REQ-MSG-028`, `D-077`, `D-080`, `test_c1_2_provider_isolation_unit.py`).
  - Out-of-scope item preserved: defensive unreachable `else` in `payloads.py:240-243` (`CHG-004/change.md` §Out of scope #11) stays untouched / strictly behaviour-preserving per `D-095`.

---

## Test Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C4.7-01` | `CHG-004#1`, `REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-022`, `REQ-MSG-023`, `REQ-MSG-024`, `REQ-MSG-028`, `D-077`, `D-095`, `C4.1` locked golden contract suite (`c4_1_24_outbound_send_happy.json`, `c4_1_25_outbound_validation_limits.json`, `c4_1_26_outbound_gating_and_idempotency.json`, `c4_1_27_28_outbound_media_failures.json`, `c4_1_34_whatsapp_adapter.json`, `c4_1_36_http_clients_and_edges.json`, `c4_1_37_stays_same.json`) | contract | `C4.1`'s 21 locked contract golden files untouched; `RECORD_GOLDEN` unset; `FakeWhatsAppAdapter` / `WhatsAppAdapter` over `httpx.MockTransport` (zero network) | `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` | All 19 golden contract tests pass with zero diff against locked `services/messaging-gateway/tests/contract/golden/*.json` snapshots — specifically confirming `C4.1-24` (happy outbound `text` incl. 4,096 chars, `voice`, `image` w/ 1,024-char caption, and all 4 `interactive` subtypes `buttons` 1..3, `list` 1..10, `cta_url` HTTPS, `flow_form`), `C4.1-25` (unknown channel `404`, `400 Invalid Input` on empty/4,097-char text, 4,097-char `fallback_text`, 1,025-char caption, 4 buttons, 11 list items, non-HTTPS `cta_url`, empty `flow_id`/`flow_cta`, over-limit titles, and `422` malformed DTOs with 0 provider calls), `C4.1-26` (gating/idempotency order after validation), `C4.1-27`/`C4.1-28` (media/fallback), `C4.1-34` (`WhatsAppAdapter.send_interactive` Graph API JSON bodies for all 4 subtypes), `C4.1-36` (edges), and `C4.1-37` (OpenAPI & `structlog` PII hygiene) match verbatim |
| `C4.7-02` | `CHG-004#1`, `D-095`, `C4.1` locked golden integration suite (`C4.1-33`, `C4.1-33b`) | integration | `C4.1`'s 3 locked integration golden files untouched; isolated Postgres `:5433` available; `GATEWAY_WHATSAPP__MODE=fake`; `RECORD_GOLDEN` unset | `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` | Both golden integration tests pass with zero diff against locked snapshots. If Postgres `:5433` is unavailable in this environment, report honestly as unrunnable — never as passed |
| `C4.7-03` | `CHG-004#2`, `REQ-MSG-021`, `REQ-MSG-023`, `REQ-MSG-024`, `REQ-MSG-028`, `D-077`, `D-080`, `D-095` | unit / contract | `whatsapp/payloads.py` decomposed; no test files modified; external providers on fakes/`httpx.MockTransport` | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` | All existing unit and contract tests pass (baseline: `118 passed`, including the 19 golden contract tests, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_2_outbound_admin_contract.py`, `test_4_2_fix1_unit.py`, `test_4_2_fix1_contract.py`, `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py` AST boundary check, and `test_c1_2_fix1_unit.py`) |
| `C4.7-04` | `CHG-004#4`, `C4/card.md` §Tasks (`C4.7`), `D-095`, `baseline.json` | unit | `validate_whatsapp_outbound`, `_validate_interactive`, and `build_interactive_payload` decomposed in `payloads.py` | `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` | Exits `0` and prints `PASSED`; no finding category count or value worsens vs `baseline.json`; `_validate_interactive` (`60L -> ≤50`, complexity `19 -> ≤10`), `build_interactive_payload` (`93L -> ≤50`, complexity `11 -> ≤10`), and `validate_whatsapp_outbound` (complexity `12 -> ≤10`, length `≤50`) are absent from both `long_function` and `complex` (total `long_function` drops `14 -> 12` vs `baseline.json`'s `20`; total `complex` drops `9 -> 6` vs `baseline.json`'s `10`); `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1` (`WebhookChallengeUnsupportedError`); none of the new/updated helpers trigger `long_function`, `complex`, `big_file`, or `duplicate` |
| `C4.7-05` | `CHG-004` §Design, §Stays the same & §Out of scope #11, `messaging-gateway.md` §3a/§5.3/§6.5/§13 #14, `D-077`, `D-095` | unit | `C4.7` edits applied on top of the `C4.2`–`C4.6` working tree | Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` and `git status --short services/messaging-gateway/src/` | Only `adapters/providers/whatsapp/payloads.py` changes for `C4.7` (all 11 prior modified `src/` files from `C4.2`–`C4.6` remain intact, no other `src/` file touched, no new files or subfolders); `validate_whatsapp_outbound` delegates to `_validate_text_outbound`, `_validate_voice_outbound`, `_validate_image_outbound`; `_validate_interactive` delegates to 4 subtype validators; `build_interactive_payload` delegates to 4 subtype builders; all error types/messages (`InvalidGatewayInputError`), limit constants, output JSON keys/structures, and out-of-scope defensive `else` (`CHG-004` §Out of scope #11) are preserved verbatim |
| `C4.7-06` | `CHG-004#2`, `CHG-004#3`, `01-code-architecture.md` (`D-011`, `D-012`), `00-baseline.md` (`D-010`), `REQ-MSG-028`, `D-080`, `D-095` | contract | `C4.7` edits complete; no contract or migration edits | Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (for `make lint` parity), and `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` | `ruff check`, `ruff format --check`, `lint-imports` (incl. `allow_indirect_imports` WhatsApp isolation contract from `D-080`), and `mypy services/messaging-gateway/src` exit `0`; `git diff` is empty on `docs/tech/contracts/` and `services/messaging-gateway/alembic/versions/`. Note: `C4.2/report.md`–`C4.6/report.md` record 9 pre-existing `mypy .` errors in locked `C4.1` files (`_golden_helpers.py`, `test_chg_004_golden_contract.py`); `C4.7` must add **0** new `mypy` errors and must NOT edit those locked files (report `mypy .` / `make lint` honestly if those 9 pre-existing errors remain) |
| `C4.7-07` | `CHG-004` §Locked tests to unlock, `D-095`, `tests_lock.py` | unit | Zero locked tests unlocked in `C4.7` | Run `python3 .agents/scripts/tests_lock.py check` and check `git status --short services/messaging-gateway/tests/` | `tests_lock.py check` exits `0` (`OK: 218 locked test file(s) unchanged`); all 24 `C4.1` golden files and all 3 `C4.2` re-locked unit test files remain untouched; no new test files added |
| `C4.7-08` | `CHG-004#2`, `C4/card.md` §Test strategy, `C4.1/report.md`, `team.md` | integration | Isolated Postgres `:5433` with `GATEWAY_WHATSAPP__MODE=fake` and test-double / matching `INTERNAL_API_KEY` env (no real providers) | `uv run pytest services/messaging-gateway/tests/integration -q` *(optional in `C4.7`; `C4/card.md` mandates full integration at `C4.14` and `C4.15`)* | All runnable integration tests pass. Any test blocked by stopped Postgres `:5433` or the pre-existing env mismatches noted in `C4.1/report.md` (`test_4_2_fix1_integration.py` hitting live `:8007`/`:8004` without matching `INTERNAL_API_KEY`, `test_4_2_20_daily_pruning_worker_idempotent` without `GATEWAY_WHATSAPP__MODE=fake`) is reported honestly as unrunnable/env-blocked — never as passed |

---

## Locked Tests to Unlock
**None.** `C4.7` unlocks zero locked tests and adds zero test files.

Explicitly untouched in `C4.7`:
- All **24 locked golden files** from `C4.1` (21 contract + 3 integration).
- The **3 unit test files** re-locked in `C4.2` (`test_4_1a_ingest_gating_unit.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`).
- All other locked test files (218 total per `C4.6/report.md`).

---

## Step 2 (`approved` → `tests_written`) Note
- Do **not** unlock any locked test or create any new test file.
- Existing locked tests (including `C4.1-24`, `C4.1-25`, `C4.1-26`, `C4.1-27`/`C4.1-28`, `C4.1-34`, `C4.1-36`, `C4.1-37` golden contract recordings, `C4.1-33b` golden integration recording, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_2_outbound_admin_contract.py`, `test_4_2_fix1_unit.py`, and `test_c1_2_provider_isolation_unit.py`) already cover `whatsapp/payloads.py`; after approval, proceed directly to decomposing `validate_whatsapp_outbound`, `_validate_interactive`, and `build_interactive_payload`, then running `C4.7-01`..`C4.7-08`.

---

## Unproven / Deferred Beyond `C4.7`
- Unexercised lines/branches recorded by `C4.1/cases.md`: `adapters/providers/whatsapp/payloads.py:69, 126->exit, 230->232, 232->234` (`97%` branch coverage — defensive unknown `message_type` / unknown interactive type; partial `flow_action_payload` branches). No new behaviour tests are added per `refactor.md` / `D-095`.
- Out-of-scope potential bug #11 in `CHG-004/change.md` (unreachable defensive `else` in `payloads.py:240-243`) is untouched per `D-095`.
- Remaining structural hotspots (`whatsapp/webhook.py`, `application/*`, `adapters/db/repositories.py`) are deferred to `C4.8`–`C4.14`.
- 9 pre-existing `mypy .` errors in `C4.1`'s locked `services/messaging-gateway/tests/contract/_golden_helpers.py` and `test_chg_004_golden_contract.py` (carried forward from `C4.2/report.md`–`C4.6/report.md` to `C4.15` or a separate `C4.1-fix1`).
- Full 21-test Postgres `:5433` integration suite (including env-flag rerun for the 3 failures noted in `C4.1/report.md`) is gated at `C4.14` and `C4.15` per `docs/build/phases/C4/card.md`.
- Carried-forward cleanups/risks from `C4.2/report.md`–`C4.6/report.md` (all outside `C4.7` scope): `ports/repositories.py:228` duplicate `outbox` (`C4.14`), `README.md` `FAKE_MEDIA_BASE_URL` default `"" -> None` and `change.md:103` helper list drift (`C4.15`), optional `bootstrap.py` minor cleanups, `SharedHttpClient` pooling/consistency and `.codebase-kb/` refresh (post-`CHG-004`), optional removal of unreachable `raise RuntimeError` in `download_temp_bytes`, and `whatsapp/media.py` / `whatsapp/adapter.py` pre-existing risks (`http_429 -> retryable=False`, narrow `TransportError` catch, injected client timeout/pooling, unescaped `provider_media_id`, empty-2xx logging, `_MIME_EXT_MAP` hoist, URL/Bearer repetition).

---

## Human Checks
None for `C4.7` (pure internal decomposition with zero observable behaviour change; human checks run at `C4.15`).
