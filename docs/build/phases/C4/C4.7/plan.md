# Task C4.7 — Plan: Decompose `whatsapp/payloads.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.7/cases.md` (`C4.7-01`..`C4.7-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.6` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 11 unique `src/` files modified across `C4.2`–`C4.6`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 11 modified `src/` files.
- **New files / dependencies:** None (0 new source files, 0 new subfolders, 0 new test files, 0 new dependencies; only stdlib `collections.abc.Callable`).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only 1 existing adapter module under `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/` changes. Verified against the current working tree (`code_health.py`: `55` files, `7196` lines, `2` big files, `14` long functions, `9` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.7` |
| :--- | :---: | :---: | :---: |
| `whatsapp/payloads.py::validate_whatsapp_outbound` | `46L` (line `24`), CC `12` | `46L` (line `24`), CC `12` | `~16L`, CC `4` |
| `whatsapp/payloads.py::_validate_interactive` | `60L` (line `72`), CC `19` | `60L` (line `72`), CC `19` | `~15L`, CC `6` |
| `whatsapp/payloads.py::build_interactive_payload` | `93L` (line `166`), CC `11` | `93L` (line `166`), CC `11` | `~27L`, CC `7` |

### Adapters layer (`adapters/providers/whatsapp/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` (`258L`) | In-place flat decomposition of `validate_whatsapp_outbound`, `_validate_interactive`, and `build_interactive_payload` | Add `from collections.abc import Callable`. Keep all 5 module constants (`WHATSAPP_WINDOW_HOURS`, `WHATSAPP_MAX_TEXT_LENGTH`, `WHATSAPP_MAX_CAPTION_LENGTH`, `WHATSAPP_MAX_BUTTONS`, `WHATSAPP_MAX_LIST_ITEMS`) and `build_text_payload`, `build_voice_payload`, `build_image_payload` untouched. Extract 3 outbound validators (`_validate_text_outbound`, `_validate_voice_outbound`, `_validate_image_outbound`) + `_OUTBOUND_VALIDATORS` dispatch map, 4 interactive subtype validators (`_validate_buttons_interactive`, `_validate_list_interactive`, `_validate_cta_url_interactive`, `_validate_flow_form_interactive`), and 4 interactive subtype builders (`_build_buttons_interactive`, `_build_list_interactive`, `_build_cta_url_interactive`, `_build_flow_form_interactive`). Preserve the unreachable defensive `else` in `build_interactive_payload` (`CHG-004/change.md` §Out of scope #11) and the fallthrough at the end of `_validate_interactive` verbatim. Projected file length: `~320L` (well under `400L`). |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` computes cyclomatic complexity with `ruff --select C901 --config lint.mccabe.max-complexity=10` (McCabe branch count, excluding boolean `and`/`or`).

1. **Outbound validators (called by `validate_whatsapp_outbound` via `_OUTBOUND_VALIDATORS`)**
   - `_validate_text_outbound(command: SendMessageCommand) -> None` (`~7L`, CC `3`): checks `command.text is None or not command.text.strip()` → `"text must not be empty"`, and `len(command.text) > WHATSAPP_MAX_TEXT_LENGTH` → `f"text must not exceed {WHATSAPP_MAX_TEXT_LENGTH} characters"`.
   - `_validate_voice_outbound(command: SendMessageCommand) -> None` (`~10L`, CC `3`): checks `not command.media_id or not command.media_id.strip()` → `"voice message requires media_id"`, and `command.fallback_text is not None and len(command.fallback_text) > WHATSAPP_MAX_TEXT_LENGTH` → `f"fallback_text must not exceed {WHATSAPP_MAX_TEXT_LENGTH} characters"`.
   - `_validate_image_outbound(command: SendMessageCommand) -> None` (`~10L`, CC `3`): checks `not command.media_id or not command.media_id.strip()` → `"image message requires media_id"`, and `command.caption is not None and len(command.caption) > WHATSAPP_MAX_CAPTION_LENGTH` → `f"caption must not exceed {WHATSAPP_MAX_CAPTION_LENGTH} characters"`.
   - `_OUTBOUND_VALIDATORS: dict[str, Callable[[SendMessageCommand], None]]` mapping `"text"`, `"voice"`, `"image"` to those 3 helpers.
   - `validate_whatsapp_outbound(command: SendMessageCommand) -> None` (`~16L`, CC `4`):
     ```python
     def validate_whatsapp_outbound(command: SendMessageCommand) -> None:
         """Validate WhatsApp Cloud API outbound rules (raises 400 Invalid Input)."""
         msg_type = command.message_type
         validator = _OUTBOUND_VALIDATORS.get(msg_type)
         if validator is not None:
             validator(command)
             return
         if msg_type == "interactive":
             interactive = command.interactive
             if interactive is None:
                 raise InvalidGatewayInputError(
                     "interactive message requires interactive object"
                 )
             _validate_interactive(interactive)
             return
         raise InvalidGatewayInputError(f"Unsupported message_type: {msg_type!r}")
     ```
   - Note: `_validate_voice_outbound` and `_validate_image_outbound` differ in attribute name (`fallback_text` vs `caption`), constant (`WHATSAPP_MAX_TEXT_LENGTH` vs `WHATSAPP_MAX_CAPTION_LENGTH`), and error strings, so neither triggers `duplicate` in `code_health.py`.

2. **Interactive subtype validators (called by `_validate_interactive`)**
   - `_validate_buttons_interactive(interactive: InteractiveButtonsPayload) -> None` (`~10L`, CC `5`): `1 <= len(interactive.buttons) <= WHATSAPP_MAX_BUTTONS`; loop checks `btn.id` (`1..256` non-blank) and `btn.title` (`1..20` non-blank) with exact existing error messages.
   - `_validate_list_interactive(interactive: InteractiveListPayload) -> None` (`~20L`, CC `6`): `list_button_text` (`1..20` non-blank); `1 <= len(interactive.list_items) <= WHATSAPP_MAX_LIST_ITEMS`; loop checks `item.id` (`1..200` non-blank) and `item.title` (`1..24` non-blank) with exact existing error messages.
   - `_validate_cta_url_interactive(interactive: InteractiveCtaUrlPayload) -> None` (`~9L`, CC `3`): `cta_display_text` (`1..20` non-blank); trimmed `cta_url` starts with `"https://"` and has length `> len("https://")`, with exact existing error messages.
   - `_validate_flow_form_interactive(interactive: InteractiveFlowFormPayload) -> None` (`~5L`, CC `3`): non-blank `flow_id` and `flow_cta`, with exact existing error messages.
   - `_validate_interactive(interactive: InteractivePayload) -> None` (`~15L`, CC `6`): checks `not interactive.body_text.strip()` → `"interactive body_text must not be empty"`, then dispatches via 4 `isinstance` checks to the 4 subtype validators and returns (no new `else: raise`, preserving the existing fallthrough verbatim).

3. **Interactive subtype builders (called by `build_interactive_payload`)**
   - `_build_buttons_interactive(interactive: InteractiveButtonsPayload) -> dict[str, Any]` (`~15L`, CC `2`): exact `"type": "button"`, `"body"`, `"action.buttons"` list comprehension.
   - `_build_list_interactive(interactive: InteractiveListPayload) -> dict[str, Any]` (`~24L`, CC `3`): exact `"type": "list"`, `"body"`, `"action.button"`, `"action.sections[0].rows"` with conditional `"description"` when truthy.
   - `_build_cta_url_interactive(interactive: InteractiveCtaUrlPayload) -> dict[str, Any]` (`~13L`, CC `1`): exact `"type": "cta_url"`, `"body"`, `"action.name"`, `"action.parameters"` (`display_text`, `url`).
   - `_build_flow_form_interactive(interactive: InteractiveFlowFormPayload) -> dict[str, Any]` (`~23L`, CC `5`): exact `"flow_message_version": "3"`, `"flow_id"`, `"flow_cta"`, optional `"flow_token"` (`is not None`), optional `"flow_action_payload"` with optional `"screen"`/`"data"` (`is not None`).
   - `build_interactive_payload(channel_user_id: str, interactive: InteractivePayload) -> dict[str, Any]` (`~27L`, CC `7`): dispatches via `if/elif` `isinstance` checks to the 4 subtype builders, preserves `else: raise InvalidGatewayInputError(f"Unsupported interactive payload: {type(interactive).__name__}")` verbatim, attaches optional `"header"` / `"footer"` using existing truthiness checks, and returns the exact outer envelope (`messaging_product`, `to`, `type`, `interactive`).

### Unchanged layers & files
- `adapters/providers/whatsapp/__init__.py`, `adapter.py`, `fake.py`, `media.py`, `settings.py`, `webhook.py`.
- `api/`, `application/`, `domain/`, `ports/`, `adapters/clients/`, `adapters/db/`, `adapters/providers/registry.py`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All 11 `src/` files modified by `C4.2`–`C4.6`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & provider-isolation contracts (`00-baseline.md` §4/§5, `01-code-architecture.md` §3, `messaging-gateway.md` §3a/§5.3/§6.5/§10/§13 #14, `REQ-MSG-006`, `REQ-MSG-021`, `REQ-MSG-023`, `REQ-MSG-024`, `REQ-MSG-028`, `D-006`, `D-025`, `D-077`, `D-080`, `D-095`):**
  - Exported names, signatures, constants, `InvalidGatewayInputError` messages (`400 Invalid Input`), and exact output JSON dicts/key order are unchanged.
  - Zero new imports from other layers or packages (only stdlib `collections.abc.Callable`); all helpers and `"whatsapp"` literals stay strictly inside `adapters/providers/whatsapp/payloads.py` (`test_c1_2_provider_isolation_unit.py` and `import-linter` unaffected).
- **Callers verified via `git grep`:**
  - `validate_whatsapp_outbound`: `adapter.py:76`, `fake.py:60`, and `tests/unit/test_4_2_fix1_unit.py:475,489,503,516`.
  - `build_interactive_payload`: `adapter.py:247`.
  - `_validate_interactive`: internal to `payloads.py:66`.
  - All 3 `build_*_payload` helpers imported in `adapter.py:17-23` (unchanged).

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.7/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` to add `from collections.abc import Callable`, extract the 3 outbound validators + `_OUTBOUND_VALIDATORS`, 4 interactive subtype validators, and 4 interactive subtype builders, and simplify `validate_whatsapp_outbound`, `_validate_interactive`, and `build_interactive_payload` as specified in §1.
3. **Verification (`test-runner`, covering `C4.7-01`..`C4.7-08`):**
   - `C4.7-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs).
   - `C4.7-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.7-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, incl. `test_4_2_fix1_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py`, `test_c1_2_fix1_unit.py`).
   - `C4.7-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` (expect exit `0`, `PASSED`, `long_function` drops `14 -> 12` vs baseline `20`, `complex` drops `9 -> 6` vs baseline `10`, `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1`, zero findings on `payloads.py` or any new helper).
   - `C4.7-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/payloads.py` and `git status --short services/messaging-gateway/src/` (confirm only `payloads.py` changes for `C4.7`, all 11 prior `C4.2`–`C4.6` `src/` edits remain intact, all 11 helpers are extracted flat inside `payloads.py`, and all error messages, limits, JSON structures, and defensive `else` are preserved verbatim).
   - `C4.7-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.7-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.7-08` *(optional in `C4.7`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. All 3 target functions (`validate_whatsapp_outbound`, `_validate_interactive`, `build_interactive_payload`), helper splits, zero-test-unlock scope, and strictly behaviour-preserving constraints (including the defensive `else` in `build_interactive_payload`) are settled by `CHG-004/change.md`, `D-095`, and `C4.7/cases.md`.

---

## 5. Deliberately Not Being Done

- **No removal or modification of the unreachable defensive `else`** in `build_interactive_payload` (`CHG-004/change.md` §Out of scope #11) and **no new `else: raise` in `_validate_interactive`**.
- **No change to any validation limit, `strip()`/`len()` check, `InvalidGatewayInputError` message, or JSON payload key/value/optionality rule** (e.g., `description` truthiness, `header_text`/`footer_text` truthiness, `flow_token`/`flow_screen`/`flow_data` `is not None` checks, `flow_message_version: "3"`).
- **No edits to any unexercised-branch coverage gaps** (`payloads.py:69, 126->exit, 230->232, 232->234` originally) and no new behaviour tests per `D-095`.
- **No deduplication of `_validate_voice_outbound` and `_validate_image_outbound`** into a generic helper (would diverge from the approved 3 named helpers in `CHG-004/change.md` and `C4.7/cases.md` without reducing any `code_health.py` finding).
- **No edits to `whatsapp/adapter.py`, `whatsapp/media.py`, `whatsapp/webhook.py` (`C4.8`), `whatsapp/fake.py`, `whatsapp/settings.py`, `whatsapp/__init__.py`, or any of the 11 `src/` files modified by `C4.2`–`C4.6`.**
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No new files, subfolders, or third-party dependencies**, and no changes to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md`, `README.md`, or `.codebase-kb/`.
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
