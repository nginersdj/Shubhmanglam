# Task C4.4 — Plan: Decompose `bootstrap.py::build_container`

- **Change:** `CHG-004` (`docs/build/changes/CHG-004/change.md`)
- **Decision:** `D-095` (`docs/tech/DECISIONS.md`)
- **Cases:** `docs/build/phases/C4/C4.4/cases.md` (`C4.4-01`..`C4.4-08`)
- **Acceptance tests (`dag.json`):** `CHG-004#1`, `CHG-004#2`, `CHG-004#4` (plus `CHG-004#3` hygiene guard)
- **Dependency status:** `C4.1`, `C4.2`, and `C4.3` are `awaiting_commit` in the shared working tree (24 locked golden files from `C4.1`; 5 source files modified across `C4.2`–`C4.3`: `media_storage_client.py`, `repositories.py`, `rules.py`, `state_machine.py`, `ports/repositories.py`; 3 re-locked unit tests from `C4.2`). Do not touch any test files or any of those 5 source files.
- **New files / dependencies:** None (0 new source files, 0 new test files, 0 new dependencies).
- **Locked tests to unlock:** None (all 218 locked test files remain unchanged).

---

## 1. Files to Change (by layer, per `01-code-architecture.md`)

Only one file is modified in `C4.4`. Verified against the current working tree (`services/messaging-gateway/src/messaging_gateway/bootstrap.py`, currently `236` lines).

### Composition root (`bootstrap.py`)
| File | Action | Exact lines & change |
| :--- | :--- | :--- |
| `services/messaging-gateway/src/messaging_gateway/bootstrap.py` | In-place decomposition of `build_container` (`111-236`) | Add `from collections.abc import Callable` (sorted between `from __future__ import annotations` and `from dataclasses import dataclass`). Add 3 private `@dataclass(slots=True)` bundles (`_ResolvedClients`, `_WorkerStack`, `_RequestUseCases`) and 6 private helpers (`_resolve_registry_and_default_channel`, `_build_clients`, `_make_uow_factory`, `_build_worker_stack`, `_build_request_use_cases`, `_assemble_container`) placed between `build_default_adapter_registry` and `build_container`. Keep `GatewayContainer` (all 24 fields + `check_ready`), `build_default_adapter_registry`, and `build_container`'s public signature and docstring unchanged. |

### Why 3 extra private helpers (beyond the 3 named in `CHG-004/change.md`)
`code_health.py` measures function length as `end_lineno - lineno + 1` with `MAX_FUNCTION_LINES = 50`. Under `ruff format` (88-char line length), keeping only the 3 helpers listed in `CHG-004/change.md` (`_resolve_registry_and_default_channel`, `_build_clients`, `_build_worker_stack`) cannot bring `build_container` to `≤50` lines:
- `def build_container(...) -> GatewayContainer:` signature is **9 lines** (immutable public API) + 1-line docstring = `10` lines.
- `return GatewayContainer(...)` with 24 keyword arguments wraps to 1 arg/line = **26 lines** minimum.
- `engine = create_async_engine(...)` (`5L`), `session_factory` (`1L`), `config_store` (`5L`), `metrics` (`1L`), `uow_factory` (`2L`), plus the 3 wrapped helper calls (`~9L`) add **23 lines** (`10 + 26 + 23 = 59 > 50` even with zero blank lines and even if non-worker use cases were moved into `_build_worker_stack`).
- Putting `_build_request_use_cases` inline inside `_assemble_container` would likewise push `_assemble_container` to `~57 > 50` lines.

Adding private helpers `_make_uow_factory`, `_build_request_use_cases`, and `_assemble_container` (plus private `@dataclass(slots=True)` bundles matching `GatewayContainer`'s style) keeps **every** function well under `50` lines with complexity `≤2`, keeps zero new files/subfolders, and preserves all 3 named helpers from `CHG-004/change.md` verbatim.

### Exact helper design (strictly behaviour-preserving, `mypy --strict` clean)

1. **`_ResolvedClients`** (`@dataclass(slots=True)`, `6L`, no base class)
   - Fields: `alert_sink: AlertSink`, `media_storage_client: MediaStorageClient`, `voice_speech_client: VoiceSpeechClient`, `brain_client: ConversationBrainClient`.

2. **`_WorkerStack`** (`@dataclass(slots=True)`, `7L`, no base class)
   - Fields: `prune_old_records: PruneRecordsUseCase`, `fetch_voice_media: FetchVoiceMediaUseCase`, `flush_burst: FlushBurstUseCase`, `dispatch_outbox: DispatchOutboxUseCase`, `worker_runner: GatewayWorkerRunner`.

3. **`_RequestUseCases`** (`@dataclass(slots=True)`, `11L`, no base class)
   - Fields: `ingest_webhook: IngestWebhookUseCase`, `send_message: SendMessageUseCase`, `show_activity: ShowActivityUseCase`, `check_reachability: CheckReachabilityUseCase`, `get_config: GetConfigUseCase`, `get_metrics: GetMetricsUseCase`, `patch_config: PatchConfigUseCase`, `manage_blocklist: ManageBlocklistUseCase`, `manage_allowlist: ManageAllowlistUseCase`.

4. **`_resolve_registry_and_default_channel(settings: GatewaySettings, adapter_registry: ChannelAdapterRegistryPort | None) -> tuple[ChannelAdapterRegistryPort, str]`** (`12L`, C901 `2`)
   - Moves lines `121-127` verbatim:
     - `registry = adapter_registry or build_default_adapter_registry()`
     - `default_channel = settings.default_channel.strip() or "whatsapp"` (`D-080`; `"whatsapp"` stays strictly in `bootstrap.py`)
     - `if not registry.contains(default_channel): raise ValueError(...)` (exact message preserved)
     - `return registry, default_channel`

5. **`_build_clients(settings: GatewaySettings, media_storage_client: MediaStorageClient | None, voice_speech_client: VoiceSpeechClient | None, brain_client: ConversationBrainClient | None, alert_sink: AlertSink | None) -> _ResolvedClients`** (`25L`, C901 `1`)
   - Moves lines `142-154` verbatim, preserving lazy `or` short-circuiting so injected fakes never construct real HTTP clients or alert sinks.

6. **`_make_uow_factory(session_factory: async_sessionmaker[AsyncSession]) -> Callable[[], SqlAlchemyGatewayUnitOfWork]`** (`5L`, C901 `1`)
   - Wraps the exact 2-line closure from lines `156-157`:
     ```python
     def uow_factory() -> SqlAlchemyGatewayUnitOfWork:
         return SqlAlchemyGatewayUnitOfWork(session_factory)


     return uow_factory
     ```
   - `C4.1-33b` (golden integration test on Postgres `:5433`) continues to exercise `SqlAlchemyGatewayUnitOfWork(session_factory)`.

7. **`_build_worker_stack(uow_factory: Callable[[], SqlAlchemyGatewayUnitOfWork], registry: ChannelAdapterRegistryPort, clients: _ResolvedClients, config_store: RuntimeConfigStore, metrics: GatewayMetrics) -> _WorkerStack`** (`41L`, C901 `1`)
   - Constructs `prune_old_records`, `fetch_voice_media`, `flush_burst`, `dispatch_outbox`, and `worker_runner` with the exact original arguments from lines `173-199`, returning `_WorkerStack(...)`.

8. **`_build_request_use_cases(uow_factory: Callable[[], SqlAlchemyGatewayUnitOfWork], registry: ChannelAdapterRegistryPort, clients: _ResolvedClients, config_store: RuntimeConfigStore, default_channel: str, metrics: GatewayMetrics) -> _RequestUseCases`** (`38L`, C901 `1`)
   - Constructs `ingest_webhook`, `send_message`, `show_activity`, `check_reachability`, `get_config`, `get_metrics`, `patch_config`, `manage_blocklist`, and `manage_allowlist` with the exact original arguments from lines `160-172` and `213-235`, returning `_RequestUseCases(...)`. (None of these constructors perform I/O or mutate shared state in `__init__`.)

9. **`_assemble_container(settings: GatewaySettings, engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], config_store: RuntimeConfigStore, registry: ChannelAdapterRegistryPort, clients: _ResolvedClients, metrics: GatewayMetrics, worker_stack: _WorkerStack, request_use_cases: _RequestUseCases) -> GatewayContainer`** (`37L`, C901 `1`)
   - Returns `GatewayContainer(...)` passing all 24 fields by keyword directly from the parameters and bundles.

10. **`build_container(...) -> GatewayContainer`** (public signature & docstring unchanged; `46L`, C901 `1`; baseline `126L`)
    - Calls `_resolve_registry_and_default_channel(settings, adapter_registry)` (`3L`).
    - Creates `engine = create_async_engine(settings.database_url, pool_pre_ping=True, connect_args={"timeout": 5})` (`5L` — keeps `connect_args={"timeout": 5}` verbatim for `test_4_2_fix1_10_bootstrap_db_connect_timeout_is_5`).
    - Creates `session_factory = async_sessionmaker(engine, expire_on_commit=False)` (`1L`).
    - Creates `config_store = RuntimeConfigStore(PostgresConfigRepository(engine, table_name="service_config"), DEFAULT_SERVICE_CONFIG, ttl_seconds=30.0)` (`5L`).
    - Calls `_build_clients(settings, media_storage_client, voice_speech_client, brain_client, alert_sink)` (`3L`).
    - Calls `uow_factory = _make_uow_factory(session_factory)` (`1L`).
    - Creates `metrics = GatewayMetrics()` (`1L`).
    - Calls `_build_worker_stack(uow_factory, registry, clients, config_store, metrics)` (`3L`).
    - Calls `_build_request_use_cases(uow_factory, registry, clients, config_store, default_channel, metrics)` (`3L`).
    - Returns `_assemble_container(settings, engine, session_factory, config_store, registry, clients, metrics, worker_stack, request_use_cases)` (`11L`).

**Projected `bootstrap.py` size:** `~357` lines (well below the `400`-line `big_file` limit; max function length `46L ≤ 50`; max C901 complexity `2 ≤ 10`; 0 new `unused`, `test_only`, `stub_class`, `noop`, or `duplicate` findings).

### Unchanged layers & files
- `api/`, `application/`, `domain/`, `ports/`, `adapters/`, `worker/`, `main.py`, `settings.py`.
- All 5 `src/` files modified by `C4.2`–`C4.3` (`adapters/clients/media_storage_client.py`, `adapters/db/repositories.py`, `domain/rules.py`, `domain/state_machine.py`, `ports/repositories.py`).
- All files under `services/messaging-gateway/tests/` (including all 24 `C4.1` locked golden files and all 3 `C4.2` re-locked unit test files).

---

## 2. Contracts, Tables, Migrations & Boundary Impact

- **OpenAPI / event contracts (`docs/tech/contracts/`):** None touched (`CHG-004#3`).
- **Database tables / ORM models / Alembic migrations (`services/messaging-gateway/alembic/versions/`):** None touched (`CHG-004#3`).
- **Layer & provider-isolation boundaries (`D-011`, `D-012`, `D-077`, `D-080`, `REQ-MSG-028`):** Only new import is stdlib `collections.abc.Callable`. `bootstrap.py` remains the sole file outside `adapters/providers/whatsapp/` that references `"whatsapp"` and calls `build_whatsapp_adapter()`. `import-linter` (with `allow_indirect_imports = true` from `D-080`) and `test_c1_2_provider_isolation_unit.py` stay satisfied.
- **Public API / callers:** `git grep` confirms `build_container` is called only by `main.py:27` and `tests/contract/test_c1_2_webhooks_and_config_contract.py:258`; signature, defaults, exceptions (`ValueError` on unregistered `DEFAULT_CHANNEL`, `GATEWAY_WHATSAPP__MODE=real` fail-fast), and `GatewayContainer` fields are completely unchanged.
- **Source-text unit test check:** `tests/unit/test_4_2_fix1_unit.py:531` asserts `'connect_args={"timeout": 5}' in text or '"timeout": 5' in text` on `bootstrap.py`; preserved verbatim in `build_container`.

---

## 3. Order of Work

1. **Test-file step (`approved` → `tests_written`):**
   - None. Per `C4.4/cases.md`, unlock zero tests and create zero new test files.
2. **Implementation (`tests_written` → `testing`):**
   - Record `base_commit` (`git rev-parse HEAD`) in `docs/build/state.json`.
   - Edit `services/messaging-gateway/src/messaging_gateway/bootstrap.py` to add `from collections.abc import Callable`, the 3 private dataclasses, and the 6 private helpers, and simplify `build_container` as specified in §1.
3. **Verification (`test-runner`, covering `C4.4-01`..`C4.4-08`):**
   - `C4.4-01`: `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` (`RECORD_GOLDEN` unset; expect `19 passed` incl. `C4.1-29`, `C4.1-32`, `C4.1-37`).
   - `C4.4-02`: `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` (`GATEWAY_WHATSAPP__MODE=fake`, `RECORD_GOLDEN` unset, isolated Postgres `:5433`; report honestly as unrunnable if Postgres is unavailable).
   - `C4.4-03`: `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` (expect `118 passed` incl. `test_c1_2_provider_isolation_unit.py` and `test_4_2_fix1_10_bootstrap_db_connect_timeout_is_5`).
   - `C4.4-04`: `python3 .agents/skills/change/scripts/code_health.py services/messaging-gateway/src --baseline docs/build/changes/CHG-004/baseline.json --require services/messaging-gateway/src/messaging_gateway/bootstrap.py::build_container` (expect exit `0`, `PASSED`, `build_container` removed from `long_function`, no new findings in any category, `unused` stays `0`, `test_only` stays `1`).
   - `C4.4-05`: Inspect `git diff -- services/messaging-gateway/src/messaging_gateway/bootstrap.py` and `git status --short services/messaging-gateway/src/` (only `bootstrap.py` added to the 5 existing `C4.2`–`C4.3` modified files; all 3 named helpers delegated to; no new files/subfolders; `DEFAULT_CHANNEL` empty→`"whatsapp"` resolution and registration remain strictly inside `bootstrap.py`).
   - `C4.4-06`: Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run lint-imports`, `uv run mypy services/messaging-gateway/src`, `uv run mypy .` (report honestly if the 9 pre-existing errors in locked `C4.1` files `_golden_helpers.py` and `test_chg_004_golden_contract.py` remain; 0 new errors permitted), and confirm `git diff -- docs/tech/contracts/ services/messaging-gateway/alembic/versions/` is empty.
   - `C4.4-07`: Run `python3 .agents/scripts/tests_lock.py check` (exit `0`, `218 locked test file(s) unchanged`) and check `git status --short services/messaging-gateway/tests/`.
   - `C4.4-08` *(optional in `C4.4`; mandated at `C4.14`/`C4.15`)*: `uv run pytest services/messaging-gateway/tests/integration -q` with fake/matching env if Postgres `:5433` is available; report any stopped-DB or pre-existing env-mismatch failures honestly.

---

## 4. Questions

None. The target function, the 3 named helpers (`_resolve_registry_and_default_channel`, `_build_clients`, `_build_worker_stack`), zero-test-unlock scope, and behaviour-preserving constraints are settled by `CHG-004/change.md`, `D-095`, and `C4.4/cases.md`. Adding 3 extra local private helpers (`_make_uow_factory`, `_build_request_use_cases`, `_assemble_container`) and 3 private `@dataclass(slots=True)` bundles inside `bootstrap.py` is a private-helper implementation choice (per `.agents/rules/team.md`) strictly required to satisfy `code_health.py`'s `≤50`-line limit under `ruff format` (see §1).

---

## 5. Deliberately Not Being Done

- **No edits to any test file** (including the 24 `C4.1` locked golden files, the 3 `C4.2` re-locked unit tests, and the 9 pre-existing `mypy .` errors in locked `C4.1` contract test files carried forward from `C4.2/report.md` and `C4.3/report.md`).
- **No edits to `C4.2`–`C4.3`'s 5 source files** or any other source file (`adapters/clients/` → `C4.5`, `whatsapp/*` → `C4.6`–`C4.8`, `application/*` → `C4.9`–`C4.13`, `adapters/db/repositories.py` → `C4.14`).
- **No changes to `GatewayContainer` fields/methods, `build_container` signature/defaults, `build_default_adapter_registry`, or `DEFAULT_CHANNEL` resolution** (including keeping `GatewaySettings.admin_api_key` / `internal_api_key` untouched per `CHG-004/change.md` §Out of scope #2).
- **No new files, subfolders, or dependencies** (and no `# fmt: off` formatting hacks).
- **No edits to `docs/tech/services/messaging-gateway.md`, `docs/tech/contracts/`, `services/messaging-gateway/alembic/versions/`, or `docs/build/state.json`** during planning (only `base_commit` updated during implement).
- **No deferred README fixes** (`FAKE_MEDIA_BASE_URL` default `"" -> None`, bundled for `C4.15`).
- **No git commits, pushes, or resets.**
