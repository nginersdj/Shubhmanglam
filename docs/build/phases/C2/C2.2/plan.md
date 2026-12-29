# Implementation Plan — C2.2: Centralized Copy & Interactive Buttons (`domain/copy/`)

**Task:** `C2.2` — Centralize static replies & interactive buttons into `domain/copy/` (Hinglish-first with fallback)
**Phase:** `C2` (`CHG-002`)
**Requirements:** `REQ-CONV-028`
**Acceptance Tests:** `CHG-002#2`, `conversation-brain#27`
**Decisions:** `D-011`, `D-012`, `D-082`, `D-083`

---

## 1. Files to Create or Change (by Layer)

### `domain/` (Pure Domain — Zero I/O except read-only `importlib.resources` per `D-083`)

**New package `services/conversation-brain/src/conversation_brain/domain/copy/`:**
- `domain/copy/__init__.py` — re-exports `MessageKey`, `ReplySpec`, `render_reply`, and button helpers.
- `domain/copy/catalog.py`:
  - `MessageKey(StrEnum)` — typed enum covering every static user-facing reply across all 14 modules, grouped by domain (`gates.*`, `birth.*`, `payments.*`, `probing.*`).
  - `ReplySpec(dataclass(frozen=True))` — `key: MessageKey`, `language: str`, `text: str` (and optional `interactive` metadata if attached).
  - Loads all 4 JSON template files once via `importlib.resources.files("conversation_brain.domain.copy.templates")` (cached with `@lru_cache`), validating UTF-8 JSON and uniqueness across files.
  - `render_reply(key: MessageKey, lang: str = "hinglish", **vars: object) -> ReplySpec`:
    - Normalizes `lang` (`hinglish`, `hindi`, `english`); unknown/empty falls back to `hinglish`.
    - Reads the template entry's string for `lang`; if missing/null/empty, falls back cleanly to `hinglish`.
    - Interpolates `{placeholder}` variables strictly (raises `KeyError` / `ValueError` on missing required placeholder).
  - Helper accessors for catalog inspection in tests (`list_all_templates()`, `extract_placeholders(template_str)`).
- `domain/copy/buttons.py`:
  - Centralizes every interactive button builder moved from `domain/probing_rules.py`, `domain/language_rules.py`, and `application/birth_collection_service.py` (plus any other button arrays found across the 14 modules).
  - Enforces WhatsApp interactive button format (`{"subtype": "buttons", "body": ..., "buttons": [{"id": ..., "title": ...}, ...]}`) with titles sourced from `render_reply` (Hinglish-first with fallback) and keeping existing button `id`s and payload shapes verbatim.
- `domain/copy/templates/` (4 JSON files, each keyed by `MessageKey.value -> {"hinglish": "...", "hindi": null, "english": null}`):
  - `gates.json` — Crisis/helpline templates (`self_harm`, `emergency`, `women`, check-in), abuse Strike 1/2/paused, opt-out farewell, consent prompt/decline/reminder, underage `<18` refusal, sexual-advance boundary, hard refusals, language-switch prompt & confirmation, reply-mode confirmations, wait-notice (`Turn 2` queue), empty/unsupported input notices.
  - `birth.json` — Birth detail prompts, partial/uncertainty follow-ups, city disambiguation prompts, readback/confirmation prompts, post-confirm edit notices, chart reuse/regeneration/failure messages, family profile messages.
  - `payments.json` — Entitlement/paywall offers, pack selection, anti-spam warm non-link reply, precautionary credit notice & cancel, UTR claim prompts/success/duplicate/invalid errors, payment confirmed & credits released notices, refund/reversal notices.
  - `probing.json` — Legacy welcome/greeting, free & paid probe questions (including `delayed_flow_use_case.py` static paid probe, 0 LLM call), reading delivery headers/fallbacks (TTS→text fallback, error/retry notices, follow-up prompts/caps), side-talk fallback copy.

**Existing `domain/` modules to update (replace inline copy/buttons with `domain/copy/` calls, preserving exact reviewed Hinglish copy & public signatures):**
- `domain/birth_rules.py`
- `domain/crisis_gate.py`
- `domain/flows/legacy_flow.py`
- `domain/language_rules.py` (delegates button tuple construction to `domain/copy/buttons.py`, copy to `render_reply`)
- `domain/priority_gates.py`
- `domain/probing_rules.py` (delegates `build_interactive_buttons` / `precautionary_buttons` to `domain/copy/buttons.py`)

### `application/` (Use Cases & Services)

**Existing `application/` modules to update (replace inline user-facing strings and button builders with `render_reply` / `MessageKey` / `domain/copy/buttons.py`, preserving exact Hinglish output & existing behaviour):**
- `application/birth_collection_service.py` (also replaces `_readback_buttons` with `domain/copy/buttons.py`)
- `application/chart_reuse_service.py`
- `application/credits_released_use_case.py`
- `application/delayed_flow_use_case.py` (sources paid probe message from `domain/copy/` with 0 LLM call; does **not** touch `FlowStage.PAID_PROBING` yet — deferred to `C2.3a`)
- `application/payment_confirmed_use_case.py`
- `application/process_turn_use_case.py`
- `application/reading_orchestrator.py`
- `application/receive_turn_use_case.py`

### Docs / Packaging
- `services/conversation-brain/pyproject.toml` — verify hatchling includes `domain/copy/templates/*.json` automatically under `packages = ["src/conversation_brain"]` (already works for `domain/prompts/templates/*.md` in `C2.1`; adjust only if wheel test shows JSON excluded).
- `services/conversation-brain/README.md` — add a concise section documenting `domain/copy/` (mirroring `C2.1`'s `domain/prompts/` note).

### Tests (Written in Step 2 after approval, then locked via `tests_lock.py`)
- `services/conversation-brain/tests/unit/test_copy_catalog_unit.py` — covers `C2.2-01`..`C2.2-07`.
- `services/conversation-brain/tests/contract/test_copy_catalog_contract.py` — covers `C2.2-08` (JSON packaging via `importlib.resources`, pure-domain import boundaries, contract hygiene).
- Existing `services/conversation-brain/tests/` suites run unchanged for `C2.2-09`.

---

## 2. Contracts, Tables & Migrations

- **OpenAPI / HTTP contracts:** None changed.
- **Database tables / Alembic migrations:** None changed.
- **External dependencies:** None added (pure Python stdlib `enum`, `dataclasses`, `json`, `importlib.resources`, `re`).

---

## 3. Order of Work

1. Create `domain/copy/` (`__init__.py`, `catalog.py`, `buttons.py`, and the 4 empty-schema template JSONs).
2. Extract copy & button builders from the 6 `domain/` modules into `templates/*.json` + `buttons.py`, wire those 6 modules to `render_reply` / `buttons.py` preserving exact Hinglish strings.
3. Extract copy & button builders from the 8 `application/` modules into `templates/*.json` + `buttons.py`, wire those 8 modules to `render_reply` / `buttons.py` preserving exact Hinglish strings.
4. Update `services/conversation-brain/README.md` (and `pyproject.toml` only if needed for JSON packaging).
5. Run `test-runner` on new + existing `conversation-brain` tests and `make lint` (`ruff`, `mypy --strict`, `import-linter`).

---

## 4. Open Questions

None — all design decisions (`D-082`, `D-083`) are approved.

---

## 5. Deliberately Not Done in `C2.2`

- Writing reviewed Hindi or English translations (schema & Hinglish fallback are built; `hindi`/`english` slots stay ready for future reviewed copy).
- Refactoring `ProcessTurnUseCase` waterfall into `FlowNode`s, adding `StageTransitionGuard`, wiring `FlowStage.PAID_PROBING`, moving slow I/O out of `FOR UPDATE` locks, or splitting `ReadingOrchestrator` (`C2.3a`).
- Adding the opt-in `goal_guided` flow (`C2.3b`).
- Adding `InboundEvent`, `outbound_notifications`, `"ntf_"`, or `conversation-brain-worker` (`C2.4`).
- Modifying any `services/llm/` files or any locked tests (unless an unexpected direct import of a private string constant is discovered, in which case we stop and ask).
