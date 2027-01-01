# Phase C3 Verification Report

**Verdict:** NEEDS FIXES

Re-verified at `HEAD = 32bfddc` (`C3.4 fix1 applied`; uncommitted `docs/build/state.json` marks `C3.4-fix1` `done`).

### Previous `docs/build/phases/C3/verify.md` Gap Closure
- **CLOSED (MEDIUM) — Confirm-with-worry teaser dead end (`process_turn_use_case.py:1522-1535`, `birth.json`):** `C3.4-fix1-01` and `C3.4-fix1-02` PASS. Detailed/hurried saved worry triggers `_maybe_trigger_goal_guided_reading()` (`initial_overview`) on confirm; short non-hurried worry uses updated `?`-terminated `birth.guided_confirm.confirmed_with_worry`. *(New LOW edge case noted below when `topic` is set with empty `worry`.)*
- **CLOSED (MEDIUM) — Over-broad `_HURRIED_MARKERS` & legacy leak (`probing_rules.py:18-44,178-194`):** `C3.4-fix1-03`, `04`, `05` PASS. Polite `"bataiye"`/`"bata do"` removed from `_LEGACY_HURRIED_MARKERS`; `"bata bhi do"` isolated to `_GOAL_GUIDED_HURRIED_RE` with `\b` boundaries; legacy `is_hurried_or_detailed()` uses `_LEGACY_HURRIED_MARKERS` only.
- **CLOSED (MEDIUM) — `state.probing_state_json` duplicate merge on fallback (`process_turn_use_case.py:1598-1719`):** `C3.4-fix1-06` PASS. `_maybe_trigger_goal_guided_reading()` returns `(None, gg_probe.updated_state)` without mutating state; `state.probing_state_json` commits only when reading triggers or `gg_outcome.status != "fallback"`.
- **CLOSED (LOW) — `compute_must_ask_for` vs `compute_missing_slots` (`goal_guided_flow.py:272-275`):** `C3.4-fix1-07` PASS.
- **CLOSED (LOW) — Stale `resolved_state` on birthplace edit (`process_turn_use_case.py:263`):** `C3.4-fix1-08` PASS.
- **CLOSED (LOW) — `effective_require_cta`, Devanagari/English teaser phrases, bare `tap`/`confirm`, `confirm_birth_details` assertion (`goal_guided_responder.py:394-412`, `persona_guardrails.py:43-59`, `process_turn_use_case.py:1699-1715`):** `C3.4-fix1-09` and `C3.4-fix1-10` PASS. *(Note minor tension on `process_turn_use_case.py:1566` `require_cta=True` below.)*
- **CLOSED (LOW) — `gates.consent.prompt` copy drift (`gates.json:58`):** `C3.4-fix1-11` PASS.
- **RESOLVED BY `D-086` — `mycommands.txt` / `.gitignore`:** Accepted (`mycommands.txt` stays ignored in `.gitignore`).
- **NOT CLOSED (`D-086` item 3) — Broad `except Exception` in `BirthCollectionService.confirm_profile()` (`birth_collection_service.py:639`):** Still `except Exception as exc:`; `birth_collection_service.py` was not touched in `32bfddc`.
- **NOT CLOSED (Env) — Postgres 18 integration tests, `astrology-kundli` DB tests, clean stack/migrations, and host/live checks:** Still unrun (Postgres `127.0.0.1:5433` no response, `/var/run/docker.sock` absent).

### Requirement / AT Trace
| Requirement / AT | Test | Result |
|---|---|---|
| `CHG-003#1` / `REQ-CONV-033` / `conversation-brain#32` (interactive Hinglish consent buttons, all flows; clean copy) | `test_c3_1_01`, `02`, `12`, `14`, `test_c3_1_03`/`04` (`--noconftest`), `test_c3_4_fix1_11` | PASS (unit/contract/InMemory integration; live WhatsApp `C3.1-16` previously marked PASS by user in `C3.1/report.md`) |
| `CHG-003#2` / `REQ-CONV-033` / `conversation-brain#32` (JSON button load-time validation) | `test_c3_1_05`..`11`, `13`, `15`, `test_copy_catalog_unit.py` | PASS |
| `CHG-003#3` / `REQ-CONV-034` / `conversation-brain#33` (`goal_guided` read-back Name/DOB/AM-PM/Place + both buttons, `readback_count=1`) | `test_c3_2_01`..`04`, `test_c3_4_fix1_08` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS; PG `test_c3_2_13` NOT RUN (sandbox PG unreachable) |
| `CHG-003#4` / `REQ-CONV-034` / `conversation-brain#33` (`PENDING_CONFIRM` confirm same-turn `CONFIRMED -> PROBING` & confirm-with-worry) | `test_c3_2_05`..`07`, `11`, `test_c3_4_fix1_01`, `02` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS (minor `topic`-only/`worry`-empty edge case noted below; `D-086` narrow-except not restored in `confirm_profile()`); PG `test_c3_2_13` NOT RUN |
| `CHG-003#5` / `REQ-CONV-034` / `conversation-brain#33` (`PENDING_CONFIRM` fix interception) | `test_c3_2_08`, `test_c3_4_fix1_08` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS; PG `test_c3_2_13` NOT RUN |
| `CHG-003#6` / `REQ-CONV-034` / `conversation-brain#33` (worry in `PENDING_CONFIRM` -> 1-line LLM ack + exact read-back + both buttons) | `test_c3_2_09`, `10` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS (see `require_cta=True` tension at `process_turn_use_case.py:1566`); PG `test_c3_2_13` NOT RUN |
| `CHG-003#7` / `REQ-CONV-035` / `conversation-brain#34` (hard probing cap `max_free_probes=2`, direct overview on hurry/affirmative/detailed) | `test_c3_3_01`..`09`, `test_c3_4_fix1_03`, `04`, `06` (unit); `test_c3_3_10` (PG) | PARTIAL — unit PASS; PG `test_c3_3_10` NOT RUN by verifier (`C3.3/report.md` recorded PASS pre-`C3.4-fix1`; must re-run after `C3.4-fix1`) |
| `CHG-003#8` / `REQ-CONV-036` / `conversation-brain#35` (`TurnBrief` topic lock, multi-slot, no-repeat) | `test_c3_4_01`..`05`, `test_c3_4_fix1_06`, `07` (unit); `test_c3_4_11` (PG) | PARTIAL — unit PASS; PG `test_c3_4_11` NOT RUN |
| `CHG-003#9` / `REQ-CONV-036` / `conversation-brain#35` (dead-end/CTA guardrail; `post_overview_chat` exempt) | `test_c3_4_06`..`10`, `test_c3_4_fix1_02`, `09`, `10` (unit); `test_c3_4_11` (PG) | PARTIAL — unit PASS; PG `test_c3_4_11` NOT RUN |
| `CHG-003#10` / `Stays the same` (non-`goal_guided` `auto_confirm_readback_count=2`, legacy read-back, legacy probing, `ready_for_reading` absent) | `test_c3_2_12`, `test_c3_3_08`, `09`, `test_c3_4_10`, `test_c3_4_fix1_03`, `05`, `test_goal_guided_fix1_unit.py` | PASS (unit/contract; no sibling service/contract/DB changes in `6d85005..32bfddc`) |

### Regression Checks Executed
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 192 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: PASS (`OK`)
- `uv run ruff check libs services tools`: PASS (`All checks passed!`)
- `uv run ruff format --check libs services tools`: PASS (`645 files already formatted`)
- `uv run ruff check .`: FAIL (`Found 18 errors` — all `E501` in `.claude/hooks/guard_adapter.py`, `.claude/human_gate.py`, `.claude/sync.py` committed in `32bfddc`; `.claude` is not excluded in `pyproject.toml`)
- `uv run ruff format --check .`: FAIL (`3 files would be reformatted, 935 files already formatted` — same 3 `.claude/` files)
- `uv run lint-imports`: PASS (`Contracts: 15 kept, 0 broken.`)
- `uv run mypy libs services tools`: PASS (`Success: no issues found in 602 source files`)
- `uv run mypy .`: FAIL (exit 1 — 13 pre-existing errors in 3 files under `.git/info/exclude`d `local-terminal-chat/app/`)
- `COVERAGE_FILE=<scratch> uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q`: PASS (`387 passed, 1 warning in 6.44s`; coverage `90% >= 80%`)
- `uv run pytest --noconftest -v services/conversation-brain/tests/integration/test_c3_1_consent_interactive_integration.py`: PASS (`2 passed in 0.61s`)
- `uv run pytest --tb=short -q --ignore-glob='*integration*' --ignore=tests/e2e`: PARTIAL (`740 passed, 1 warning, 16 errors in 14.23s` — all 16 errors are `services/astrology-kundli/` DB-fixture tests failing to connect to Postgres on `127.0.0.1:5433` / `::1:5433`, Errno 111)

### Integration Findings
- **Cross-service & spec alignment (`6d85005..32bfddc`):** Zero diffs in `docs/tech/contracts/`, `libs/`, `services/messaging-gateway/`, `services/orders-payments/`, `services/astrology-kundli/`, `services/llm/`, `services/voice-speech/`, `services/media-storage/`. `docs/tech/services/conversation-brain.md` §6.8 line 616 aligns `goal_signal` with code (`ready_for_reading` excluded).
- **MEDIUM — `D-086` item (3) not implemented (`services/conversation-brain/src/conversation_brain/application/birth_collection_service.py:639`):** Still catches `except Exception as exc:` around `_create_chart_safely(...)` instead of the approved narrow `(AstrologyError, BrainError)` catch. Note line 672 (`best_effort_chart_image_failed`) is a separate best-effort chart-image call.
- **LOW — Repo-wide `ruff check .` / `ruff format --check .` fail on `.claude/` (`32bfddc`):** Commit `32bfddc` added `.claude/hooks/guard_adapter.py`, `.claude/human_gate.py`, and `.claude/sync.py`, causing 18 `E501` errors and 3 format diffs because `pyproject.toml` excludes `.agents` and `.codebase-kb` but not `.claude`. Fix: exclude `.claude` in `pyproject.toml` `[tool.ruff] exclude` (or format/wrap the 3 files).
- **LOW — Confirm with `topic` set and `worry` empty can store literal `"Confirm"` as `worry` (`process_turn_use_case.py:1522-1535`):** `text_override=existing_worry or text` falls back to `text` (e.g., `"Confirm"`, which is not in `_SHORT_AFFIRMATIVES`) when `probing` has `topic` set and `worry == ""`; `evaluate_goal_guided_probing_turn()` then merges `"Confirm"` into `state.probing_state_json["worry"]`. Fix: only call `_maybe_trigger_goal_guided_reading()` with `text_override=existing_worry` when `existing_worry` is non-empty (skip button/confirm text).
- **LOW — `require_cta=True` on `PENDING_CONFIRM` worry-ack (`process_turn_use_case.py:1566`):** `C3.4-fix1` changed `require_cta=False` to `require_cta=True` so `test_c3_4_fix1_10` rejects `"Aapki details save ho gayi hain."`. Side effect: warm 1-line tailored LLM worry acknowledgements lacking their own `?`/CTA (even though the orchestrator deterministically appends the exact read-back + CTA + `[Confirm]`/`[Fix]` buttons immediately after) are rejected as `missing_question_or_cta` and replaced by the generic `worry_ack_fallback`. Clarify whether to keep `require_cta=True` or check `teaser_dead_end` only on the 1-line ack while appending the summary/buttons.
- **LOW — `docs/build/changes/CHG-003/change.md:3`:** Still `Status: planned` (update to `verified` only when Phase `C3` closes).
- **LOW — Template `"buttons"` usage:** Informational only — only `gates.json` (`gates.consent.prompt`) uses `"buttons"`; other button builders still read `gates.button.*` keys (optional per spec).

### Unapproved Choices
- Commit `32bfddc` (`C3.4 fix1 applied`) bundled out-of-scope `.agents/` and `.claude/` skill/hook/agent tooling files alongside `services/conversation-brain/` (including `D-087` autopilot/human-gate scripts), breaking repo-wide `ruff check .` and `ruff format --check .`. (Also note `D-086` item 3 was omitted from `32bfddc`, and `process_turn_use_case.py:1566` switched `require_cta=False -> True` without noting the side effect on warm 1-line worry acks.)
- Pre-existing `.git/info/exclude`d `local-terminal-chat/app/` causes `uv run mypy .` to fail with 13 errors (unchanged).
- Working tree currently has uncommitted edits to `docs/build/state.json` (marking `C3.4-fix1` `done`) and `.codebase-kb/*`.

### Not Checked
- `C3.4-fix1-12` Postgres 18 integration gate (`test_c3_2_goal_guided_readback_integration.py`, `test_c3_3_probing_cap_and_trigger_integration.py`, `test_c3_4_topic_lock_and_dead_end_integration.py`, `test_goal_guided_integration.py`) and all other Postgres-backed `services/*/tests/integration/` suites + `tests/e2e/` — Postgres 18 unreachable (`127.0.0.1:5433` no response) and `/var/run/docker.sock` absent inside sandbox.
- 16 `services/astrology-kundli/` DB-fixture tests (`test_api_contract.py`, `test_kundli_chart_contract.py`, `test_transits_image_admin_contract.py`, `test_transits_and_renderer.py`) — same Postgres 18 Errno 111.
- Clean Docker Compose stack startup, live `/healthz` + `/readyz` checks, and Alembic migrations on an empty DB — Docker unavailable in sandbox.
- Live WhatsApp / real-provider human checks (`C3.2-14`, `C3.4-12`, `C3.4-fix1-13`).

### Human Checks
1. On a host with Docker & Postgres 18 running, run:
   - `uv run pytest services/conversation-brain/tests/integration/test_c3_2_goal_guided_readback_integration.py services/conversation-brain/tests/integration/test_c3_3_probing_cap_and_trigger_integration.py services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py services/conversation-brain/tests/integration/test_goal_guided_integration.py -v`
   - `uv run pytest services/conversation-brain/tests/integration/ -v`
   - `uv run pytest services/astrology-kundli/tests/unit/test_transits_and_renderer.py services/astrology-kundli/tests/contract/ -q`
   - Clean stack startup + Alembic migrations on empty DB + `/healthz` and `/readyz` across built services.
2. Live WhatsApp / chat check (`C3.2-14` + `C3.4-12` + `C3.4-fix1-13` in `goal_guided`):
   - Send `"Mera naam Rohan hai"` -> verify 1 next missing item asked; send DOB + 12h AM/PM time + Place together -> verify multi-slot save + exact read-back + both `[Confirm]`/`[Fix]` buttons.
   - Share a detailed worry while `PENDING_CONFIRM` -> verify warm 1-line ack + exact read-back + both buttons (and confirm whether the ack feels tailored vs generic fallback).
   - Tap `[Confirm]` -> verify direct jump to `initial_overview` free reading (no teaser dead end).
   - Fresh user in `PROBING` with a worry: send `"Mere career ke baare mein bataiye"` -> verify NO premature hurry trigger; then send `"pandit ji jldi btayiye"` -> verify direct `initial_overview` free reading.
   - Post-reading: send `"Shukriya pandit ji"` -> verify natural reply without forced `?`.

### Proposed DAG Changes
- Keep Phase `C3` `in_progress` (do NOT mark `verified`; leave `CHG-003/change.md` `Status: planned` until closed).
- Add fix task **`C3.4-fix2`** (`phase: "C3"`, `depends_on: ["C3.4-fix1"]`, `folders: ["services/conversation-brain/", "pyproject.toml"]`, or split repo-wide `.claude` ruff exclusion if user prefers not to touch `pyproject.toml`):
  1. Implement `D-086` item (3): restore narrow `except (AstrologyError, BrainError)` in `BirthCollectionService.confirm_profile()` (`birth_collection_service.py:639`), keeping the existing logging/alert behaviour for those errors (and add a unit test confirming unexpected exceptions propagate instead of being swallowed).
  2. Guard `process_turn_use_case.py:1522-1535` so `existing_worry == ""` with `topic` set never passes button text `"Confirm"` into `evaluate_goal_guided_probing_turn()`.
  3. Ask user whether `PENDING_CONFIRM` worry-ack (`process_turn_use_case.py:1566`) should keep `require_cta=True` (per `test_c3_4_fix1_10`) or relax missing-CTA check only when the deterministic summary/buttons follow (requires unlocking `test_c3_4_fix1_10` if changed).
  4. Fix repo-wide `ruff check .` / `ruff format --check .` failures on `.claude/` (recommended: add `".claude"` to `[tool.ruff] exclude` in `pyproject.toml`, keeping the files untouched).
  5. Gate Phase `C3` closure on host execution of `C3.4-fix1-12` (the 4 C3/goal_guided PG integration suites), `astrology-kundli` DB tests, clean-DB migration/health checks, and human checks (`C3.4-fix1-13`).
- Tasks to mark `stale`: none (`C3.1`..`C3.4-fix1` stay `done`).
