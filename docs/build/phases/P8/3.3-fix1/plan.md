# Implementation Plan — Task `3.3-fix1` (`conversation-brain` P8 Fixes)

*Phase:* `P8` | *Task:* `3.3-fix1` | *Status:* `approved`

## Files to Change (by layer)

### Contracts (`docs/tech/contracts/api/`)
1. **`docs/tech/contracts/api/llm.yaml`**
   - Update `/v1/generate` `output_schema` property description to explicitly state that `output_schema` is mandatory when `expected_output_format` is `"structured_json"` (returns HTTP `422` otherwise).

### Domain (`services/conversation-brain/src/conversation_brain/domain/`)
2. **`domain/priority_gates.py`**
   - Unify polite human-help alert category from `"human_help_requested"` to `"angry_human_request"` (matching `process_turn_use_case.py` and sharing `last_angry_alert_at` cooldown).
3. **`domain/flows/conv_v2_flow.py`** (no breaking changes; reuse existing helpers `should_skip_readback_on_estimate`, `evaluate_conv_v2_stop_condition`, `verify_extracted_fields`).

### Application (`services/conversation-brain/src/conversation_brain/application/`)
4. **`application/shadow_trial_runner.py`**
   - Define `_LIVE_AGENT_OUTPUT_SCHEMA` and `_QUALITY_JUDGE_OUTPUT_SCHEMA` JSON Schema `dict` constants and pass `output_schema=...` to both `llm_client.generate` calls (`live_agent` and `quality_judge`).
   - Accept optional `listed_prices`, `allowed_numbers`, and `alert_sink` / `pending_alerts` parameters; forward `recent_bot_replies`, `known_chart_facts`, `listed_prices`, and `allowed_numbers` to `evaluate_draft(...)`; forward `mind_pass_fallback_text` to `resolve_agent_trial_outcome(...)`.
   - Read `estimated_cost_usd_micros` as the primary key (removing reliance on deprecated `cost_usd_micros` fallback? Keep `estimated_cost_usd_micros` primary, or `int(resp.get("estimated_cost_usd_micros", 0) or 0)` to match `llm.yaml` strictly).
   - Emit an `AlertPayload(severity="warning", category="shadow_trial_llm_error", ...)` on `live_agent` or `quality_judge` LLM errors.
   - Filter/log `trial_res.actions` in `live`/`lead` mode so recognized safe actions are returned for application and unrecognized action dicts are logged as warnings.
5. **`application/process_turn_use_case.py`**
   - Define `_CONV_V2_OUTPUT_SCHEMA` JSON Schema `dict` constant and pass `output_schema=_CONV_V2_OUTPUT_SCHEMA` in `_try_conv_v2_turn`.
   - In `_try_conv_v2_turn`:
     - Emit a warning `AlertPayload` (`category="conv_v2_llm_error"`) on LLM error before falling back to Legacy.
     - Persist all verified birth fields (`display_name`, `birth_date`, `birth_time`, `raw_birthplace`, `relationship`, `time_accuracy`) into `birth_profiles`, creating a `self` profile when `user.active_profile_id is None`.
     - Wire `should_skip_readback_on_estimate(...)` (skip read-back confirmation flag when `estimate_applied` is truthy) and `evaluate_conv_v2_stop_condition(...)` (return stop signal / transition when probe/word/hurried/exchange limits are hit).
   - In Legacy turn handling (`_maybe_handle_legacy_side_talk_and_mind_pass` and caller):
     - Wire `evaluate_legacy_prechecks(...)` into the Legacy path prior to default collection/probing fallback.
     - Pass `extracted_facts` (when extracted from the turn) into `evaluate_mind_pass(...)` and persist merged facts in `UserLongTermMemory`.
     - Apply Mind Pass `empathy_prefix` on worried non-side-talk `BIRTH_COLLECTION` turns.
     - Remove the unreachable `not profile_is_confirmed` guard on the angry-user acknowledgement (so it fires even when `profile_is_confirmed=True`); adjust the unmatched small-talk LLM chat guard so it does not require `not profile_is_confirmed` in `PROBING`.
   - Move `ShadowTrialRunner.run(...)` **outside** the turn DB `UnitOfWork` transaction:
     - Capture the needed immutable context (`user_id`, `turn_id`, `user_text`, `live_reply_text`, `recent_bot_replies`, `known_chart_facts`, `listed_prices`, `allowed_numbers`, `mind_pass_fallback_text`, `trace_id`, `trial_mode`) before exiting the turn UoW.
     - Gate shadow execution so it skips `FlowStage.PROBING` turns and skips turns already handled by `conv_v2` (no double `live_agent` invocation).
     - After the turn UoW commits, run `ShadowTrialRunner.run(...)` with no open DB transaction, then persist `shadow_trial_logs` (if returned) in a separate short UoW and dispatch any warning alerts via `AlertSink`.
     - For `live`/`lead` mode where `trial_res.actions` contains safe recognized actions, apply them cleanly in the post-run UoW or log warnings for unknown actions.
6. **`application/admin_user_use_case.py`**
   - Update `get_metrics()` to include `shadow_trial_logs` counts from the repository/UoW (adding `count_by_mode()` or `count_total()` on the `shadow_trial_logs` repo port + SQLAlchemy adapter if not already present).

### Ports & Adapters (`services/conversation-brain/src/conversation_brain/ports/`, `adapters/`)
7. **`ports/repositories.py`** & **`adapters/db/repositories.py`** (only if needed)
   - Add a lightweight `count_by_mode() -> dict[str, int]` (or total count) on `ShadowTrialLogRepository` for `GET /v1/admin/metrics`.

## Contracts, Tables & Migrations
- No schema or Alembic migration changes (`shadow_trial_logs` and `birth_profiles` already have all required columns).
- `docs/tech/contracts/api/llm.yaml`: doc clarification only (no wire change).
- `GET /v1/admin/metrics`: adds `shadow_trial_logs` key (already described in `conversation-brain.yaml:223`).

## Order of Work
1. Update `docs/tech/contracts/api/llm.yaml` (`3.3-fix1#04`).
2. Add JSON Schemas & `output_schema=...` to `shadow_trial_runner.py` and `process_turn_use_case.py` (`#01`–`#03`).
3. Unify alert category in `priority_gates.py` (`#15`).
4. Update `shadow_trial_runner.py`: guardrail context, `mind_pass_fallback_text`, `estimated_cost_usd_micros`, error alerts, safe actions handling (`#11`–`#13`, `#16`).
5. Update `process_turn_use_case.py`: wire `evaluate_legacy_prechecks`, full `conv_v2` birth field persistence + profile creation, `should_skip_readback_on_estimate`, `evaluate_conv_v2_stop_condition`, Mind Pass `extracted_facts`/empathy/guard fix, `conv_v2` error alert, and move `ShadowTrialRunner.run(...)` outside the turn UoW with `PROBING`/`conv_v2` skip gating (`#05`–`#10`, `#12`, `#15`).
6. Add `shadow_trial_logs` counts to `ShadowTrialLogRepository` + `admin_user_use_case.get_metrics()` (`#14`).

## Open Questions
None. All items come directly from the approved `P8/verify.md` findings.

## Deliberately Not Done
- No changes to `services/llm/` itself (its validation rule is correct).
- No changes to `P0`–`P7` services or `messaging-gateway` (`P9`).
- No editing of any locked test files from earlier tasks.
- Real-provider WhatsApp smoke check (`3.3-fix1#17`) is deferred to human testing after `P9`.
