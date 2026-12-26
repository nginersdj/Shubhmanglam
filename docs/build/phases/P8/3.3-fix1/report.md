# Task Report — `3.3-fix1` (`conversation-brain` P8 Fixes)

*Phase:* `P8` | *Task:* `3.3-fix1` | *Status:* `awaiting_commit`

```
Task:           3.3-fix1 — conversation-brain P8 output_schema, Unwired Flow Logic, Shadow UoW & LOW Cleanups
Result:         passed across all automated levels:
                - Test lock: PASS (`python3 .agents/scripts/tests_lock.py check` → OK: 129 locked test file(s) unchanged)
                - Lint/Format/Types/Architecture: PASS (`make lint` → ruff check, ruff format --check 635 files, mypy 467 files, lint-imports 12/12 kept)
                - Task 3.3-fix1 suite: PASS (16/16: 5 contract, 4 unit, 7 integration against isolated Postgres test DB with *_MODE=fake)
                - conversation-brain suite & coverage: PASS (180 passed, 91.24% aggregate domain+application coverage, >=80% threshold)
                - Full monorepo suite: PASS (`uv run pytest` → 530 passed, 1 warning in 112.02s)
                - Human check (3.3-fix1#17): not run (deferred until P9 messaging-gateway is built)
Rounds:         Round 1 (FAIL):
                - 3 E501 lines + 1 unformatted file in test_3_3_fix1_*.py (also caused 3 cascading make lint test failures)
                - FlowStage.OVERVIEW_DELIVERED typo in test_3_3_fix1_integration.py:368
                - Code bug: removed not profile_is_confirmed guard on PROBING small-talk LLM chat hijacked 12 P7 tests
                - test_3_3_19 queue assumed conv_v2 double-invoked shadow (conflicted with 3.3-fix1#10)
                Fixed via D-058 (locked test updates + re-lock) and restoring not profile_is_confirmed guard in process_turn_use_case.py.
                Round 2 (PASS): 16/16 task tests, 180/180 conversation-brain (91.40%), 530/530 full suite, make lint & test-lock PASS.
                Quality Review (D-059): Applied #3 partial (merge_memory_facts dedup+14-cap & unapplied action warning), #4 partial (_safe_int coercion), #7 (isinstance(resp, dict) guard for latency_ms & else emit for angry_human_request), #9 (wire alert_sink into ShadowTrialRunner), #10 (README.md update).
                Round 3 (PASS): 16/16 task tests, 180/180 conversation-brain (91.24%), 530/530 full suite, make lint & test-lock PASS.
Human checks:   1. (After P9 messaging-gateway) Send WhatsApp birth details to a conv_v2 test user → all birth fields save in db_brain.birth_profiles without llm 422.
                2. Set agent_trial_mode="shadow" and send a Legacy chat turn → shadow_trial_logs records non-zero cost and reply without mutating the live reply.
                3. Send a worried side-talk turn during Legacy birth collection → empathy prefix is sent and stage is preserved.
Changed files:  M docs/tech/contracts/api/llm.yaml
                M docs/tech/DECISIONS.md
                M services/conversation-brain/README.md
                M services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py
                M services/conversation-brain/src/conversation_brain/adapters/db/repositories.py
                M services/conversation-brain/src/conversation_brain/application/admin_user_use_case.py
                M services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py
                M services/conversation-brain/src/conversation_brain/application/shadow_trial_runner.py
                M services/conversation-brain/src/conversation_brain/domain/flows/agent_trial_flow.py
                M services/conversation-brain/src/conversation_brain/domain/priority_gates.py
                M services/conversation-brain/src/conversation_brain/ports/repositories.py
                M services/conversation-brain/tests/integration/test_3_3_multi_flow_integration.py
                ?? services/conversation-brain/tests/contract/test_3_3_fix1_contract.py
                ?? services/conversation-brain/tests/integration/test_3_3_fix1_integration.py
                ?? services/conversation-brain/tests/unit/test_3_3_fix1_unit.py
                (+ docs/build/: dag.json, state.json, test-lock.json, phases/P8/verify.md, phases/P8/3.3-fix1/)
Changed tests:  OK: 129 locked test file(s) unchanged (D-058 unlocked, updated, and re-locked 4 test files)
Not done:       - Quality review items deferred in D-059: #1 (forwarding guardrail context & fallback from ProcessTurnUseCase), #2 (rebuilding outbound chat_messages/interactive body after live/lead replacement), #4 full consumers (skip_readback/stop_reason/confirmation_status), #5 (evaluate_legacy_prechecks has_paid_credits & resend link), #6 (time_accuracy casing), #8/#9 large file splits.
                - Real-provider WhatsApp check (3.3-fix1#17) deferred until P9.
Commit message: fix(conversation-brain): pass structured_json output_schema, wire P8 flow logic, run shadow outside UoW (3.3-fix1)
```
