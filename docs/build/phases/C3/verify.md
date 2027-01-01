NEEDS FIXES — Phase C3 (CHG-003: Goal-Guided Orchestrator Control, Reading Trigger & JSON-Driven Buttons)

Verified at `HEAD = 47b2336` (`C3.4-fix2 done`; uncommitted working-tree diff only in `docs/build/state.json`, marking `C3.4-fix2` `done` and `current_task: null`).

**Summary:** Every code, lint, format, type-check, import-linter, test-lock, DAG, unit, contract, and InMemory integration check PASSES. All code gaps from the previous `docs/build/phases/C3/verify.md`, `D-086`, and `D-088` are **CLOSED**. The verdict remains **`NEEDS FIXES`** solely because required host-only checks (Postgres 18 integration suites including the 5 C3 PG tests, 16 `astrology-kundli` DB-fixture tests, clean-DB Alembic migrations + Docker Compose `/healthz`/`/readyz` checks, and phase-level human check `C3.4-fix1-13`) cannot run inside this sandbox (`127.0.0.1:5433` returns `Errno 111`; `/var/run/docker.sock` is absent).

### Previous `docs/build/phases/C3/verify.md` Gap Closure
- **CLOSED — `D-086` item (3) / `D-088(1a)` narrow `except` in `BirthCollectionService.confirm_profile()` (`birth_collection_service.py:639`):** Now catches `except (AstrologyError, BrainError) as exc:`. Verified by `test_c3_4_fix2_05` (`RuntimeError`/`ValueError` propagate), `test_c3_4_fix2_06` (`AstrologyError`/`AstrologyNotFoundError`/`AstrologyLocationError` fall back cleanly with no PII in logs/alerts), `test_c3_4_fix2_07` (real `HttpAstrologyClient` timeout/refused/503), and `test_c3_4_fix2_08` (worker fails attempt, closes UoW, logs `turn_id` + `error_type`). Note: `_create_chart_safely` at line 870 catches `(AstrologyError, AstrologyLocationError, BrainError)`, and line 672 (`best_effort_chart_image_failed`) remains a separate best-effort chart-image call.
- **CLOSED — Empty-worry `"Confirm"` guard & `D-089`–`D-093` (`process_turn_use_case.py:1449,1509-1547`, `domain/birth_rules.py`, `domain/copy/templates/birth.json`):** `worry_text_from_confirmation()` strips confirm button titles/filler/emoji; `MessageKey.BIRTH_GUIDED_CONFIRM_CONFIRMED_ASK_WORRY` asks for the worry in Hinglish/Hindi/English when topic is set and worry is empty; `test_c3_4_fix2_01`–`04`, `15`–`21` (61 tests) PASS, including `04` (`probe_count=2` starts reading without `"User question: Confirm"` in prompt) and `20` (confirm+worry with nothing saved keeps the worry and clears `probing_state_json` after reading delivery per `D-093`).
- **CLOSED — Repo-wide `ruff check .`, `ruff format --check .`, and `mypy .` (`pyproject.toml`):** `.claude` added to `[tool.ruff] exclude`; `^local-terminal-chat/` added to `[tool.mypy] exclude` (`D-091`). All three commands + `lint-imports` exit `0`.
- **RESOLVED BY `D-088(2)` — `require_cta=True` on `PENDING_CONFIRM` worry-ack (`process_turn_use_case.py:1577`):** Kept as approved (locked `test_c3_4_fix1_10` passes).
- **Previously closed in `C3.4-fix1` (re-confirmed PASS by unit suite):** confirm-with-worry dead end (`fix1-01`/`02`), polite `"bataiye"`/`"bata do"` isolated from legacy probing (`fix1-03`/`04`/`05`), duplicate `probing_state_json` merge on fallback (`fix1-06`), `compute_must_ask_for` alignment (`fix1-07`), stale `resolved_state` on birthplace edit (`fix1-08`), `effective_require_cta`/teaser/CTA checks (`fix1-09`/`10`), `gates.consent.prompt` copy (`fix1-11`).
- **APPROVED — `C3.4-fix2-14` human check:** Recorded in `docs/build/human-approvals.json` (`2027-01-01T21:40:57+05:30`).
- **STILL OPEN (Env) — Host Postgres 18 & Docker gates (`D-088(3)`):** Unrun in this sandbox.

### Requirement / AT Trace
| Requirement / AT | Test | Result |
|---|---|---|
| `CHG-003#1` / `REQ-CONV-033` / `conversation-brain#32` (interactive Hinglish consent buttons, all flows; clean copy) | `test_c3_1_01`, `02`, `14`, `test_c3_1_12` (contract), `test_c3_1_03`/`04` (`--noconftest`), `test_c3_4_fix1_11` | PASS (unit/contract/InMemory integration; live WhatsApp `C3.1-16` marked PASS in `C3.1/report.md`) |
| `CHG-003#2` / `REQ-CONV-033` / `conversation-brain#32` (JSON button load-time validation) | `test_c3_1_05`–`11`, `13`, `15`, `test_copy_catalog_unit.py` | PASS |
| `CHG-003#3` / `REQ-CONV-034` / `conversation-brain#33` (`goal_guided` read-back Name/DOB/AM-PM/Place + both buttons, `readback_count=1`) | `test_c3_2_01`–`04`, `test_c3_4_fix1_08` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS; PG `test_c3_2_13` NOT RUN (PG 5433 unreachable) |
| `CHG-003#4` / `REQ-CONV-034` / `conversation-brain#33` (`PENDING_CONFIRM` confirm same-turn `CONFIRMED -> PROBING`, narrow `except`, bare/filler/emoji confirm guard) | `test_c3_2_05`–`07` (`06b` updated per `D-089`), `11`, `test_c3_4_fix1_01`, `02`, `test_c3_4_fix2_01`–`08`, `15`–`21` (unit); `test_c3_2_13`, `test_c3_4_fix2_09`, `10` (PG) | PARTIAL — unit PASS (`C3.4-fix2-14` approved in `human-approvals.json`); PG `test_c3_2_13`, `test_c3_4_fix2_09`, `test_c3_4_fix2_10` NOT RUN (PG 5433 unreachable) |
| `CHG-003#5` / `REQ-CONV-034` / `conversation-brain#33` (`PENDING_CONFIRM` fix interception) | `test_c3_2_08`, `test_c3_4_fix1_08` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS; PG `test_c3_2_13` NOT RUN |
| `CHG-003#6` / `REQ-CONV-034` / `conversation-brain#33` (worry in `PENDING_CONFIRM` -> 1-line LLM ack + exact read-back + both buttons, `require_cta=True`) | `test_c3_2_09`, `10`, `test_c3_4_fix1_10` (unit); `test_c3_2_13` (PG) | PARTIAL — unit PASS; PG `test_c3_2_13` NOT RUN |
| `CHG-003#7` / `REQ-CONV-035` / `conversation-brain#34` (hard probing cap `max_free_probes=2`, direct overview on hurry/affirmative/detailed) | `test_c3_3_01`–`09`, `test_c3_4_fix1_03`, `04`, `06` (unit); `test_c3_3_10` (PG) | PARTIAL — unit PASS; PG `test_c3_3_10` NOT RUN |
| `CHG-003#8` / `REQ-CONV-036` / `conversation-brain#35` (`TurnBrief` topic lock, multi-slot, no-repeat) | `test_c3_4_01`–`05`, `test_c3_4_fix1_06`, `07` (unit); `test_c3_4_11` (PG) | PARTIAL — unit PASS; PG `test_c3_4_11` NOT RUN |
| `CHG-003#9` / `REQ-CONV-036` / `conversation-brain#35` (dead-end/CTA guardrail; `post_overview_chat` exempt) | `test_c3_4_06`–`10`, `test_c3_4_fix1_02`, `09`, `10` (unit); `test_c3_4_11` (PG) | PARTIAL — unit PASS; PG `test_c3_4_11` NOT RUN |
| `CHG-003#10` / `Stays the same` (non-`goal_guided` `auto_confirm_readback_count=2`, legacy read-back/probing, `ready_for_reading` absent, no contract/DB/sibling changes) | `test_c3_2_12`, `test_c3_3_08`, `09`, `test_c3_4_10`, `test_c3_4_fix1_03`, `05`, `test_goal_guided_fix1_unit.py` | PASS (unit/contract; `git diff 6d85005..47b2336` empty for `docs/tech/contracts/`, `libs/`, and all 6 sibling services) |

### Regression Checks Executed
- `python3 .agents/scripts/tests_lock.py check`: PASS (`OK: 194 locked test file(s) unchanged`)
- `python3 .agents/scripts/check_dag.py`: PASS (`OK`)
- `uv run ruff check .`: PASS (`All checks passed!`)
- `uv run ruff format --check .`: PASS (`906 files already formatted`)
- `uv run lint-imports`: PASS (`Contracts: 15 kept, 0 broken.`)
- `uv run mypy .`: PASS (`Success: no issues found in 615 source files`)
- `COVERAGE_FILE=<scratch>/.coverage uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q`: PASS (`448 passed, 1 warning in 6.22s`; coverage `90% >= 80%`)
- All C3 unit & contract files (`test_c3_1`, `test_c3_2`, `test_c3_3`, `test_c3_4`, `test_c3_4_fix1`, `test_c3_4_fix2`, `test_c3_1_consent_interactive_contract`): PASS (`180 passed in 0.97s`)
- `uv run pytest services/conversation-brain/tests/unit/test_c3_4_fix2_confirm_guard_unit.py -v`: PASS (`61 passed in 0.70s`)
- `uv run pytest --noconftest -v services/conversation-brain/tests/integration/test_c3_1_consent_interactive_integration.py`: PASS (`2 passed in 0.63s`)
- `uv run pytest --tb=short -q --ignore-glob='*integration*' --ignore=tests/e2e`: PARTIAL (`801 passed, 1 warning, 16 errors in 13.11s` — all 16 errors are `services/astrology-kundli/` DB-fixture setup errors failing to connect to Postgres on `127.0.0.1:5433` / `::1:5433`, Errno 111)
- `uv run pytest --noconftest -q <4 C3 PG integration files> --co`: collected 5 tests (`test_c3_2_13`, `test_c3_3_10`, `test_c3_4_11`, `test_c3_4_fix2_09`, `test_c3_4_fix2_10`); execution skipped because `socket.connect_ex(("127.0.0.1", 5433)) == 111`.

### Integration Findings
- **Cross-service & contract isolation (`6d85005..47b2336`):** Zero diffs in `docs/tech/contracts/`, `libs/`, `services/messaging-gateway/`, `services/orders-payments/`, `services/astrology-kundli/`, `services/llm/`, `services/voice-speech/`, `services/media-storage/`. `docs/tech/services/conversation-brain.md` §6.8 line 616 aligns `goal_signal` (`ready_for_reading` excluded).
- **LOW — `mycommands.txt` is still tracked in git despite `.gitignore:27`:** `git ls-files mycommands.txt` returns `mycommands.txt`, and commits `870e529`, `7c84c84`, `32bfddc`, and `47b2336` modified it (contains a local `USER_ID=...` curl snippet, no API key). `D-086(2)` expected it ignored. Suggested fix (user action): `git rm --cached mycommands.txt`.
- **LOW — Open edge cases already noted in `C3.4-fix2/report.md` (confirmed in code):**
  - Phrases outside the `D-091`/`D-092` filler/emoji list (`"Thank you so much"`, `"Haan ji, sab kuch sahi hai"`, `"yes it is correct"`, `"haan sahi hai :)"`, `"सही है 🙏"`) are still returned as worry text by `worry_text_from_confirmation()` (`domain/birth_rules.py:420-467`).
  - If chart creation fails (`confirmed == False`) on a confirm-plus-worry message, `worry_text` is not persisted (`process_turn_use_case.py:1522-1547`).
  - Minor hygiene: `process_turn_use_case.py:1560-1563` checks `if worry_text and is_substantive_worry_text(text):` and stores `text.strip()` instead of `worry_text` (no bug today because button taps are intercepted above).
  - `birth_collection_service.py:640` still logs event name `"birth_confirm_kundli_unexpected_error"` even though it now catches `(AstrologyError, BrainError)`.
- **LOW — Spec/doc housekeeping:**
  - `docs/build/changes/CHG-003/change.md:3` is still `Status: planned` (keep until Phase `C3` verifies).
  - `docs/build/phases/C3/C3.4-fix2/report.md:27` still reads `Status: awaiting_commit (human check pending)` even though `47b2336` committed `C3.4-fix2 done` and `human-approvals.json` records `C3.4-fix2`.
  - `docs/tech/services/conversation-brain.md` §6.8 has not yet been updated for `D-089`–`D-093` (`birth.guided_confirm.confirmed_ask_worry`, filler/emoji bare-confirm guard, narrow `(AstrologyError, BrainError)` catch).
  - Only `gates.json` (`gates.consent.prompt`) uses `"buttons"`; other button builders read `gates.button.*` keys (optional per `CHG-003`).
- **LOW — Out-of-scope non-service files bundled in `32bfddc` & `47b2336`:** Both commits bundled `.agents/`, `.claude/`, `.codebase-kb/`, `mycommands.txt` (and `47b2336` included `docs/build/human-approvals.json`). None affect runtime behaviour.

### Unapproved Choices
- None affecting `services/conversation-brain/` behaviour (`D-085` through `D-093` cover all implemented design choices, including `D-089` unlocking `test_c3_2_06` part (b), `D-091` excluding `local-terminal-chat` in `mypy`, and `D-093` updating `test_c3_4_fix2_20` assertion).
- Note working-tree state: `docs/build/state.json` has an uncommitted update marking `C3.4-fix2` `done` (`current_task: null`).
- Note `mycommands.txt` remains tracked and updated in `47b2336` despite `.gitignore:27` and `D-086(2)`.

### Not Checked
- Postgres 18 integration suites (`test_c3_2_goal_guided_readback_integration.py`, `test_c3_3_probing_cap_and_trigger_integration.py`, `test_c3_4_topic_lock_and_dead_end_integration.py`, `test_c3_4_fix2_confirm_guard_integration.py`, `test_goal_guided_integration.py`, plus all other `services/*/tests/integration/` and `tests/e2e/`) — Postgres 18 unreachable (`127.0.0.1:5433` Errno 111) and `/var/run/docker.sock` absent. *(Note: `C3.4-fix2/report.md` claims `conversation-brain 506 passed` pre-commit, but this verifier did not observe Postgres tests passing.)*
- 16 `services/astrology-kundli/` DB-fixture tests (`test_api_contract.py`, `test_kundli_chart_contract.py`, `test_transits_image_admin_contract.py`, `test_transits_and_renderer.py`) — same Postgres 18 `Errno 111`.
- Clean Docker Compose stack startup, Alembic migrations on an empty DB, and live `/healthz` + `/readyz` checks across built services (`D-088(3)`).
- Live WhatsApp / real-provider phase-level human checks (`C3.2-14`, `C3.4-12`, `C3.4-fix1-13`).

### Human Checks
1. On a host with Docker & Postgres 18 running (test doubles for all external providers):
   - `uv run pytest services/conversation-brain/tests/integration/test_c3_2_goal_guided_readback_integration.py services/conversation-brain/tests/integration/test_c3_3_probing_cap_and_trigger_integration.py services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py services/conversation-brain/tests/integration/test_c3_4_fix2_confirm_guard_integration.py services/conversation-brain/tests/integration/test_goal_guided_integration.py -v`
   - `uv run pytest services/conversation-brain/tests/integration/ -v`
   - `uv run pytest services/astrology-kundli/tests/unit/test_transits_and_renderer.py services/astrology-kundli/tests/contract/ -q`
   - Clean stack startup + `make migrate` on an empty DB + `/healthz` and `/readyz` checks across all built services.
2. Live WhatsApp / chat checks not yet covered by `C3.4-fix2-14` (`C3.2-14`, `C3.4-12`, `C3.4-fix1-13`):
   - `goal_guided`: `"Mera naam Rohan hai"` -> 1 next missing item; DOB + 12h AM/PM time + Place in one message -> multi-slot save + exact read-back + both `[Confirm]`/`[Fix]` buttons.
   - Detailed worry while `PENDING_CONFIRM` -> warm 1-line ack + exact read-back + both buttons; tap `[Confirm]` -> direct `initial_overview` reading (no teaser dead end).
   - Fresh user in `PROBING` with worry: `"Mere career ke baare mein bataiye"` -> NO premature hurry trigger; then `"pandit ji jldi btayiye"` -> direct `initial_overview` free reading.
   - Post-reading: `"Shukriya pandit ji"` -> natural reply without forced `?`.
3. Optionally confirm whether to untrack `mycommands.txt` (`git rm --cached mycommands.txt`).

### Proposed DAG Changes
- **Keep Phase `C3` `in_progress`** and leave `docs/build/changes/CHG-003/change.md` at `Status: planned` until the host-only Postgres 18, `astrology-kundli` DB, clean-DB migration/health checks, and remaining live checks pass.
- **No new code-fix task is required right now** — no failing code checks remain. If the user wants the host gate tracked in the DAG rather than run directly before re-verifying, add a verification-only task (or re-run phase verification on the host with Postgres 18 + Docker); optionally, track the non-blocking low items in a future change/cleanup task:
  - Optional follow-up (`backlog`, not blocking `C3` unless desired): handle remaining bare-confirm phrases (`"Thank you so much"`, `"Haan ji, sab kuch sahi hai"`, `"yes it is correct"`, `"haan sahi hai :)"`, `"सही है 🙏"`), persist `worry_text` even when chart creation fails on confirm-plus-worry, rename log event `"birth_confirm_kundli_unexpected_error"`, sync `docs/tech/services/conversation-brain.md` §6.8 with `D-089`–`D-093`, update `C3.4-fix2/report.md` final status line, and `git rm --cached mycommands.txt`.
- **Tasks to mark `stale`:** none (`C3.1`–`C3.4-fix2` remain `done`).
