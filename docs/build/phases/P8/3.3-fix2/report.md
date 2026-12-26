# Task Report — `3.3-fix2`

## Round 1 — FAIL (`test-runner`)

| Check | Result |
| :--- | :--- |
| Test lock (`tests_lock.py check`) | PASS (`132` locked files unchanged) |
| Ruff lint | FAIL (`4` `E501` errors: 2 in `process_turn_use_case.py`, 2 in locked `test_3_3_fix2_*`) |
| Ruff format | FAIL (`2` files: `process_turn_use_case.py`, locked `test_3_3_fix2_contract.py`) |
| Mypy (`--strict`) | FAIL (`3` errors in locked `test_3_3_fix2_*` files) |
| Import-linter | PASS (`12 kept, 0 broken`) |
| `3.3-fix2` + `3.3-fix1` unit & contract | PASS (`16 passed`) |
| `3.3-fix2` + `3.3-fix1` integration (Postgres) | FAIL (`14 passed, 1 failed`: `test_3_3_fix2_11`) |
| Full `conversation-brain` suite + coverage | FAIL (`184 passed, 15 failed`; coverage `89.85%`) |

### Failure Categories
1. **Code (14 P7 regressions + Ruff E501 in `process_turn_use_case.py`):**
   - Unconditional `check_entitlement(action_type="paid_probe")` in legacy prechecks popped queued `entitlement_responses` and added extra `entitlement_calls` on `POST_OVERVIEW` / `PROBING` / `AWAITING_PRECAUTIONARY_CONFIRM`.
   - `paid_question_ack` short-circuited and returned early before `ReadingOrchestrator` and `BirthCollectionService`.
2. **Locked test issues (need user decision before editing):**
   - `test_3_3_fix2_11`: seeds `pending_payment_order_id=None`, whereas `legacy_flow.py:151` only returns `resend_payment_link` when `has_pending_payment_link` is True.
   - `test_3_3_fix2_unit.py:39`, `test_3_3_fix2_contract.py:43`: pass `time_accuracy=None` to `BirthProfile` (typed `str`).
   - `test_3_3_fix2_integration.py:686`: accesses `ptuc.evaluate_legacy_prechecks` without explicit re-export (`mypy --strict` `[attr-defined]`).
   - `test_3_3_fix2_contract.py:27`, `test_3_3_fix2_integration.py:361`: `E501` line length > 88.
   - Weak coverage noted: `test_3_3_fix2_07` doesn't exercise `interactive["body"]["text"]`, `test_3_3_fix2_10` only tests `balance > 0`.

## Round 2 — FAIL (`test-runner`)

| Check | Result |
| :--- | :--- |
| Test lock (`tests_lock.py check`) | PASS (`132` locked files unchanged) |
| Ruff lint & format | PASS (`All checks passed!`, `110 files already formatted`) |
| Mypy (`--strict`) | PASS (`0` errors in `106` source files) |
| Import-linter | PASS (`12 kept, 0 broken`) |
| Full `conversation-brain` suite + coverage | FAIL (`198 passed, 1 failed`; coverage `91.51%` >= `80%`) |
| Skip / xfail scan | PASS (`NO_SKIP_OR_XFAIL`) |

### Failure (1)
- `test_3_3_fix2_07_live_mode_updates_outbound_message_and_interactive`: tightening `#07` caught a real contract mismatch — `build_interactive_buttons` (matching `docs/tech/contracts/api/messaging-gateway.yaml` `InteractiveButtonsPayload`) uses top-level `"body_text"`, not nested `"body": {"text": ...}`.
  - `process_turn_use_case.py:599-609` only updated `interactive["body"]["text"]`, leaving `interactive["body_text"]` stale.
  - Locked `test_3_3_fix2_integration.py:442-443` asserted `sent.interactive.get("body")["text"]` instead of `sent.interactive.get("body_text")`.

## Round 3 — PASS (`test-runner`)

| Check | Result |
| :--- | :--- |
| Test lock (`tests_lock.py check`) | PASS (`132` locked files unchanged) |
| Ruff lint & format | PASS (`All checks passed!`, `110 files already formatted`) |
| Mypy (`--strict`) | PASS (`0` errors in `106` source files) |
| Import-linter | PASS (`12 kept, 0 broken`) |
| Task `3.3-fix2` tests | PASS (`19 passed in 4.71s`) |
| Full `conversation-brain` suite + coverage | PASS (`199 passed, 1 warning in 26.22s`; coverage `91.49%` >= `80%`) |
| Live container (`:8004`) | PASS (`Up (healthy)`, `/healthz`, `/readyz`, `/v1/admin/metrics` with `shadow_trial_logs`) |
| Skip / xfail / test-detection scan | PASS |

## Quality Review & Post-Quality Verification — PASS
- Applied quality fixes **#1** (`_extract_offer_pack_id` supporting `pack_id` + `id` and `_extract_offer_price_inr` supporting `price_inr` + `final_amount.amount_minor // 100`), **#3** (structured warning logs replacing silent `contextlib.suppress`), **#7** (removed dead `interactive["body"]["text"]` branch), **#8** (reused `active_prof` in `_try_conv_v2_turn`), **#9** (`GET /v1/admin/config` `OperatorIdHeaderRequired`), and **#10** (`services/conversation-brain/README.md` update).
- Rebuilt and restarted `conversation-brain` (`:8004`, `Up (healthy)`).
- Post-quality `test-runner` verdict: **PASS** (`199 passed, 0 failed`; coverage `91.47%` >= `80%`; `tests_lock.py check` OK on `132` locked files; `ruff check`, `ruff format --check`, `mypy`, `lint-imports` all PASS).

## Final Task Summary
```
Task:           3.3-fix2 — conversation-brain P8 time_accuracy Canonicalization, Deferred Runtime Wiring, Container Rebuild & LOW Cleanups
Result:         PASS — unit (133 passed), contract (29 passed), integration (37 passed, real Postgres :5433 + live :8004); coverage 91.47% (>=80%); ruff/mypy/lint-imports/tests_lock all PASS
                Commands:
                - python3 .agents/scripts/tests_lock.py check
                - uv run ruff check services/conversation-brain/ && uv run ruff format --check services/conversation-brain/
                - uv run mypy services/conversation-brain/
                - uv run lint-imports
                - uv run pytest services/conversation-brain/tests/ --cov=conversation_brain.domain --cov=conversation_brain.application --cov-fail-under=80 -v
Rounds:         Round 1 FAIL (14 P7 regressions from unconditional check_entitlement & paid_question_ack short-circuit + locked test typing/lint/seed issues -> fixed under D-061);
                Round 2 FAIL (198/199 — tightened #07 exposed interactive body_text vs body.text contract mismatch -> fixed under D-062);
                Round 3 PASS (199/199, 91.49% coverage);
                Post-quality PASS (199/199, 91.47% coverage)
Human checks:   1. (3.3-fix2#15, post-P9 WhatsApp) Enable conv_v2 for a test user and send birth details with exact time -> POST /v1/kundlis succeeds with "Exact" (no 422).
                2. Enable agent_trial_mode="shadow" and send a Legacy turn -> shadow_trial_logs records cost/latency without altering the delivered Legacy reply.
                3. Enable agent_trial_mode="live" and send a turn -> chat_messages.content_text and interactive.body_text match the delivered live reply.
Changed files:  M docs/build/dag.json
                M docs/build/phases/P8/verify.md
                M docs/build/state.json
                M docs/build/test-lock.json
                M docs/tech/DECISIONS.md
                M docs/tech/contracts/api/conversation-brain.yaml
                M services/conversation-brain/README.md
                M services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py
                M services/conversation-brain/tests/contract/test_3_3_fix1_contract.py
                M services/conversation-brain/tests/integration/test_3_3_fix1_integration.py
                ?? docs/build/phases/P8/3.3-fix2/
                ?? services/conversation-brain/tests/contract/test_3_3_fix2_contract.py
                ?? services/conversation-brain/tests/integration/test_3_3_fix2_integration.py
                ?? services/conversation-brain/tests/unit/test_3_3_fix2_unit.py
Changed tests:  OK: 132 locked test file(s) unchanged
Not done:       3.3-fix2#15 (human check, post-P9); quality-reviewer architectural follow-ups #2 (removing BIRTH_COLLECTION check_entitlement), #4 (moving orders HTTP out of FOR UPDATE UoW / manual_upi on resend), and #5 (stricter chart-fact tokenization / distinct mind_pass_fallback_text); local .env still has placeholder LLM_KEY_ENCRYPTION_KEY (llm-1 container unhealthy if recreated)
Commit message: fix(conversation-brain): canonicalize conv_v2 time_accuracy, wire deferred P8 runtime paths, and align admin contracts
```
