# C3.1 Implementation Plan — JSON-driven interactive buttons metadata & Hinglish consent prompt buttons

Requirements: `REQ-CONV-033` (`CHG-003`, `D-085`)
Scope: `services/conversation-brain/` only.

## Files to create or change (by layer)

### Domain (`services/conversation-brain/src/conversation_brain/domain/`)
1. **`domain/copy/templates/gates.json`**
   - Add optional `"buttons"` array to `"gates.consent.prompt"`:
     - `{"id": "consent_accept", "meaning": "yes", "title": {"hinglish": "Haan, sahmat hoon", "hindi": null, "english": null}}` (17 chars)
     - `{"id": "consent_decline", "meaning": "no", "title": {"hinglish": "Nahi", "hindi": null, "english": null}}` (4 chars)
   - Keep existing `"gates.consent.prompt"` Hinglish body text and legacy `"gates.button.*"` keys intact for backward compatibility.
2. **`domain/copy/catalog.py`**
   - Add `ALLOWED_BUTTON_MEANINGS: frozenset[str]` (`yes`, `no`, `confirm`, `cancel`, `fix`, `lang_hinglish`, `lang_hindi`, `lang_english`), `_MAX_BUTTONS = 3`, `_MAX_BUTTON_TITLE_LEN = 20`.
   - Add pure helper `validate_button_definitions(key_name: str, raw_buttons: object) -> list[dict[str, Any]]` that enforces:
     - `"buttons"` is a `list` with `len <= 3`
     - each item is a `dict` with unique non-empty `id`
     - `meaning` is in `ALLOWED_BUTTON_MEANINGS`
     - `title` is a `dict` with keys in `{"hinglish", "hindi", "english"}`, non-empty `hinglish` fallback, and every non-null string value `1..20` chars (trimmed)
   - Update `_load_catalog()` and `list_all_templates()` return type to `dict[str, dict[str, Any]]` and call `validate_button_definitions` at load time whenever an entry contains `"buttons"`.
   - Add `render_buttons(key: MessageKey, lang: str = "hinglish") -> list[dict[str, str]]` resolving each button's `title` with Hinglish-first fallback (returns `[{"id": ..., "title": ...}, ...]`).
3. **`domain/copy/buttons.py`**
   - Add `consent_prompt_buttons(lang: str = "hinglish") -> list[dict[str, str]]` reading from `render_buttons(MessageKey.GATES_CONSENT_PROMPT, lang)`.
   - Keep existing builders (`wrap_interactive_buttons`, `precautionary_button_items`, `birth_readback_buttons`, `language_switch_buttons`) and their signatures/IDs compatible; `wrap_interactive_buttons` continues returning `{"subtype": "buttons", "body_text": body_text, "buttons": buttons}`.
4. **`domain/copy/__init__.py`**
   - Re-export `ALLOWED_BUTTON_MEANINGS`, `consent_prompt_buttons`, `render_buttons`, `validate_button_definitions`.
5. **`domain/priority_gates.py`**
   - Add `interactive: dict[str, Any] | None = None` field to `GateDecision`.
   - In the `consent_prompt` return branch, set:
     `interactive=wrap_interactive_buttons(prompt_text, consent_prompt_buttons(user.language))`
     (falling back cleanly to `"hinglish"` if `user.language` is unset/unknown — handled inside `render_buttons`).
   - Wait: pass `lang=user.language` into `render_reply(MessageKey.GATES_CONSENT_PROMPT, user.language)` for consistency, which also falls back to `"hinglish"`.

### Application (`services/conversation-brain/src/conversation_brain/application/`)
6. **`application/process_turn_use_case.py`**
   - In the gate reply send block (`if decision.reply_text is not None:` around line 955), use:
     - `message_type="interactive"` when `decision.interactive is not None` else `"text"`
     - `interactive=decision.interactive`
     (matching the exact pattern already used right below for `downstream_reply`).

### Tests (after approval, in Step 2 of `test-design`)
- Update locked test `services/conversation-brain/tests/unit/test_copy_catalog_unit.py` (`test_c2_2_01_message_keys_map_one_to_one_to_json_templates`) via `tests_lock.py unlock` -> edit -> `lock` to permit optional `"buttons"` metadata alongside `_SUPPORTED_LANGS`.
- Add new unit/contract/integration tests covering `C3.1-01`..`C3.1-15` (e.g., `tests/unit/test_copy_buttons_metadata_unit.py`, `tests/contract/test_consent_interactive_contract.py`, `tests/integration/test_consent_buttons_integration.py`).

## Contracts, tables & migrations
- **DB tables / migrations:** None.
- **External API contracts:** None changed. Outbound `GateDecision.interactive` reuses the existing `InteractiveButtonsPayload` shape (`subtype: "buttons"`, `body_text`, `buttons: [{id, title}]`) accepted by `messaging-gateway`.

## Order of work
1. `domain/copy/catalog.py`: add `ALLOWED_BUTTON_MEANINGS`, `validate_button_definitions`, update `_load_catalog`, add `render_buttons`.
2. `domain/copy/templates/gates.json`: add `"buttons"` metadata to `"gates.consent.prompt"`.
3. `domain/copy/buttons.py` & `domain/copy/__init__.py`: add `consent_prompt_buttons` and re-exports.
4. `domain/priority_gates.py`: add `GateDecision.interactive` and populate it on `consent_prompt`.
5. `application/process_turn_use_case.py`: pass `message_type="interactive"` and `interactive=decision.interactive` to `gateway_client.send_message`.
6. Run `pytest`, `ruff`, `mypy --strict` via `test-runner`.

## Open questions
None. All choices are settled by `D-085` and `CHG-003/change.md`.

## Deliberately not doing
- Not modifying `birth.json`, `payments.json`, or `probing.json` button builders (out of C3.1 minimum scope; optional `"buttons"` schema is ready for them).
- Not changing `gates.consent.prompt` text wording (keeping `'Yes, I agree' ya 'No, I decline'` text fallback intact alongside the new tappable buttons).
- Not implementing deterministic `goal_guided` birth read-back or `PENDING_CONFIRM` interception (`C3.2`).
- Not implementing probing cap / hurry reading trigger (`C3.3`) or `TurnBrief` topic lock / dead-end guardrail (`C3.4`).
- Not modifying sibling services, DB schema, or OpenAPI contracts.
