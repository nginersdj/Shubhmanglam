# Task C4.5 — Plan: Consolidate HTTP Helpers & Decompose `adapters/clients/`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.5/cases.md` (`C4.5-01`..`C4.5-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`–`C4.4` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 6 unique `src/` files modified across `C4.2`–`C4.4`: `adapters/clients/media_storage_client.py`, `adapters/db/repositories.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`; 3 re-locked unit test files from `C4.2`). Do not touch any test file or any of the other 5 modified `src/` files.
- **Deferred cleanup included:** `C4.2` quality-review cleanup (`docs/build/phases/C4/C4.2/report.md`) in `media_storage_client.py` — restore a bounded 2-attempt loop (`for attempt in range(2):`) and drop dead initial `last_error = "download_failed"`.
- **New files / dependencies:** None (0 new source files, 0 new subfolders, 0 new test files, 0 new dependencies).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only the 4 existing client implementation modules under `services/messaging-gateway/src/messaging_gateway/adapters/clients/` change. Verified against the current working tree (`code_health.py`: `55` files, `7166` lines, `19` long functions, `9` complex functions, `0` unused, `1` test_only):

| Current Target | `baseline.json` | Current working tree | Projected after `C4.5` |
| :--- | :---: | :---: | :---: |
| `HttpMediaStorageClient.store_media_from_url` | `53L` | `53L` | `~41L`, C901 `3` |
| `HttpMediaStorageClient.download_temp_bytes` | `57L` | `54L` *(after `C4.2`)* | `~26L`, C901 `5` |
| `HttpVoiceSpeechClient.transcribe` | `58L` | `58L` | `~45L`, C901 `5` |

### Adapters layer (`adapters/clients/`)
| File | Action | Exact change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/adapters/clients/_http.py` (`46L`) | Consolidate shared helpers | Add `from collections.abc import Mapping`; widen `post_json`'s `json_body` annotation to `Mapping[str, Any]` (covariant, zero runtime change); keep `post_json` and `unpack_api_envelope` intact; add `build_internal_headers(...)` and `post_api_envelope(...)`. Projected: `~97L` (every function `≤26L`, C901 `≤4`). |
| `services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py` (`188L`) | Reuse `_http.py` helpers, extract `_download_attempt`, apply `C4.2` cleanup | Replace `_http` imports with `build_internal_headers`, `post_api_envelope`. Extract module-level `_download_attempt(client, url, headers) -> tuple[MediaDownloadResult, bool]`. Rewrite `store_media_from_url`, `get_temp_link`, and `download_temp_bytes` as detailed below. Keep `HttpMediaStorageClient.__init__` and all internal attribute names (`_base_url`, `_internal_api_key`, `_caller_service`, `_timeout_sec`, `_http_client`) unchanged. Projected: `~165L` (every function `≤41L`, C901 `≤5`). |
| `services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py` (`89L`) | Reuse `_http.py` helpers | Replace `_http` imports with `build_internal_headers`, `post_api_envelope`. Rewrite `transcribe` using both helpers; keep `__init__`, payload construction, and `SttResult` mapping identical. Projected: `~76L` (`transcribe` `~45L`, C901 `5`). |
| `services/messaging-gateway/src/messaging_gateway/adapters/clients/brain_client.py` (`76L`) | Reuse `build_internal_headers` only | Import `build_internal_headers` alongside existing `post_json`. Replace inline header dict in `deliver_signal` with `build_internal_headers(..., idempotency_key=event_id, turn_id=turn_id)`. Keep `post_json` and raw HTTP status handling (`2xx` ok, `4xx != 429` permanent, `429`/`5xx`/transport retryable) untouched — `deliver_signal` does not consume an `ApiResponse` envelope, so it must not call `post_api_envelope`. Projected: `~70L` (`deliver_signal` `~39L`). |

*(Note: `store_media_from_url` `~41L` and `transcribe` `~45L` are slightly above the rough `~30L` / `~35L` sketches in `CHG-004/change.md` solely due to `ruff format` 88-char multiline wrapping; both sit comfortably below the `50L` limit without adding single-use helpers.)*

### Exact Helper & Method Design (strictly behaviour-preserving, `mypy --strict` clean)

1. **`_http.py::build_internal_headers`** (`~22L`, C901 `4`)
   ```python
   def build_internal_headers(
       *,
       internal_api_key: str,
       caller_service: str,
       trace_id: str,
       idempotency_key: str | None = None,
       turn_id: str | None = None,
       json_content: bool = True,
   ) -> dict[str, str]:
       """Build standard internal service HTTP headers."""
       headers = {
           "X-Internal-Api-Key": internal_api_key,
           "X-Caller-Service": caller_service,
           "X-Trace-Id": trace_id,
       }
       if idempotency_key is not None:
           headers["X-Idempotency-Key"] = idempotency_key
       if turn_id is not None:
           headers["X-Turn-Id"] = turn_id
       if json_content:
           headers["Content-Type"] = "application/json"
       return headers
   ```
   Header parity across all 5 call sites:
   - `store_media_from_url`: `idempotency_key=idempotency_key` (`json_content=True`) → 5 identical headers.
   - `get_temp_link`: defaults (`json_content=True`) → 4 identical headers.
   - `download_temp_bytes`: `json_content=False` → 3 identical headers (`X-Internal-Api-Key`, `X-Caller-Service`, `X-Trace-Id`; preserves `D-065`, no `Content-Type` on `GET`).
   - `transcribe`: `turn_id=turn_id` (`json_content=True`) → 5 identical headers.
   - `deliver_signal`: `idempotency_key=event_id, turn_id=turn_id` (`json_content=True`) → identical 5 or 6 headers.

2. **`_http.py::post_api_envelope`** (`~24L`, C901 `2`)
   ```python
   async def post_api_envelope(
       *,
       http_client: httpx.AsyncClient | None,
       url: str,
       json_body: Mapping[str, Any],
       headers: dict[str, str],
       timeout_sec: float,
       fallback_status: str,
   ) -> tuple[str, dict[str, Any], str, str | None]:
       """POST JSON and unpack ApiResponse envelope, mapping transport errors."""
       try:
           resp = await post_json(
               http_client=http_client,
               url=url,
               json_body=json_body,
               headers=headers,
               timeout_sec=timeout_sec,
           )
       except (httpx.TimeoutException, httpx.NetworkError) as exc:
           return (
               fallback_status,
               {},
               fallback_status,
               f"transport_error:{type(exc).__name__}",
           )
       return unpack_api_envelope(resp, fallback_status=fallback_status)
   ```
   - `store_media_from_url`: `url=f"{self._base_url}/v1/media"`, `timeout_sec=self._timeout_sec` (`35.0` default, 0 retries), `fallback_status="Storage Unavailable"`.
   - `get_temp_link`: `url=f"{self._base_url}/v1/media/{media_id}/temp-link"`, `json_body={}`, `timeout_sec=3.0` (kept as-is per `change.md` §Out of scope #11), `fallback_status="Storage Unavailable"`.
   - `transcribe`: `url=f"{self._base_url}/v1/stt"`, `timeout_sec=self._timeout_sec` (`190.0` default, 0 retries), `fallback_status="Provider Failed / Retry Exhausted"`.

3. **`media_storage_client.py::_download_attempt`** (`~38L`, C901 `5`)
   - Executes a single `await client.get(url, headers=headers)` and returns `tuple[MediaDownloadResult, bool]` (`(result, retryable)`):
     - `(httpx.TimeoutException, httpx.NetworkError)` → `(MediaDownloadResult(ok=False, error_code="Storage Unavailable", error_message=f"transport_error:{type(exc).__name__}"), True)`.
     - `200 <= resp.status_code < 300` → parses `Content-Type` (`split(";")[0].strip() if content_type else None`) and returns `(MediaDownloadResult(ok=True, data=resp.content, content_type=...), False)`.
     - Non-`2xx` → `retryable = resp.status_code >= 500`, returns `(MediaDownloadResult(ok=False, error_code="Storage Unavailable" if retryable else "Download Failed", error_message=f"http_{resp.status_code}"), retryable)`.
   - Never logs `url`, `headers`, or `resp.content`.

4. **`media_storage_client.py::HttpMediaStorageClient.download_temp_bytes`** (`~26L`, C901 `5`)
   - Builds headers with `build_internal_headers(..., json_content=False)`.
   - Preserves `owns_client = self._http_client is None` and `client = self._http_client or httpx.AsyncClient(timeout=3.0)` with `finally: if owns_client: await client.aclose()`.
   - Restores a literal bounded 2-attempt loop (`C4.2` quality-review cleanup), drops dead initial `last_error = "download_failed"`, and keeps the unreachable trailing `return MediaDownloadResult(...)` deleted:
     ```python
     try:
         for attempt in range(2):
             result, retryable = await _download_attempt(client, download_url, headers)
             if not retryable or attempt == 1:
                 return result
         raise RuntimeError("download retry loop exited unexpectedly")
     finally:
         if owns_client:
             await client.aclose()
     ```
     *(The trailing `raise RuntimeError(...)` satisfies `mypy --strict` return exhaustiveness on `for attempt in range(2):` without re-introducing the deleted unreachable `return MediaDownloadResult(...)` or a dead initial `last_error`.)*

5. **`media_storage_client.py::HttpMediaStorageClient.store_media_from_url`** (`~41L`, C901 `3`) & **`get_temp_link`** (`~34L`, C901 `4`)
   - Call `build_internal_headers` + `post_api_envelope`; keep exact `payload`, `timeout_sec`, `fallback_status`, and `if status == "Success":` mapping into `MediaStoreResult` / `MediaTempLinkResult`.

6. **`voice_speech_client.py::HttpVoiceSpeechClient.transcribe`** (`~45L`, C901 `5`)
   - Calls `build_internal_headers(..., turn_id=turn_id)` + `post_api_envelope`; keeps optional `language_hint` omission when `None`, `timeout_sec=self._timeout_sec` (`190.0` default), `fallback_status="Provider Failed / Retry Exhausted"`, and exact `SttResult` conversion (`float(raw_dur)` / `str(lang)` / `str(data.get("transcript", ""))`).

### Unchanged layers & files
- `adapters/clients/__init__.py` (keep module docstring as-is).
- `api/`, `application/`, `domain/`, `ports/` (incl. `ports/clients.py`), `adapters/db/`, `adapters/providers/`, `worker/`, `bootstrap.py`, `main.py`, `settings.py`.
- All 5 other `src/` files modified by `C4.2`–`C4.4` (`adapters/db/repositories.py`, `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`).
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Cross-service HTTP contract (`00-baseline.md` §4, `messaging-gateway.md` §6.1/§6.4/§6.5/§9/§10, `D-006`, `D-007`, `D-013`, `D-014`, `D-065`):**
  - Endpoints, request payloads, `ApiResponse` envelope parsing, error codes/messages (`"Storage Unavailable"`, `"Download Failed"`, `"Provider Failed / Retry Exhausted"`, `f"transport_error:{type(exc).__name__}"`, `f"http_{resp.status_code}"`, `f"invalid_json_http_{resp.status_code}"`), timeouts (`35s`/0 retries inbound store, `3s`/0 retries temp-link, `3s`/1 retry = `6s` max download, `190s`/0 retries STT, `10s`/outbox retries Brain), and `D-065` internal auth headers on `download_temp_bytes` are all unchanged.
  - Zero raw message/body/token/temp-link logging; ephemeral bytes never persisted to disk.
- **Layer & provider-isolation boundaries (`D-011`, `D-012`, `D-077`, `REQ-MSG-028`):** Only new import is stdlib `collections.abc.Mapping` in `_http.py`. Zero `"whatsapp"` literals or imports anywhere in `adapters/clients/`.
- **Callers & subclass compatibility:**
  - `git grep` confirms `post_json` and `unpack_api_envelope` are used only inside `adapters/clients/`.
  - `HttpMediaStorageClient`, `HttpVoiceSpeechClient`, and `HttpConversationBrainClient` public constructors, method signatures, and `self._base_url` attribute stay identical, keeping `_HostReachableMediaClient(HttpMediaStorageClient)` in `services/messaging-gateway/tests/integration/test_4_2_fix1_integration.py:100` untouched and working.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.5/cases.md`, unlock zero locked tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `adapters/clients/_http.py` first (add `Mapping`, `build_internal_headers`, `post_api_envelope`).
   - Edit `adapters/clients/media_storage_client.py` (extract `_download_attempt`, switch to `_http.py` helpers, restore bounded `for attempt in range(2):` loop, drop dead initial `last_error = "download_failed"`).
   - Edit `adapters/clients/voice_speech_client.py` (switch `transcribe` to `_http.py` helpers).
   - Edit `adapters/clients/brain_client.py` (switch `deliver_signal` headers to `build_internal_headers`, keep `post_json`).
3. **Verification (`test-runner`, covering `C4.5-01`..`C4.5-08`):**
   - `C4.5-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` with zero diff against locked golden JSONs).
   - `C4.5-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; report honestly as unrunnable if Postgres is unavailable).
   - `C4.5-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed`, incl. `test_4_1b_clients_signals_contract.py`, `test_4_2_fix1_unit.py`, and `test_c1_2_provider_isolation_unit.py`).
   - `C4.5-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/adapters/clients/media_storage_client.py --require services/messaging-gateway/src/messaging_gateway/adapters/clients/voice_speech_client.py` (expect exit `0`, `PASSED`, `long_function` drops `19 → 16` vs baseline `20`, `complex` stays `9` vs baseline `10`, `unused` stays `0`, `test_only` stays `1`, no new findings in any of the 4 client files).
   - `C4.5-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/adapters/clients/` and `git status --short services/messaging-gateway/src/` (confirm only the 4 `adapters/clients/` files change for `C4.5`, prior `C4.2`–`C4.4` edits remain intact, `_download_attempt` + bounded 2-attempt loop + dead `last_error` removed + trailing `return` stays deleted, timeouts/retries/`D-065`/network-error mapping preserved, zero `"whatsapp"` literals or raw-body/token logging).
   - `C4.5-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (0 new errors permitted; report honestly if the 9 pre-existing `mypy .` errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain), and verify empty `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/`.
   - `C4.5-07`: Run `python3 .agents/scripts/tests_lock.py check` (expect exit `0`, `OK: 218 locked test file(s) unchanged`) and verify `git status --short services/messaging-gateway/tests/`.
   - `C4.5-08` *(optional in `C4.5`; mandated at `C4.14` and `C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly as unrunnable/env-blocked.

---

## 4. Questions

None. All target functions, `_http.py` helper consolidation (`build_internal_headers`, `post_api_envelope`), `_download_attempt` extraction, `C4.2` cleanup (bounded 2-attempt loop, drop dead initial `last_error = "download_failed"`), zero-test-unlock scope, and behaviour-preserving constraints are settled by `CHG-004/change.md`, `D-095`, `C4.2/report.md`, and `C4.5/cases.md`. Widening `json_body` to `Mapping[str, Any]` and adding the `mypy --strict` exhaustiveness `raise RuntimeError(...)` after `for attempt in range(2):` are local implementation details inside `adapters/clients/` that do not change behaviour or contracts.

---

## 5. Deliberately Not Being Done

- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward to `C4.15` or a separate `C4.1-fix1`).
- **No edits to any source file outside `adapters/clients/`** (`whatsapp/*` → `C4.6`–`C4.8`, `application/*` → `C4.9`–`C4.13`, `adapters/db/repositories.py` and `ports/repositories.py:228` duplicate `outbox` → `C4.14`; `bootstrap.py`, `domain/rules.py`, `domain/state_machine.py` remain untouched from `C4.2`–`C4.4`).
- **No routing of `brain_client.py::deliver_signal` through `post_api_envelope`** (different response contract — raw HTTP status codes, not `ApiResponse` envelope).
- **No replacing magic `timeout=3.0` constants** in `get_temp_link` / `download_temp_bytes` or fixing temp-link alerting asymmetry (explicitly out of scope in `CHG-004/change.md` §Out of scope #11).
- **No new files, subfolders, or dependencies**, and no changes to `docs/tech/services/messaging-gateway.md` §3a (`_http.py` already existed before `C4.5`), `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, `README.md`, or `.codebase-kb/`.
- **No edits to `docs/build/state.json`** during planning (only `base_commit` recorded during implement).
- **No git commits, pushes, or resets.**
