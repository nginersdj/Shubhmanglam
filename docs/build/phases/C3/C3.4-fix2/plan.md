# Plan: C3.4-fix2 (close C3 re-verify gaps)

Sources: `cases.md`, `D-086`, `D-088`, `D-089`, `conversation-brain.md` §6.8.

Status: approved under autopilot. `Q4` answered in `DECISIONS.md` `D-090` (option A, new copy).

## Files to change

Paths are under `services/conversation-brain/src/conversation_brain/` unless they start at the repo root.

| Layer | File | Change |
|---|---|---|
| application | `application/birth_collection_service.py` (`confirm_profile`, about line 639) | `except Exception` around `_create_chart_safely` becomes `except (AstrologyError, BrainError)`. Body unchanged. Both are already imported. |
| domain | `domain/birth_rules.py` (next to `is_birth_confirm_intent`) | New pure helper `worry_text_from_confirmation(text, interactive_reply) -> str`. |
| application | `application/process_turn_use_case.py` (`_handle_goal_guided_pending_confirm`, about lines 1483-1535) | Use the helper, so bare confirm text is never the worry. Pick the ask-worry reply when a topic is saved, no worry is saved and the confirm is bare. |
| application | `application/process_turn_use_case.py` (`process_claimed`, `except` branch about line 440) | Add one `logger.warning("turn_processing_error", trace_id, turn_id, user_id, error_type, attempts)`. Retry and terminal behaviour unchanged. |
| domain copy | `domain/copy/templates/birth.json`, `domain/copy/catalog.py` | New key `birth.guided_confirm.confirmed_ask_worry` (wording in `D-090`). |
| root | `pyproject.toml` | Add `".claude"` to `[tool.ruff] exclude`. |

No contracts, tables, migrations, config keys or dependencies change.

## Design

### 1. Narrow catch
- `_create_chart_safely` already turns `AstrologyError`, `AstrologyLocationError` and `BrainError` into `None` with an alert. The fallback for these is therefore unchanged (case `06`).
- The outer narrow catch is in practice unreachable. It is kept because `D-086` and `D-088` ask for it.
- `confirm_profile` is shared, so the legacy auto-confirm path also lets unexpected errors propagate.
- The narrowing removes the only log on the direct `claim_and_process_next()` path for an unexpected error. The new `turn_processing_error` line restores it (case `08`).
- The best-effort chart image `except Exception` is not part of `D-086` and stays.

### 2. Bare confirmation (`D-089` items 2 and 3)
`worry_text_from_confirmation`:
1. For a confirm button tap, drop lines equal to the button title. A turn can batch a typed worry with a tap, and that worry must survive without the button title appended.
2. Split the rest on `, ! . -`. If every part fully matches the existing `_RE_CONFIRM_INTENT` vocabulary (or nothing is left), return `""`.
3. Otherwise return the remaining text.

In the confirm branch:
- Pass `text_override=existing_worry or worry_text` to `_maybe_trigger_goal_guided_reading`. An empty string is already honoured, because only `None` falls back to `text`.
- With `probe_count >= 2` the reading still starts through the existing cap, with an empty question and the saved topic (case `04`). `build_reading_prompt` accepts an empty question.
- With a saved worry, behaviour is unchanged.

A message such as "Ji, sab sahi hai" is not fully in the confirm vocabulary, so it is still stored as today. No new phrases are added.

## Order of work
1. Tests first (test-writing step), including the one approved unlock of `test_c3_2_06` part (b) (`D-089`). The implementer edits no test.
2. Narrow the catch and add the log line.
3. Add the helper, the copy key (per `D-090`) and the confirm branch change.
4. Add the ruff exclude.
5. Run conversation-brain unit, contract and integration suites, `ruff check .`, `ruff format --check .`, `lint-imports`, `mypy libs services tools`, `tests_lock.py check`, all with test doubles.

## Open question

None. `Q4` is answered by `D-090`.

## Deliberately not done
- No change to the `require_cta=True` worry-ack (`D-088` item 2).
- No change to non-`goal_guided` flows apart from the shared narrow catch.
- No change to `evaluate_goal_guided_probing_turn`. A later "haan" with a topic but no worry still counts the topic as a worry, as today.
- No change to the non-self precautionary path. With an empty question it falls back to the text of the later precautionary confirm, as it does today for any empty question.
- The host gates of `D-088` item 3 stay at phase level.
