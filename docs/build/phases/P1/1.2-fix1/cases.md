# Task `1.2-fix1` — Test Cases

**Task:** `media-storage` Coverage Gate, Request Log Context & Hygiene Fixes  
**Phase:** `P1`  
**Depends on:** `1.2`  
**Decisions:** `D-008`, `D-010`, `D-025`, `D-035`

## Cases

| Case | Source (REQ / AT / doc section / decision) | Level | Given | When | Then |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `1.2-fix1#1` | `media-storage.md` §4.4 (`cln_<uuidv7>`), `D-008`, `D-035` | `unit` | `shared.ids.ALLOWED_PREFIXES` and `generate_id` | Call `generate_id("cln_")` and check `ALLOWED_PREFIXES` | `"cln_"` is in `ALLOWED_PREFIXES`; `generate_id("cln_")` returns a valid RFC 9562 UUIDv7 string starting with `"cln_"`; `CleanupExpiredUseCase` uses `generate_id("cln_")` directly (no `med_` prefix replacement workaround). |
| `1.2-fix1#2` | `media-storage.md` §5, §11, `00-baseline.md` §7, `D-010`, `D-035` | `contract` | Running `media-storage` ASGI app with fake storage/fetcher and captured `structlog` output | Send authenticated requests with `X-Trace-Id`, `X-Turn-Id`, and `X-Caller-Service` to `POST /v1/media` (multipart & JSON with `source_auth_header`), `GET /v1/media/{id}`, `POST /v1/media/{id}/temp-link`, `GET /v1/internal/download/{token}`, `DELETE /v1/media/{id}`, and `POST /v1/media/batch-delete` | Every route emits a structured log record containing `service="media-storage"`, `trace_id`, `turn_id`, `caller_service`, `status`, and numeric `latency_ms >= 0`; neither `source_auth_header` nor `X-Internal-Api-Key` appears in any log entry. |
| `1.2-fix1#3` | `media-storage.md` §5, `D-025`, `D-035` | `contract` | Running `media-storage` ASGI app with authenticated internal caller | Send `X-Idempotency-Key: "   "` (and `"\t\n"`) on `POST /v1/media` (multipart & JSON), `DELETE /v1/media/{id}`, and `POST /v1/media/batch-delete` | Each endpoint rejects the request with HTTP `422` and `MediaEnvelope(status="Invalid File / Limit Exceeded")`; zero files are stored and zero DB/idempotency rows are written or mutated. |
| `1.2-fix1#4` | `media-storage.md` §10, §11, `P1/verify.md`, `D-035` | `unit` | `worker/tasks.py` (`run_scheduled_cleanup_task` & `run_temp_link_hygiene_task`) with a use case raising `RuntimeError("postgresql+asyncpg://postgres:secretpass@postgres:5432/db_media")` | Execute both task wrappers with captured `structlog` output | Worker logs the error with `error_type="RuntimeError"` and does **not** leak `"secretpass"`, `"postgresql+asyncpg"`, or the raw exception string in any log field. |
| `1.2-fix1#5` | `P1/card.md` Done Criteria, `00-baseline.md` §7, `D-010`, `D-035`, `media#fix1` | `integration` | `pytest-cov` installed in root `[dependency-groups] dev` | Run `pytest --cov=media_storage.domain --cov=media_storage.application --cov-fail-under=80 services/media-storage/tests/unit services/media-storage/tests/contract` | Command exits `0` with `>= 80%` statement coverage on both `media_storage.domain` and `media_storage.application`. |
| `1.2-fix1#6` | `P1/verify.md` Human Checks, `D-010`, `D-035` | `human` | Workspace SSD remounted at `Extreme SSD1` (stale `.venv/bin/*` shebangs) | 1. Run `rm -rf .venv && uv sync`<br>2. Run `make lint`<br>3. Run `make test` | `make lint` (`ruff`, `ruff format --check`, `mypy --strict`, `lint-imports`) exits `0`; `make test` passes all P0 + P1 unit, contract, and integration tests with zero failures. |

## Proposed Locked-Test Update (Approved & Applied)
- **File:** `libs/shared/tests/unit/test_ids.py` (`shared#1`)
- **Why:** `libs/shared/tests/unit/test_ids.py` asserts `assert set(EXPECTED_PREFIXES) == ALLOWED_PREFIXES` with the 11 prefixes from P0. `media-storage.md` §4.4 requires `cln_<uuidv7>` for `cleanup_runs.run_id`, and `D-035` approves adding `"cln_"` to `ALLOWED_PREFIXES`.
- **Change:** Added `"cln_"` to `EXPECTED_PREFIXES` (12 prefixes total) via `tests_lock.py unlock` → edit → `tests_lock.py lock`.

## Locked Test Files
- `libs/shared/tests/unit/test_ids.py` (`shared#1`, `1.2-fix1#1`)
- `services/media-storage/tests/unit/test_fix1_hygiene.py` (`1.2-fix1#1`, `1.2-fix1#4`)
- `services/media-storage/tests/contract/test_fix1_logging_and_idempotency_contract.py` (`1.2-fix1#2`, `1.2-fix1#3`)
- `services/media-storage/tests/integration/test_fix1_coverage_gate.py` (`1.2-fix1#5`)
