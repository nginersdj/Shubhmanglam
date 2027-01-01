# Task Report — C3.4: Topic lock (`must_ask_for`), no-repeat memory & dead-end reply guardrail

## Round 1 — FAIL

| Check | Command | Result |
|---|---|---|
| Locked tests check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 191 locked test file(s) unchanged`) |
| Lint (`ruff check`) | `uv run ruff check .` | FAIL (1 error: `E501` in `test_c3_4_topic_lock_and_dead_end_unit.py:1:89`) |
| Format (`ruff format --check`) | `uv run ruff format --check .` | FAIL (2 files unformatted: `persona_guardrails.py`, `test_c3_4_topic_lock_and_dead_end_unit.py`) |
| Type check (`conversation-brain`) | `uv run mypy services/conversation-brain` | PASS (`Success: no issues found in 166 source files`) |
| Type check (workspace `mypy .`) | `uv run mypy .` | FAIL (13 pre-existing errors in `local-terminal-chat/app/`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken`) |
| C3.4 unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_topic_lock_and_dead_end_unit.py -v` | FAIL (12 passed, 3 failed) |
| C3.4 integration test | `uv run pytest services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py -v` | ERROR at setup (Postgres not running on `localhost:5433`) |
| C3 & `goal_guided` unit regression | `uv run pytest ...test_c3_1... ...test_c3_2... ...test_c3_3... ...test_goal_guided_unit.py ...test_goal_guided_fix1_unit.py -v` | FAIL (111 passed, 7 failed) |
| `conversation-brain` contract tests | `uv run pytest services/conversation-brain/tests/contract/ -q` | PASS (45 passed) |
| `conversation-brain` unit suite + coverage | `uv run pytest services/conversation-brain/tests/unit --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing -q` | FAIL (312 passed, 10 failed; coverage 89% >= 80% threshold) |

### Root Causes
1. **Code fixes (no approval needed):**
   - `persona_guardrails.py`: needs `ruff format`.
   - `goal_guided_responder.py`: runs `evaluate_draft(..., current_goal=..., require_cta=...)` *before* age gate & location resolution, and enforces `require_cta` even when `goal_signal == "ready_for_confirm"` (where deterministic read-back replaces `reply_text`). Moving age gate & location resolution ahead of `evaluate_draft` and skipping `require_cta` when `goal_signal == "ready_for_confirm"` fixes 6 of the 7 regression failures (`test_c2_3b_fix1_3`, `test_c2_3b_fix1_4`, `test_c2_3b_05`, `test_c2_3b_10`).
2. **Locked test fixes (approval needed to unlock/edit/re-lock):**
   - `services/conversation-brain/tests/unit/test_c3_4_topic_lock_and_dead_end_unit.py`:
     - Line 1 `E501` + `ruff format`.
     - `_extract_turn_brief_payload` only checks `dict` / `user_prompt` / `prompt`, not `list[dict[str, str]]` `inputs` (causes `test_c3_4_05` to see `{}`).
     - `test_c3_4_06` seeds `store_probe` (`FlowStage.PROBING`) without a confirmed `BirthProfile`, so fallback skips `_node_probing` and hits `welcome_fallback` (`"Namaste! Aap apna sawaal pooch sakte hain."`).
   - `services/conversation-brain/tests/integration/test_c3_4_topic_lock_and_dead_end_integration.py`:
     - Same `_extract_turn_brief_payload` bug for `list` `inputs`.
   - `services/conversation-brain/tests/unit/test_goal_guided_fix1_unit.py`:
     - `test_c2_3b_fix1_7_current_turn_excluded_from_recent_turns` mocks `reply_text="Namaste Kabir ji!"` with `goal_signal="continue"` during `collect_birth_details`, which `REQ-CONV-036` intentionally rejects as `missing_question_or_cta`.
3. **Environment:**
   - Postgres 18 is not running on `localhost:5433`, so `test_c3_4_11_topic_lock_and_dead_end_guardrail_in_postgres` errored at setup.

## Round 2 — PASS (all runnable checks passed; `C3.4-11` and `C3.4-12` not run)

| Check | Command | Result |
|---|---|---|
| Test lock check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 191 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check .` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check .` | PASS (`896 files already formatted`) |
| Mypy strict (`conversation-brain`) | `uv run mypy services/conversation-brain` | PASS (`Success: no issues found in 166 source files`) |
| Import Linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| C3.4 unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_topic_lock_and_dead_end_unit.py -v` | PASS (`15 passed in 0.62s`) |
| C3 & `goal_guided` regression unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_*.py services/conversation-brain/tests/unit/test_goal_guided*.py -v` | PASS (`133 passed in 0.92s`) |
| `conversation-brain` contract tests | `uv run pytest services/conversation-brain/tests/contract/ -v` | PASS (`45 passed, 1 warning in 1.58s`) |
| `conversation-brain` full unit suite + coverage | `uv run pytest services/conversation-brain/tests/unit/ --cov=conversation_brain.domain --cov=conversation_brain.application --cov-report=term-missing` | PASS (`322 passed in 4.23s`; `TOTAL 89%` >= 80%) |
| `C3.4-11` integration test | `test_c3_4_topic_lock_and_dead_end_integration.py` | NOT RUN — Postgres 18 not running on `localhost:5433` (ECONNREFUSED / Docker socket missing) |
| `C3.4-12` human check | Live WhatsApp stack | NOT RUN |

## Quality review & Round 3 — PASS (post-quality)

Applied behaviour-preserving items:
- **#7 (docs):** Updated `services/conversation-brain/README.md` with `C3.4` (`REQ-CONV-036`) header and scope bullet.
- **#8 (cleanup):** Extracted `_clean_non_general_topic` in `domain/flows/goal_guided_flow.py`.

Deferred items (behaviour-changing or out of scope for cleanup; review in Phase C3 verification):
- **#1:** Devanagari Hindi / English coverage in `_CTA_PHRASE_RE` and `_TEASER_DEAD_END_RE`.
- **#2:** `effective_require_cta` when `goal_signal == "ready_for_confirm"` and deterministic read-back does not fire.
- **#3:** Running non-CTA safety guardrails before `resolve_location` HTTP call.
- **#4:** Aligning topic-lock precedence between `resolve_active_topic` and `probing_rules._resolve_topic`.
- **#5:** Aligning `compute_must_ask_for` and `compute_missing_slots` when `topic` is saved without `worry`.
- **#6:** Removing bare `tap` / `confirm` tokens in `_CTA_PHRASE_RE`.
- **#9 / #10:** Splitting `GoalGuidedResponder.respond()`, `outbound_notifications` in `TRUNCATE_TABLES`, shared `_extract_turn_brief_payload`.

| Check | Command | Result |
|---|---|---|
| Test lock check | `python3 .agents/scripts/tests_lock.py check` | PASS (`OK: 191 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check services/conversation-brain` | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check services/conversation-brain` | PASS (`182 files already formatted`) |
| Mypy strict | `uv run mypy services/conversation-brain` | PASS (`Success: no issues found in 166 source files`) |
| Import linter | `uv run lint-imports` | PASS (`Contracts: 15 kept, 0 broken.`) |
| C3.4 unit tests | `uv run pytest services/conversation-brain/tests/unit/test_c3_4_topic_lock_and_dead_end_unit.py -v` | PASS (`15 passed in 0.60s`) |
| `conversation-brain` unit + contract + coverage | `uv run pytest services/conversation-brain/tests/unit services/conversation-brain/tests/contract --cov=services/conversation-brain/src/conversation_brain --cov-report=term-missing --cov-fail-under=80` | PASS (`367 passed, 1 warning in 6.32s`; `85.51%` >= 80%) |
| `C3.4-11` integration | `test_c3_4_topic_lock_and_dead_end_integration.py` | NOT RUN (Postgres 18 / `BRAIN_TEST_DATABASE_URL` unavailable) |
| `C3.4-12` human check | Live WhatsApp stack | NOT RUN |
