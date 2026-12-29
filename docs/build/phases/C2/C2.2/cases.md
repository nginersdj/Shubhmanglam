# Test Cases — C2.2: Centralized Copy & Interactive Buttons (`domain/copy/`)

**Task:** `C2.2` — Centralize static replies & interactive buttons into `domain/copy/` (Hinglish-first with fallback)
**Phase:** `C2` (`CHG-002`)
**Requirements:** `REQ-CONV-028`
**Acceptance Tests:** `CHG-002#2`, `conversation-brain#27`
**Status:** `tests_written`

---

## Case List

| Case | Source | Level | Given | When | Then |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C2.2-01` (`CHG-002#2`, `conversation-brain#27`) | `REQ-CONV-028`, `CHG-002#2`, `conversation-brain#27`, `D-082`, `D-083`, `brain-refactor-blueprint.md` §2 | `unit` | `domain/copy/` package with `catalog.py` (`MessageKey`, `ReplySpec`, `render_reply`), `buttons.py`, and `templates/{gates,birth,payments,probing}.json` loaded via `importlib.resources` | Inspect every `MessageKey` member and load all 4 JSON template files | Every `MessageKey` maps to exactly one template entry across the 4 JSON files; no orphan keys exist in JSON; no duplicate keys exist across files; every entry is a dict supporting `hinglish`, `hindi`, and `english` with a non-empty `hinglish` string |
| `C2.2-02` (`CHG-002#2`, `conversation-brain#27`) | `REQ-CONV-028`, `CHG-002#2`, `conversation-brain#27`, `D-082` | `unit` | Valid `MessageKey` with `{var}` placeholders | Call `render_reply(key, "hinglish", **vars)`, `render_reply(key, "hindi", **vars)`, `render_reply(key, "english", **vars)`, and an unknown/empty language tag | Returns `ReplySpec` with interpolated text; when `hindi` or `english` is missing/empty/null, or language is unknown/empty, falls back cleanly to `hinglish` with identical placeholder interpolation; when a non-empty `hindi`/`english` entry is present (tested via override/fixture), it is returned instead of `hinglish` |
| `C2.2-03` (`CHG-002#2`) | `REQ-CONV-028`, `CHG-002#2`, `conversation-brain.md` §13 #27 | `unit` | Every `MessageKey` template entry across `gates.json`, `birth.json`, `payments.json`, `probing.json` | Validate placeholders across all populated languages (`hinglish`, `hindi`, `english`) and invoke `render_reply` with missing required variable | Any populated `hindi`/`english` translation declares the exact same `{placeholder}` set as `hinglish`; calling `render_reply` with a missing required placeholder raises a clear error (`KeyError`/`ValueError`), and calling with valid variables leaves zero unformatted `{...}` braces |
| `C2.2-04` (`CHG-002#2`, `conversation-brain#27`) | `REQ-CONV-028`, `CHG-002#2`, `D-082`, `messaging-gateway` interactive button contract | `unit` | All interactive button builders in `domain/copy/buttons.py` (including probing, language switch, birth confirmation, and any other button sets moved from the 3 legacy builder locations) | Build each button payload for `hinglish`, `hindi`, and `english` | Each button list is non-empty, contains unique non-empty `id` values, respects WhatsApp interactive limits (<= 3 buttons per `buttons` payload, title non-empty and <= 20 chars), and button labels resolve from copy/catalog with `hinglish` fallback |
| `C2.2-05` (`CHG-002#2`) | `REQ-CONV-028`, `CHG-002#2`, `change.md` § Today & After the change | `unit` | The 14 refactored modules: 6 `domain/` (`birth_rules.py`, `crisis_gate.py`, `flows/legacy_flow.py`, `language_rules.py`, `priority_gates.py`, `probing_rules.py`) and 8 `application/` (`birth_collection_service.py`, `chart_reuse_service.py`, `credits_released_use_case.py`, `delayed_flow_use_case.py`, `payment_confirmed_use_case.py`, `process_turn_use_case.py`, `reading_orchestrator.py`, `receive_turn_use_case.py`) | Run AST/static source scan across all 14 modules | Zero hardcoded legacy inline user-facing reply strings remain outside `domain/copy/` (modules import and call `render_reply` / `MessageKey` / `domain/copy/buttons.py`); `domain/copy/` itself imports zero FastAPI/SQLAlchemy/`httpx`/`os.environ` (pure domain + `importlib.resources` per `D-083`) |
| `C2.2-06` (`CHG-002#2`, `conversation-brain#27`) | `REQ-CONV-028`, `conversation-brain.md` §6.2 line 519, `D-082` | `unit` | `DelayedFlowUseCase` executes `post_payment_settle` with `paid_probe_enabled=True` | Paid probe message is sent | Message text comes from `domain/copy/` (`MessageKey` rendered via `render_reply`), zero `llm_client.generate(...)` call is made for the paid probe, and existing `FlowStage` behaviour is untouched (wiring `PAID_PROBING` is deferred to `C2.3a`) |
| `C2.2-07` | `REQ-CONV-028`, `change.md` § Stays the same, `conversation-brain.md` §6.1–6.2, §12 | `unit` | Crisis (`self_harm`, `emergency`, `women`), Abuse Strike 1 & 2 handover, Opt-Out farewell, Consent prompt/decline, Hard Refusals, Underage (`<18`) refusal, UTR replies, Precautionary credit notice | Render/trigger each safety and money gate in `hinglish` (and fallback for `hindi`/`english`) | Exact reviewed Hinglish copy semantics and helpline numbers (`14416`, `112`, `181`) are preserved verbatim; safety & money guarantees behave identically to before |
| `C2.2-08` | `CHG-002#2`, `change.md` § Stays the same, `D-011`, `D-012`, `D-083` | `contract` | Workspace static checks and hexagonal architecture contracts | Run `make lint` (`ruff`, `mypy --strict`, `import-linter`) and `domain/copy/` JSON template packaging check | Zero lint/type/import-linter violations; JSON templates are valid UTF-8 JSON loadable via `importlib.resources` when imported as an installed package; no external HTTP API contract YAML changes |
| `C2.2-09` | `REQ-CONV-028`, `change.md` § Stays the same (regression against earlier phases) | `integration` | Existing `conversation-brain` unit, contract, and integration suites covering `P6`–`P8` (priority gates, birth collection, probing, readings, callbacks, delayed flow, multi-flow) | Run existing `services/conversation-brain/tests/` suites | All existing locked tests pass unchanged with the centralized `domain/copy/` catalog backing the 14 modules |

---

## Locked Tests Impacted

**None expected to break in `C2.2`.** Because this task is a Hinglish-first copy extraction preserving exact reviewed `hinglish` strings and existing public interfaces/button shapes across the 14 modules, all 42 currently locked test files under `services/conversation-brain/tests/` should continue to pass unchanged.

*(Note: If any existing test imports a private string constant or internal button helper directly from one of the 14 modules, we will stop and report that exact file + old/new assertion for approval before unlocking via `tests_lock.py`.)*

---

## Written Test Files

- [test_copy_catalog_unit.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/unit/test_copy_catalog_unit.py) — covers `C2.2-01` through `C2.2-07` (`CHG-002#2`, `conversation-brain#27`), locked via `tests_lock.py`.
- [test_copy_catalog_contract.py](file:///media/jaindev/Extreme%20SSD4/PROJECTS/shubhmanglam-start/services/conversation-brain/tests/contract/test_copy_catalog_contract.py) — covers `C2.2-08` (`CHG-002#2`, `D-011`, `D-012`, `D-083`), locked via `tests_lock.py`.
- `C2.2-09` is verified by running the existing locked `services/conversation-brain/tests/` suites during `/build-phase` / `/test-run`.

All 8 new tests were run via `uv run pytest` and failed as expected (`ModuleNotFoundError: No module named 'conversation_brain.domain.copy'` / missing `domain/copy/` directory).
