# C3.1 Test Cases — JSON-driven interactive buttons metadata & Hinglish consent prompt buttons

Requirements: `REQ-CONV-033` (`CHG-003`, `D-085`)
Acceptance tests (`dag.json`): `CHG-003#1`, `CHG-003#2`, `conversation-brain#32`

## Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
|------|--------------------------------------------|-------|-------|------|------|
| C3.1-01 | `CHG-003#1`, `REQ-CONV-033`, `D-085`, `conversation-brain.md` §6.2 | unit | New user with `consent_status=PENDING` and `held_first_message` in any flow (`legacy`, `conv_v2`, `goal_guided`, `agent_trial`) | Turn 1 invokes `evaluate_priority_gates` | Returns `GateDecision` with non-None `interactive` payload containing `consent_accept` (`"Haan, sahmat hoon"`) and `consent_decline` (`"Nahi"`), loaded from `gates.consent.prompt` JSON template (both titles `1..20` chars) |
| C3.1-02 | `CHG-003#1`, `REQ-CONV-033`, `D-085` | unit | `gates.consent.prompt` template rendered for `hinglish`, `hindi`, `english`, and unknown language | Consent buttons are built from JSON metadata | Returns 2 buttons (`consent_accept`, `consent_decline`), titles `1..20` chars, falling back to `hinglish` when `hindi`/`english` button title is `null`/missing |
| C3.1-03 | `CHG-003#1`, `REQ-CONV-033`, `D-085` | integration | New user with `consent_status=PENDING` and `held_first_message="15/08/1995 Mumbai"` | `ProcessTurnUseCase` processes turn 1, then user taps `consent_accept` button (`interactive_reply`) | Turn 1 sends `message_type="interactive"` with `body_text` matching `gates.consent.prompt` and Hinglish `[Haan, sahmat hoon]` / `[Nahi]` buttons; tapping `consent_accept` sets `consent_status=ACCEPTED`, clears `held_first_message`, and replays the held message into `BIRTH_COLLECTION` |
| C3.1-04 | `CHG-003#1`, `REQ-CONV-033`, `D-085`, `D-019` | integration | User with `consent_status=PENDING` | User taps `consent_decline` button, then sends a new non-consent message later | Decline sets `consent_status=DECLINED` and sends `gates.consent.declined` text; returning turn re-sends `message_type="interactive"` consent prompt with both Hinglish buttons |
| C3.1-05 | `CHG-003#2`, `REQ-CONV-033`, `D-085` | unit | Template JSON entry with duplicate button `id` | Catalog button validator loads the template | Raises `ValueError` mentioning duplicate button ID |
| C3.1-06 | `CHG-003#2`, `REQ-CONV-033`, `D-085` | unit | Template JSON entry with unknown `meaning` (not in `yes`, `no`, `confirm`, `cancel`, `fix`, `lang_hinglish`, `lang_hindi`, `lang_english`) | Catalog button validator loads the template | Raises `ValueError` mentioning invalid/unknown `meaning` |
| C3.1-07 | `CHG-003#2`, `REQ-CONV-033`, `D-085` | unit | Template JSON entry with missing or blank `hinglish` button title | Catalog button validator loads the template | Raises `ValueError` requiring non-empty `hinglish` fallback title |
| C3.1-08 | `CHG-003#2`, `REQ-CONV-033`, `D-085` | unit | Template JSON entry with 4 buttons (`> 3` WhatsApp limit) | Catalog button validator loads the template | Raises `ValueError` mentioning max 3 buttons |
| C3.1-09 | `CHG-003#2`, `REQ-CONV-033`, `D-085` | unit | Template JSON entry with button title of 21 chars (`> 20` WhatsApp limit) or empty string | Catalog button validator loads the template | Raises `ValueError` mentioning 1..20 char title limit |
| C3.1-10 | `CHG-003#2`, `REQ-CONV-033`, `D-085` | unit | Template JSON entry with malformed `"buttons"` (not a list, or item missing `id`/`title` dict) | Catalog button validator loads the template | Raises `ValueError` |
| C3.1-11 | `conversation-brain#32`, `REQ-CONV-033`, `D-085` | unit | Real `domain/copy/templates/{gates,birth,payments,probing}.json` files | Catalog loads and validates all template entries | All entries with optional `"buttons"` pass validation (unique `id`, allowed `meaning`, non-empty `hinglish`, ≤3 buttons, `1..20` char titles); legacy `gates.button.*` keys remain present for backward compatibility |
| C3.1-12 | `conversation-brain#32`, `REQ-CONV-033`, `D-085`, `D-077` | contract | `GateDecision.interactive` emitted by `gates.consent.prompt` | Serialized as outbound `POST /v1/messages` request payload | `message_type == "interactive"`, `interactive.type == "buttons"` (or canonical `InteractiveButtonsPayload`), non-empty `body_text`, `1 <= len(buttons) <= 3`, each button has non-empty `id` and `1 <= len(title) <= 20` |
| C3.1-13 | `CHG-003` Stays the same, `REQ-CONV-028` | unit | Existing callers invoke `domain/copy/buttons.py` builders (`birth_readback_buttons`, `precautionary_buttons`, `language_switch_buttons`, etc.) | Builders return button specs | Return existing compatible button IDs (`birth_confirm`, `birth_fix`, `confirm`, `cancel`, `lang_*`, `consent_accept`, `consent_decline`) read from JSON metadata and within WhatsApp limits |
| C3.1-14 | `CHG-003` Stays the same, `D-018`, `REQ-CONV-007` | unit | Non-consent gate triggers (opt-out, abuse, hard refusal, underage, sexual advance, crisis bypass while `consent_status=PENDING`) | `evaluate_priority_gates` / `ProcessTurnUseCase` runs | `GateDecision.interactive` is `None` and outbound message stays `message_type="text"`; crisis bypass still overrides pending consent without sending consent buttons |
| C3.1-15 | `CHG-003` Stays the same, `D-083` | unit | `domain/copy/` source files | AST purity scan | No forbidden I/O/network/env imports; templates still loaded via `importlib.resources` |
| C3.1-16 | `CHG-003#1`, `REQ-CONV-033`, `D-085` | human | Fresh WhatsApp test user (or reset `consent_status=PENDING`) against running stack | 1. Send `"Namaste"`.<br>2. Observe incoming WhatsApp message.<br>3. Tap `"Haan, sahmat hoon"`.<br>4. Repeat on a second fresh user and tap `"Nahi"`. | User receives tappable Hinglish buttons `Haan, sahmat hoon` and `Nahi` (not plain text). Tapping `Haan, sahmat hoon` accepts consent and proceeds to birth collection; tapping `Nahi` sends the polite decline message. |

## Existing locked tests affected

| Test file | Test | Old assertion | New assertion | Why |
|-----------|------|---------------|---------------|-----|
| `services/conversation-brain/tests/unit/test_copy_catalog_unit.py` | `test_c2_2_01_message_keys_map_one_to_one_to_json_templates` | `assert lang in _SUPPORTED_LANGS` rejects any key other than `hinglish`/`hindi`/`english` | Allow optional `"buttons"` key (validated as a list of `{id, meaning, title}` dicts within WhatsApp limits) alongside `_SUPPORTED_LANGS` | `CHG-003#2` / `REQ-CONV-033` stores optional `"buttons"` metadata directly inside existing template JSON files |

No other locked tests have broken assertions for `C3.1`. `test_c2_2_04_interactive_button_builders_respect_whatsapp_limits` stays compatible as long as existing builder signatures remain callable. `test_3_1b_9_consent_decline_reprompt_and_accept_replay` continues to pass without modification (C3.1 adds new dedicated tests for the interactive consent payload).

## Written & Locked Tests (`tests_written`)

- `services/conversation-brain/tests/unit/test_c3_1_json_buttons_and_consent_unit.py` (`C3.1-01`, `C3.1-02`, `C3.1-05`–`C3.1-11`, `C3.1-13`, `C3.1-14`, `C3.1-15`)
- `services/conversation-brain/tests/contract/test_c3_1_consent_interactive_contract.py` (`C3.1-12`)
- `services/conversation-brain/tests/integration/test_c3_1_consent_interactive_integration.py` (`C3.1-03`, `C3.1-04`)
- `services/conversation-brain/tests/unit/test_copy_catalog_unit.py` (updated `test_c2_2_01_message_keys_map_one_to_one_to_json_templates` to accept optional `"buttons"` metadata)
