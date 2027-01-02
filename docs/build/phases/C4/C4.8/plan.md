# Task C4.8 — Plan: Decompose `whatsapp/webhook.py`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.8/cases.md` (`C4.8-01`..`C4.8-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.7` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 12 unique `src/` files modified across `C4.2`–`C4.7`: `adapters/clients/_http.py`, `adapters/clients/brain_client.py`, `adapters/clients/media_storage_client.py`, `adapters/clients/voice_speech_client.py`, `adapters/db/repositories.py`, `adapters/providers/whatsapp/adapter.py`, `adapters/providers/whatsapp/media.py`, `adapters/providers/whatsapp/payloads.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of those 12 modified `src/` files.
- **New files / dependencies:** None (0 new source files, 0 new subfolders, 0 new test files, 0 new dependencies; only stdlib `collections.abc.Iterator`).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only 1 existing adapter module under `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/` changes. Verified against the current working tree (`code_health.py`: `55` files, `7231` lines, `2` big files, `12` long functions, `6` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.8` |
| :--- | :---: | :---: | :---: |
| `whatsapp/webhook.py::_parse_interactive_payload` | `70L` (line `70`), CC `12` | `70L` (line `70`), CC `12` | `~13L`, CC `5` |
| `whatsapp/webhook.py::_parse_inbound_message` | `74L` (line `142`), CC `≤10` | `74L` (line `142`), CC `≤10` | `~19L`, CC `3` |
| `whatsapp/webhook.py::parse_whatsapp_webhook` | `39L` (line `255`), CC `16` | `39L` (line `255`), CC `16` | `~8L`, CC `2` |

### Adapters layer (`adapters/providers/whatsapp/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` (`294L`) | In-place flat decomposition of `_parse_interactive_payload`, `_parse_inbound_message`, and `parse_whatsapp_webhook`, plus shared timestamp helper | Update `from collections.abc import Mapping` → `from collections.abc import Iterator, Mapping`. Keep `_WHATSAPP_STATUS_MAP`, `normalize_whatsapp_user_id`, `verify_whatsapp_challenge`, and `verify_whatsapp_signature_headers` untouched. Extract shared `_parse_unix_timestamp` (used by `_parse_inbound_message` and `_parse_delivery_status`), 4 interactive helpers (`_parse_button_reply`, `_parse_list_reply`, `_parse_nfm_response_json`, `_parse_nfm_reply`), 2 inbound helpers (`_extract_voice_media_id`, `_parse_inbound_body_event`), and 2 webhook iteration helpers (`_iter_webhook_values`, `_parse_value_events`). Projected file length: `~320L` (well under `400L`). |

### Exact Helper Design (strictly behaviour-preserving, `mypy --strict` clean)

Note: `code_health.py` measures cyclomatic complexity via `ruff --select C901 --config lint.mccabe.max-complexity=10` (McCabe branch count; ternary `if/else` expressions count as +1, boolean `and`/`or` do not).

1. **Shared timestamp helper (called by `_parse_inbound_message` and `_parse_delivery_status`)**
   - `_parse_unix_timestamp(ts_raw: Any) -> datetime` (`~9L`, CC `3`): returns `datetime.fromtimestamp(int(ts_raw), tz=UTC)` when `ts_raw is not None`, else `datetime.now(UTC)`; catches `(TypeError, ValueError)` and returns `datetime.now(UTC)`. Exact match to lines `154–162` and `225–233`.
   - `_parse_delivery_status(status_obj: dict[str, Any], *, channel_name: str) -> NormalizedDeliveryEvent | None` (`~27L`, CC `5`): only lines `225–233` are replaced by `occurred_at = _parse_unix_timestamp(status_obj.get("timestamp"))`; all status mapping, `errors[0]` extraction (`title or message`), and `"provider_failed"` fallback stay verbatim.

2. **Interactive payload helpers (called by `_parse_interactive_payload`)**
   - `_parse_button_reply(interactive: dict[str, Any]) -> tuple[str, dict[str, Any]] | None` (`~13L`, CC `2`): extracts `interactive.get("button_reply")`, checks `isinstance(reply, dict)`, returns `(title, {"reply_type": "button_reply", "id": str(reply.get("id", "")), "title": str(reply.get("title", ""))})`. Exact match to lines `76–86`.
   - `_parse_list_reply(interactive: dict[str, Any]) -> tuple[str, dict[str, Any]] | None` (`~16L`, CC `3`): extracts `interactive.get("list_reply")`, checks `isinstance(reply, dict)`, computes `desc_str = str(description) if description is not None else None`, returns `(title, {"reply_type": "list_reply", "id": reply_id, "title": title, "description": desc_str})`. Exact match to lines `89–102`.
   - `_parse_nfm_response_json(raw_resp: Any) -> dict[str, Any]` (`~10L`, CC `5`): returns `raw_resp` if `dict`; if non-blank `str`, calls `json.loads(raw_resp)` returning `loaded` if `dict` else `{"value": loaded}`, or `{"raw": raw_resp}` on `ValueError`; otherwise `{}`. Exact match to lines `109–120`.
   - `_parse_nfm_reply(interactive: dict[str, Any]) -> tuple[str, dict[str, Any]] | None` (`~26L`, CC `5`): extracts `interactive.get("nfm_reply")`, checks `isinstance(reply, dict)`, reads `name = str(reply.get("name", ""))` and `body = str(reply.get("body", "") or "")`, parses `parsed_json = _parse_nfm_response_json(reply.get("response_json"))`, preserves the exact 3-tier `text` fallback `body if body.strip() else (name if name.strip() else json.dumps(parsed_json, sort_keys=True, separators=(",", ":")))` (note: `cases.md` summarizes this shorthand without mentioning `name`, so keep the actual code's `name` fallback verbatim), builds `{"reply_type": "flow_response", "response_json": parsed_json}` with optional `"flow_token": str(flow_token)` when `flow_token is not None`, and returns `(text, result)`. Exact match to lines `105–137`.
   - `_parse_interactive_payload(interactive: Any) -> tuple[str, dict[str, Any]] | None` (`~13L`, CC `5`): checks `isinstance(interactive, dict)`, lowercases `subtype = str(interactive.get("type", "")).lower()`, dispatches `"button_reply"` → `_parse_button_reply`, `"list_reply"` → `_parse_list_reply`, `"nfm_reply"` → `_parse_nfm_reply`, else returns `None`.

3. **Inbound message helpers (called by `_parse_inbound_message`)**
   - `_extract_voice_media_id(msg: dict[str, Any], msg_type: str) -> str | None` (`~7L`, CC `2`): extracts `media_obj = msg.get(msg_type)` and returns `str(media_obj["id"]) if isinstance(media_obj, dict) and media_obj.get("id") else None`. Exact match to lines `176–181`.
   - `_parse_inbound_body_event(msg: dict[str, Any], *, channel_name: str, normalized_sender: str, provider_message_id: str, arrived_at: datetime) -> NormalizedInboundEvent | None` (`~40L`, CC `8`): computes `(modality, text, provider_media_id, interactive_reply)` using the exact branches for `"text"`, `{"audio", "voice"}` (via `_extract_voice_media_id`, returning `None` if missing, setting `modality = "voice"`), `"interactive"` (via `_parse_interactive_payload`, returning `None` if `None`), and `{"image", "document", "video", "location", "sticker", "reaction"}` (returning `None` for any other type — preserving `CHG-004` §Out of scope #3 verbatim), then constructs and returns a **single** `NormalizedInboundEvent(...)` at the end.
     - *Why a single constructor call:* keeping 4 separate `NormalizedInboundEvent(...)` blocks inside `_parse_inbound_body_event` would push it to `~55L` (exceeding the `50L` limit once `ruff format` wraps the signature). Consolidating to one trailing return matches `NormalizedInboundEvent`'s exact defaults (`text=None`, `provider_media_id=None`, `interactive_reply=None` in `domain/entities.py:81-89`), stays comfortably under `50L` (`~40L`), and keeps McCabe CC at `8` (`≤10`).
   - `_parse_inbound_message(msg: dict[str, Any], *, channel_name: str) -> NormalizedInboundEvent | None` (`~19L`, CC `3`): validates truthy `sender` and `msg_id`, normalizes sender via `normalize_whatsapp_user_id(str(sender))` (returning `None` on `InvalidGatewayInputError`), parses `arrived_at = _parse_unix_timestamp(msg.get("timestamp"))`, and delegates to `_parse_inbound_body_event(...)`.

4. **Webhook iteration helpers (called by `parse_whatsapp_webhook`)**
   - `_iter_webhook_values(payload: dict[str, Any]) -> Iterator[dict[str, Any]]` (`~16L`, CC `8`): guards `entry` list → `dict` entries → `changes` list → `dict` changes → yields each `dict` `value`.
   - `_parse_value_events(value: dict[str, Any], *, channel_name: str) -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]` (`~21L`, CC `9`): iterates `value.get("messages")` (calling `_parse_inbound_message`) followed by `value.get("statuses")` (calling `_parse_delivery_status`), preserving exact event order and non-list/non-dict skips.
   - `parse_whatsapp_webhook(payload: dict[str, Any], *, channel_name: str = "whatsapp") -> list[NormalizedInboundEvent | NormalizedDeliveryEvent]` (`~8L`, CC `2`): loops `for value in _iter_webhook_values(payload): events.extend(_parse_value_events(value, channel_name=channel_name))` and returns `events`.

### Unchanged layers & files
- `adapters/providers/whatsapp/__init__.py`, `adapter.py`, `fake.py`, `media.py`, `payloads.py`, `settings.py`.
- `api/`, `application/`, `domain/`, `ports/`, `adapters/clients/`, `adapters/db/`, `adapters/providers/registry.py`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All 12 `src/` files modified by `C4.2`–`C4.7`.
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Public & provider-isolation contracts (`00-baseline.md` §4/§5, `01-code-architecture.md` §3, `messaging-gateway.md` §3a/§5.1/§5.2/§6.1/§7.2/§10, `REQ-MSG-002`, `REQ-MSG-005`, `REQ-MSG-009`, `REQ-MSG-014`–`REQ-MSG-020`, `REQ-MSG-028`, `D-007`, `D-024`, `D-065`, `D-077`, `D-080`, `D-095`):**
  - Exported names, signatures, event ordering, canonical `interactive_reply` shapes (incl. `nfm_reply` `body -> name -> json.dumps` fallback and optional `flow_token`), constant-time HMAC verification, challenge check, timestamp parsing, and error handling remain unchanged.
  - Zero new imports from other layers or packages (only stdlib `collections.abc.Iterator`); all WhatsApp parsing and `"whatsapp"` literals stay strictly inside `adapters/providers/whatsapp/webhook.py` (`test_c1_2_provider_isolation_unit.py` and `import-linter` unaffected).
- **Callers verified via `git grep`:**
  - `adapter.py:25-29, 73, 79, 84, 89`: imports and delegates to `normalize_whatsapp_user_id`, `parse_whatsapp_webhook`, `verify_whatsapp_challenge`, `verify_whatsapp_signature_headers`.
  - `fake.py:12-16, 57, 63, 68, 73`: imports and delegates to the same 4 functions.
  - `tests/unit/test_4_2_fix1_unit.py:30-31, 109`: imports and calls `parse_whatsapp_webhook`.
  - `_parse_interactive_payload`, `_parse_inbound_message`, `_parse_delivery_status`: internal to `webhook.py`.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.8/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` to import `Iterator` alongside `Mapping`, add `_parse_unix_timestamp`, extract the 4 interactive helpers, 2 inbound helpers, and 2 webhook iteration helpers, and update `_parse_interactive_payload`, `_parse_inbound_message`, `_parse_delivery_status`, and `parse_whatsapp_webhook` exactly as specified in §1.
3. **Verification (`test-runner`, covering `C4.8-01`..`C4.8-08`):**
   - `C4.8-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs).
   - `C4.8-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; expect `2 passed`, or report honestly as unrunnable if Postgres is unavailable).
   - `C4.8-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, incl. `test_4_1a_ingest_gating_unit.py`, `test_4_1a_webhooks_admin_contract.py`, `test_4_1b_inbound_burst_stt_unit.py`, `test_4_2_outbound_reachability_receipts_unit.py`, `test_4_2_fix1_unit.py`, `test_4_2_fix1_contract.py`, `test_c1_1_provider_isolation_unit.py`, `test_c1_2_provider_isolation_unit.py`, `test_c1_2_fix1_unit.py`, and `test_c1_2_webhooks_and_config_contract.py`).
   - `C4.8-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` (expect exit `0`, `PASSED`, `long_function` drops `12 -> 10` vs baseline `20`, `complex` drops `6 -> 4` vs baseline `10`, `big_file` stays `2`, `unused` stays `0`, `duplicate` stays `0`, `noop` stays `0`, `stub_class` stays `0`, `test_only` stays `1`, zero findings on `webhook.py` or any new helper).
   - `C4.8-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/webhook.py` and `git status --short services/messaging-gateway/src/` (confirm only `webhook.py` changes for `C4.8`, all 12 prior `C4.2`–`C4.7` `src/` edits remain intact, all 9 helpers are extracted flat inside `webhook.py`, and HMAC check, challenge check, `interactive_reply` shapes incl. `nfm_reply` `name` fallback, timestamp fallback, and out-of-scope unknown-type drop are preserved verbatim).
   - `C4.8-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.8-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.8-08` *(optional in `C4.8`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. All 3 target functions (`_parse_interactive_payload`, `_parse_inbound_message`, `parse_whatsapp_webhook`), all 9 approved helpers (including shared `_parse_unix_timestamp`), zero-test-unlock scope, and strictly behaviour-preserving constraints (including `nfm_reply`'s 3-tier `body -> name -> json.dumps` fallback and out-of-scope unknown-type drop) are settled by `CHG-004/change.md`, `D-095`, `webhook.py`, and `C4.8/cases.md`.

---

## 5. Deliberately Not Being Done

- **No fix to out-of-scope bug #3** (`CHG-004/change.md` §Out of scope #3: unknown WhatsApp inbound message types dropped before `classify_inbound_modality` fallback).
- **No removal of `nfm_reply`'s `name` fallback** (`body -> name -> json.dumps`) despite `C4.8/cases.md` summarizing it without `name` — strictly behaviour-preserving per `D-095`.
- **No changes to `normalize_whatsapp_user_id`, `verify_whatsapp_challenge`, `verify_whatsapp_signature_headers`, `_WHATSAPP_STATUS_MAP`, or delivery status error formatting.**
- **No deduplication between `_parse_button_reply` and `_parse_list_reply`** (different keys and `description` field; approved as distinct named helpers in `CHG-004/change.md` and `C4.8/cases.md`).
- **No edits to `whatsapp/adapter.py`, `whatsapp/media.py`, `whatsapp/payloads.py`, `whatsapp/fake.py`, `whatsapp/settings.py`, `whatsapp/__init__.py`, or any of the 12 `src/` files modified by `C4.2`–`C4.7`.**
- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No new files, subfolders, or third-party dependencies**, and no changes to `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `docs/tech/services/messaging-gateway.md`, `README.md`, or `.codebase-kb/`.
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
