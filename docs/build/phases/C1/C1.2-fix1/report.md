## Round 1 — FAIL

| Check | Command | Exit | Result |
| :--- | :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | 0 | PASS (`OK: 164 locked test file(s) unchanged`) |
| Ruff lint | `uv run ruff check services/messaging-gateway` | 1 | FAIL (`Found 2 errors`: 2x `E501` in locked test files) |
| Ruff format | `uv run ruff format --check services/messaging-gateway` | 0 | PASS (`76 files already formatted`) |
| Mypy strict | `uv run mypy --strict services/messaging-gateway` | 0 | PASS (`Success: no issues found in 72 source files`) |
| Import-linter | `uv run lint-imports` | 0 | PASS (`Contracts: 15 kept, 0 broken`) |
| Unit tests | `uv run pytest services/messaging-gateway/tests/unit -v` | 1 | FAIL (`2 failed, 73 passed in 1.80s`) |
| Contract tests | `uv run pytest services/messaging-gateway/tests/contract -v` | 0 | PASS (`24 passed in 1.17s`) |
| Unit+Contract w/ cov | `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract --cov=messaging_gateway.domain --cov=messaging_gateway.application --cov-report=term-missing -q` | 1 | FAIL (`2 failed, 97 passed in 2.57s`; `domain`+`application` coverage `92%`) |
| Integration tests | `uv run pytest services/messaging-gateway/tests/integration -v` | N/A | NOT RUN / unrunnable (`127.0.0.1:5433` unreachable, `errno=111`; 19 collected) |

### Round 1 Failures
1. **`C1.2-fix1#02` & `C1.2-fix1#03` (code):** `httpx.InvalidURL` inherits directly from `Exception`, not `httpx.HTTPError`. Fixed in `media.py` and `adapter.py` by catching `except (httpx.HTTPError, httpx.InvalidURL) as exc:`.
2. **`ruff check` `E501` (locked tests):**
   - `services/messaging-gateway/tests/unit/test_c1_2_fix1_unit.py:52:89` (90 > 88)
   - `services/messaging-gateway/tests/unit/test_c1_2_provider_isolation_unit.py:340:89` (92 > 88)
   Requires user approval to unlock, wrap the 2 comment lines, and re-lock.

## Round 2 — PARTIAL (All Runnable Automated Checks PASS; Integration & Human NOT RUN)

| Check | Command | Exit | Result |
| :--- | :--- | :--- | :--- |
| Test lock | `python3 .agents/scripts/tests_lock.py check` | 0 | PASS (`OK: 164 locked test file(s) unchanged`) |
| Unit tests | `uv run pytest services/messaging-gateway/tests/unit -v` | 0 | PASS (`75 passed in 1.49s`) |
| Contract tests | `uv run pytest services/messaging-gateway/tests/contract -v` | 0 | PASS (`24 passed in 0.91s`) |
| Ruff lint | `uv run ruff check services/messaging-gateway` | 0 | PASS (`All checks passed!`) |
| Ruff format | `uv run ruff format --check services/messaging-gateway` | 0 | PASS (`76 files already formatted`) |
| Ruff repo-wide | `uv run ruff check . && uv run ruff format --check .` | 0 | PASS (`All checks passed!`, `779 files already formatted`) |
| Mypy strict | `uv run mypy --strict services/messaging-gateway` | 0 | PASS (`Success: no issues found in 72 source files`) |
| Import-linter | `uv run lint-imports` | 0 | PASS (`Contracts: 15 kept, 0 broken`) |
| Integration tests | `uv run pytest services/messaging-gateway/tests/integration -v` | N/A | NOT RUN / UNRUNNABLE (`127.0.0.1:5433` unreachable; 19 collected) |
| Human check | `C1.2-fix1#08` | N/A | NOT RUN (requires Docker + Postgres) |

## Quality Review & Post-Quality Verification — PASS

Applied behaviour-preserving cleanups:
- `#5`: Added `# httpx.InvalidURL inherits from Exception, not httpx.HTTPError.` above both `except (httpx.HTTPError, httpx.InvalidURL)` clauses in `media.py` and `adapter.py`.
- `#6`: Updated `services/messaging-gateway/README.md` line 5 scope header to include `C1.2-fix1`.

Deferred findings (require behaviour change / follow-up decision):
- `#1`: `WhatsAppAdapter.mark_read_and_typing` returns `None`, so `POST /v1/activity/typing` still returns `{"sent": True}` on swallowed HTTP/non-2xx errors (out of scope per `plan.md`).
- `#2`: `retryable=not isinstance(exc, httpx.InvalidURL)` in `media.py` treats other non-retryable `httpx.HTTPError` subclasses as retryable.
- `#3`: `docker-compose.yml` does not forward `GATEWAY_WHATSAPP__TIMEOUT_SEC` into the `messaging-gateway` container (outside task scope).
- `#4`: Sibling helpers `upload_whatsapp_media_bytes` and `_post_message_payload` still catch only `httpx.TransportError`.

### Post-Quality Test Run
- Unit tests (`uv run pytest services/messaging-gateway/tests/unit -v`): **PASS** (`75 passed in 1.17s`)
- Contract tests (`uv run pytest services/messaging-gateway/tests/contract -v`): **PASS** (`24 passed in 0.72s`)
- Ruff lint & format (`uv run ruff check services/messaging-gateway && uv run ruff format --check services/messaging-gateway`): **PASS** (`76 files already formatted`)
- Mypy strict (`uv run mypy --strict services/messaging-gateway`): **PASS** (`72 source files`)
- Import-linter (`uv run lint-imports`): **PASS** (`15 kept, 0 broken`)
- Test lock (`python3 .agents/scripts/tests_lock.py check`): **PASS** (`OK: 164 locked test file(s) unchanged`)
- Integration tests (`C1.2-fix1#07`, 19 collected): **NOT RUN** (Postgres `127.0.0.1:5433` unreachable)
- Human check (`C1.2-fix1#08`): **NOT RUN** (requires Docker daemon + Postgres)

### Task Status
Set to `awaiting_commit`.

## Integration Verification (`C1.2-fix1#07`) — PASS
- Fixed stale pre-`D-065` fixture in `services/messaging-gateway/tests/integration/test_4_2_fix1_integration.py` (unlocked, updated `type`/`flow_reply` → canonical `reply_type`/`flow_response`, re-locked with user approval).
- Command: `INTERNAL_API_KEY=internal-key GATEWAY_WHATSAPP__MODE=fake uv run pytest services/messaging-gateway/tests/integration -v --tb=short`
- Result: **19 passed in 8.15s** (0 failed, 0 skipped, 0 errors).

## Marked Done by User
- Status updated to `done` in `docs/build/state.json`.
- Verified passing:
  - Unit (`75/75`), Contract (`24/24`), Ruff lint/format, Mypy strict, Import-linter (`15 kept, 0 broken`), Test lock (`164 unchanged`).
  - Integration (`C1.2-fix1#07`, `19/19`) after updating stale pre-`D-065` fixture in `test_4_2_fix1_integration.py` (with `INTERNAL_API_KEY=internal-key GATEWAY_WHATSAPP__MODE=fake`).
- E2E note (`C1.2-fix1#08`): `tests/e2e/` passed `5/10` with `.env` sourced; the other `5/10` webhook tests returned `401 INVALID_SIGNATURE` because `.env` had reverted to legacy `WHATSAPP_*` key names while the running `messaging-gateway` container held the 32-char `GATEWAY_WHATSAPP__APP_SECRET`. Run with `GATEWAY_WHATSAPP__APP_SECRET="$WHATSAPP_APP_SECRET"` or re-apply the `.env` rename to verify all `10/10`.
