# Task C4.3 — Plan: Decompose `domain/rules.py::validate_config_patch`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.3/cases.md` (`C4.3-01`..`C4.3-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1` and `C4.2` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 5 source files and 3 re-locked unit tests modified by `C4.2`, including `_format_utc_iso` removal in `domain/rules.py`). Do not touch any `C4.1`/`C4.2` test files or `C4.2`'s other 4 source files.
- **New files / dependencies:** None (0 new source files, 0 new test files, 0 new dependencies).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only one file is modified in `C4.3`. Line numbers verified against the current post-`C4.2` working tree (`services/messaging-gateway/src/messaging_gateway/domain/rules.py`, currently `352` lines).

### `domain/` (pure domain)
| File | Action | Exact lines & change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/domain/rules.py` | In-place decomposition of `validate_config_patch` (`169-217`) | Replace the inline loop body inside `validate_config_patch` with the 5 approved private helpers from `CHG-004/change.md` (`_validate_access_mode`, `_validate_bool_config`, `_validate_int_config`, `_validate_str_config`, `_validate_config_entry`) placed directly above `validate_config_patch`. Keep `DEFAULT_SERVICE_CONFIG` (all 18 keys), `_ALLOWED_ACCESS_MODES`, `_INT_CONFIG_MIN`, `_BOOL_CONFIG_KEYS`, `_STR_CONFIG_KEYS`, `format_utc_iso` (with `_format_utc_iso` still removed), and every other function in `domain/rules.py` untouched. |

### Exact helper design (strictly behaviour-preserving, `mypy --strict` clean)

1. **`_validate_access_mode(key: str, value: Any) -> str`**
   - If `not isinstance(value, str) or value not in _ALLOWED_ACCESS_MODES`, raise `InvalidGatewayInputError("access_mode must be 'everyone' or 'approved_only'", details={"key": key})`.
   - Return `value` (narrowed to `str`).
   - Est. size / complexity: `~8` lines, complexity `2`.

2. **`_validate_bool_config(key: str, value: Any) -> bool`**
   - If `not isinstance(value, bool)`, raise `InvalidGatewayInputError(f"{key} must be a boolean", details={"key": key})`.
   - Return `value` (narrowed to `bool`).
   - Est. size / complexity: `~8` lines, complexity `2`.

3. **`_validate_int_config(key: str, value: Any, *, minimum: int, strict: bool = False) -> int`**
   - Compute `op = ">" if strict else ">="` and `msg = f"{key} must be an integer {op} {minimum}"`.
   - First guard: `if isinstance(value, bool) or not isinstance(value, int): raise InvalidGatewayInputError(msg, details={"key": key})` (prevents `TypeError` on non-`int` comparisons and narrows `value` to `int` for `mypy --strict` `no-any-return`).
   - Second guard: `if value <= minimum if strict else value < minimum: raise InvalidGatewayInputError(msg, details={"key": key})`.
   - Return `value`.
   - Preserves exact error wording for both `stuck_voice_timeout_sec` (`strict=True, minimum=180` → `"stuck_voice_timeout_sec must be an integer > 180"`) and `_INT_CONFIG_MIN` keys (`strict=False` → `f"{key} must be an integer >= {minimum}"`).
   - Est. size / complexity: `~10` lines, complexity `4`.

4. **`_validate_str_config(key: str, value: Any) -> str`**
   - If `not isinstance(value, str) or not value.strip()`, raise `InvalidGatewayInputError(f"{key} must be a non-empty string", details={"key": key})`.
   - Return `value.strip()` (exact same trimming as original line `216`).
   - Est. size / complexity: `~8` lines, complexity `2`.

5. **`_validate_config_entry(validated: dict[str, Any], key: str, value: Any) -> None`**
   - Unknown key check: `if key not in DEFAULT_SERVICE_CONFIG: raise InvalidGatewayInputError(f"Unknown config key: {key!r}", details={"key": key})`.
   - Dispatch in exact original order (`if` / `elif`):
     - `key == "access_mode"` → `validated[key] = _validate_access_mode(key, value)`
     - `key == "stuck_voice_timeout_sec"` → `validated[key] = _validate_int_config(key, value, minimum=180, strict=True)`
     - `key in _BOOL_CONFIG_KEYS` → `validated[key] = _validate_bool_config(key, value)`
     - `key in _INT_CONFIG_MIN` → `validated[key] = _validate_int_config(key, value, minimum=_INT_CONFIG_MIN[key])`
     - `key in _STR_CONFIG_KEYS` → `validated[key] = _validate_str_config(key, value)`
   - Preserves the exact unexercised fallthrough behaviour (omitting an unmatched key without raising) instead of altering semantics.
   - Est. size / complexity: `~15` lines, complexity `7`.

6. **`validate_config_patch(updates: dict[str, Any]) -> dict[str, Any]`** (public signature & docstring unchanged)
   - Keep `if not updates: raise InvalidGatewayInputError("Config patch payload must not be empty")`.
   - Build `validated: dict[str, Any] = {}`, loop `for key, value in updates.items(): _validate_config_entry(validated, key, value)`, and `return validated`.
   - Est. size / complexity: `~9` lines, complexity `3` (baseline: `49` lines, complexity `14`; matches `CHG-004/change.md` target `~8` lines / `≤3` complexity).

**Projected `domain/rules.py` size:** `352 - 49 + ~66 ≈ 369` lines (below the `400`-line `big_file` limit; no helper exceeds `50` lines or complexity `10`).

### Unchanged layers & files
- `api/`, `application/` (`admin_use_cases.py:12,59` caller signature unchanged), `ports/`, `adapters/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`, `domain/state_machine.py`, `domain/entities.py`, `domain/errors.py`, `domain/messages.py`.
- All files touched by `C4.2` other than `domain/rules.py` (`domain/state_machine.py`, `ports/repositories.py`, `adapters/db/repositories.py`, `adapters/clients/media_storage_client.py`).
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Layer & provider-isolation boundaries (`D-011`, `D-012`, `D-077`, `REQ-MSG-028`):** `domain/rules.py` stays pure Python (no new imports; zero FastAPI, SQLAlchemy, `httpx`, `os.environ`, I/O, or `"whatsapp"` literals). `import-linter` and `test_c1_2_provider_isolation_unit.py` remain satisfied.
- **Public API / callers:** `git grep validate_config_patch services/messaging-gateway/` confirms a single caller (`application/admin_use_cases.py:59`), whose call signature `validate_config_patch(updates)` is unchanged.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.3/cases.md`, unlock zero tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/domain/rules.py` to add the 5 private helpers and simplify `validate_config_patch` as specified in §1 (leaving `C4.2`'s `_format_utc_iso` removal untouched).
3. **Verification (`test-runner`, covering `C4.3-01`..`C4.3-08`):**
   - `C4.3-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect 19 passed incl. `C4.1-32` `PATCH /v1/admin/config`).
   - `C4.3-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; report honestly as unrunnable if Postgres is unavailable).
   - `C4.3-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect 118 passed incl. `test_c1_2_provider_isolation_unit.py`).
   - `C4.3-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/domain/rules.py::validate_config_patch` (expect exit `0`, `PASSED`, `validate_config_patch` removed from `complex`, no new `big_file`/`long_function`/`complex`/`unused`/`noop`/`duplicate`, `unused` stays `0`, `test_only` stays `1`).
   - `C4.3-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/domain/rules.py` (only `C4.3` changes on top of `C4.2`'s `_format_utc_iso` removal), verify no other `src/` file changed beyond `C4.2`'s 5 files, verify `git grep _format_utc_iso services/messaging-gateway/` returns 0 matches, and confirm purity and no new files/subfolders.
   - `C4.3-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (report honestly if the 9 pre-existing errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain; 0 new errors permitted), and confirm `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` is empty.
   - `C4.3-07`: Run `python3 .agents/scripts/tests_lock.py check` (exit `0`, `218 locked test file(s) unchanged`) and check `git status --short services/messaging-gateway/tests/`.
   - `C4.3-08` *(optional in `C4.3`; mandated at `C4.14`/`C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly.

---

## 4. Questions

None. The target function, 5 helper names, zero-test-unlock scope, and behaviour-preserving constraints are fully settled by `CHG-004/change.md`, `D-095`, and `C4.3/cases.md`. Passing `validated` into `_validate_config_entry(validated, key, value)` and sharing `_validate_int_config(..., strict=...)` are local private-helper choices that preserve exact runtime behaviour and `mypy --strict` compliance while keeping `validate_config_patch` at complexity `3` (`~9` lines).

---

## 5. Deliberately Not Being Done

- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward from `C4.2/report.md`).
- **No edits to `C4.2`'s other 4 source files** or any other source file (`bootstrap.py` → `C4.4`, `adapters/clients/` → `C4.5`, `whatsapp/*` → `C4.6`–`C4.8`, `application/*` → `C4.9`–`C4.13`, `adapters/db/repositories.py` → `C4.14`).
- **No new behaviour tests** for unexercised lines (`domain/rules.py:126, 162, 236` or unknown-type fallthrough) — deferred per `CHG-004/change.md` and `C4.3/cases.md`.
- **No changes to config keys, defaults, validation order, error wording, `details` dicts, or the unmatched-key fallthrough** (strictly behaviour-preserving per `D-095`; untyped `PATCH /v1/admin/config` body remains out of scope per `CHG-004/change.md` §Out of scope #11).
- **No edits to `docs/tech/services/messaging-gateway.md`, `docs/tech/contracts/`, or `services/messaging-gateway/alembic/versions/`** (no new files, contracts, or schema changes).
- **No edits to `docs/build/state.json`** during planning (only during implement).
- **No git commits, pushes, or resets.**
