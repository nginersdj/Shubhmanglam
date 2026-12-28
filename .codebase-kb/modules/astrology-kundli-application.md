---
doc: modules/astrology-kundli-application
title: Astrology Kundli Application Layer
kind: module
covers:
  - services/astrology-kundli/src/*/application/**
verified: true
---

# Astrology Kundli Application Layer

## 1. Purpose
The application package implements the use cases, command and result DTOs, quota/alert helpers, IST-to-UTC and Saturn transit helpers, and admin config validation for the astrology-kundli service. [services/astrology-kundli/src/astrology_kundli/application/__init__.py:1-1]

It coordinates domain functions and entities with ports (`AstrologyCalculationEngine`, `UnitOfWork`), `RuntimeConfigStore`, and `AlertSink` without containing HTTP routing or SQL implementations. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:57-70]

## 2. Responsibilities and behaviour
- The module validates birth inputs, builds a birth fingerprint, checks persisted snapshots for cache hits, enforces primary provider daily/monthly quotas, fails over to the backup engine, checks boundary cautions, and persists immutable Kundli snapshots. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:347-413]
- The module retrieves persisted Kundli snapshots by `kundli_id` and assembles dynamic chart data for a reference date without calling external providers. [services/astrology-kundli/src/astrology_kundli/application/get_kundli_use_case.py:40-68]
- The module resolves Indian birthplace queries through `_gazetteer` when `service_enabled` is true. [services/astrology-kundli/src/astrology_kundli/application/resolve_location_use_case.py:25-28]
- The module renders or reuses a branded North Indian Kundli PNG via `_chart_renderer` and uploads it through `_media_client`, serializing access via `get_by_id_for_update`. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:54-119]
- The module keeps `display_birth_label` strictly in memory for rendering and does not pass it to `update_chart_image` or alert context. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:66-113]
- The module serves current slow-planet transits, 30-month Jupiter/Saturn windows, and optional 48-month marriage windows using `daily_transits` for today and `_local_engine` for non-today dates and window scans. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:63-112]
- The module refreshes daily transit positions for `Jupiter`, `Saturn`, `Rahu`, and `Ketu` for an IST date, with optional pruning of rows older than `RETENTION_DAYS` (`365`). [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:32-33]
- The module atomically increments both `"daily"` and `"monthly"` quota counters and flips 75% and 90% threshold alerts at most once per period. [services/astrology-kundli/src/astrology_kundli/application/quota_and_fallback.py:11-83]
- The module validates partial admin config patches against `DEFAULT_RUNTIME_CONFIG` keys and type/range constraints. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:41-91]
- The module aggregates daily/monthly metrics (total Kundlis, cache hit rate, Prokerala calls, fallback count/rate, error rate, latest transit date) for admin reporting. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:100-153]

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `ResolveLocationCommand` | dataclass | `(query: str, state_hint: str \| None = None)` | Frozen command DTO for location resolution | [services/astrology-kundli/src/astrology_kundli/application/dto.py:12-15] |
| `GetOrCreateKundliCommand` | dataclass | `(birth_date: date \| str, birth_time: str, time_accuracy: str, latitude: float, longitude: float, timezone: str = "Asia/Kolkata", ayanamsa: str = "lahiri")` | Frozen command DTO for Kundli creation/lookup | [services/astrology-kundli/src/astrology_kundli/application/dto.py:18-26] |
| `GetKundliCommand` | dataclass | `(kundli_id: str, reference_date: date \| None = None)` | Frozen command DTO for Kundli retrieval | [services/astrology-kundli/src/astrology_kundli/application/dto.py:29-32] |
| `KundliResult` | dataclass | `(kundli_id, cache_hit, approximate_time, boundary_caution, boundary_caution_reasons, source_provider, chart_image_media_id, d1, d9, dasha, yogas_and_doshas)` | Frozen result DTO for Kundli operations | [services/astrology-kundli/src/astrology_kundli/application/dto.py:35-47] |
| `build_kundli_result` | function | `(record: KundliSnapshotRecord, chart_data: dict[str, Any], *, cache_hit: bool) -> KundliResult` | Maps persisted record and assembled chart data into `KundliResult`; sets `approximate_time` when `time_accuracy == "Approximate"` | [services/astrology-kundli/src/astrology_kundli/application/dto.py:50-69] |
| `ResolveLocationUseCase` | class | `execute(cmd: ResolveLocationCommand) -> LocationResolution` | Checks `service_enabled` then delegates to `self._gazetteer.resolve` | [services/astrology-kundli/src/astrology_kundli/application/resolve_location_use_case.py:13-28] |
| `GetOrCreateKundliUseCase` | class | `execute(cmd: GetOrCreateKundliCommand) -> KundliResult` | Fingerprint dedup, quota/failover, boundary check, snapshot persistence | [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:347-413] |
| `GetKundliUseCase` | class | `execute(cmd: GetKundliCommand) -> KundliResult` | Reads snapshot, resolves Saturn sign, assembles chart data, returns `cache_hit=True` | [services/astrology-kundli/src/astrology_kundli/application/get_kundli_use_case.py:26-68] |
| `GenerateChartImageUseCase` | class | `execute(*, kundli_id: str, display_birth_label: str \| None = None, force_regenerate: bool = False, trace_id: str) -> ChartImageResult` | Reuses existing `chart_image_media_id` unless `force_regenerate` is true; otherwise renders PNG off-loop, uploads, and updates DB | [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:23-119] |
| `GetTransitsUseCase` | class | `execute(*, kundli_id: str, reference_date: date \| None = None, include_marriage_windows: bool = True) -> TransitsResult` | Computes current transits, 30-month windows, and optional 48-month marriage windows | [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:155-253] |
| `TRANSIT_PLANETS` | const | `tuple[str, ...]` | `("Jupiter", "Saturn", "Rahu", "Ketu")` | [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:32-32] |
| `RETENTION_DAYS` | const | int | `365` | [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:33-33] |
| `serialize_transit_positions` | function | `(snapshot: RawTransitSnapshot) -> dict[str, Any]` | Serializes `TRANSIT_PLANETS` keyed by lowercase planet name with rounded `longitude`, `sign`, `sign_number`, `degree_in_sign`, and `is_retrograde` | [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:36-52] |
| `RefreshDailyTransitsUseCase` | class | `execute(target_date_ist: date \| None = None, *, prune_old: bool = False, ayanamsa: str = "lahiri") -> dict[str, Any]` | Refreshes and upserts daily transit cache with quota/failover and optional pruning | [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:141-261] |
| `RefreshDailyTransitsUseCase.prune_older_than` | method | `(cutoff_date: date) -> int` | Deletes `daily_transit_cache` rows strictly older than `cutoff_date` | [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:263-268] |
| `increment_both_periods` | function | `(uow: UnitOfWork, *, daily_key: str, monthly_key: str, provider_name: str, call_delta: int = 0, error_delta: int = 0, fallback_delta: int = 0) -> tuple[QuotaCounterRecord, QuotaCounterRecord]` | Increments both `"daily"` and `"monthly"` quota counters for `provider_name` | [services/astrology-kundli/src/astrology_kundli/application/quota_and_fallback.py:11-38] |
| `collect_quota_threshold_alerts` | function | `(uow: UnitOfWork, *, period_type: str, period_key: str, provider_name: str, call_count: int, limit: int) -> list[AlertPayload]` | Returns warning alerts for 75% and 90% thresholds when `mark_alert_sent` flips true | [services/astrology-kundli/src/astrology_kundli/application/quota_and_fallback.py:41-83] |
| `ist_to_utc` | function | `(target_date: date, hour: int = 0, minute: int = 0, second: int = 0) -> datetime` | Converts IST wall-clock date/time to `UTC` `datetime` | [services/astrology-kundli/src/astrology_kundli/application/saturn_transit.py:18-33] |
| `resolve_saturn_transit_sign` | function | `(*, target_date: date, uow_factory: Callable[[], UnitOfWork], local_engine: AstrologyCalculationEngine, ayanamsa: str = "lahiri", check_daily_cache: bool = True) -> int` | Resolves Saturn's 1-indexed sidereal sign from daily cache (if enabled and present) or `local_engine` | [services/astrology-kundli/src/astrology_kundli/application/saturn_transit.py:36-64] |
| `validate_admin_config_patch` | function | `(patch: dict[str, Any]) -> dict[str, Any]` | Validates partial admin config patch keys and value types/ranges | [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:41-91] |
| `GetAdminMetricsUseCase` | class | `execute() -> AdminMetricsResult` | Aggregates snapshot count, quota counters, and latest transit cache date | [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:94-153] |

## 4. Data and state
- All repositories are accessed via `_uow_factory`: `uow.kundlis`, `uow.quota_counters`, and `uow.daily_transits`. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:105-111]
- `GetOrCreateKundliUseCase._persist_snapshot` constructs a `KundliSnapshotRecord` with generated ID prefix `"knd_"`, `birth_fingerprint`, birth fields, `source_provider`, `boundary_caution`, `boundary_caution_reasons`, `raw_positions_json`, and static `chart_data_json`, then calls `uow.kundlis.insert_if_absent`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:309-327]
- `GenerateChartImageUseCase` increments `record.chart_image_version`, builds `idempotency_key` as `f"chart:{record.kundli_id}:{next_version}"`, uploads `f"{record.kundli_id}.png"`, and persists via `uow.kundlis.update_chart_image`. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:73-112]
- `serialize_transit_positions` produces a dict keyed by `name.lower()` with `longitude` capped at `359.9999`, `sign`, `sign_number`, `degree_in_sign` capped at `29.9999`, and `is_retrograde`. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:36-52]
- Quota counters are keyed by `period_type`, `period_key`, and `provider_name`. [services/astrology-kundli/src/astrology_kundli/application/quota_and_fallback.py:44-46]
- `_BOOL_KEYS`, `_POSITIVE_INT_KEYS`, `_POSITIVE_FLOAT_KEYS`, and `_BOUNDARY_MODES` (`"pass-with-caution"`, `"strict"`) define the allowed schema constants for admin config validation. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:15-38]
- `GetAdminMetricsUseCase` computes `cache_hit_rate`, `fallback_rate_today`, and `provider_error_rate_today` rounded to 4 decimal places (`0.0` when denominator is `0`). [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:130-142]

## 5. Key flows

### `GetOrCreateKundliUseCase.execute`
1. Rejects with `ServiceDisabledError` if `service_enabled` is false. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:348-349]
2. Validates inputs with `validate_birth_input` and builds `fingerprint` with `build_birth_fingerprint`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:351-360]
3. Calls `_try_cache_hit`: if found, increments `"cache"` call counter for daily and monthly periods, resolves Saturn sign, assembles chart data, and returns `cache_hit=True`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:80-106]
4. Calls `_fetch_raw_snapshot`: checks whether daily or monthly primary counter `>=` limit. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:194-205]
5. If quota is exceeded and either `quota_fallback_on_cap` or `backup_engine_enabled` is false, raises `QuotaExceededError`; otherwise calls `_run_backup` with `reason="primary_quota_exceeded"`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:208-223]
6. Otherwise calls `_primary_engine.calculate_planetary_positions`: on `ProviderCalculationError`, increments primary `error_delta=1`, raises `AllProvidersFailedError` if `backup_engine_enabled` is false, or calls `_run_backup`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:225-252]
7. On primary success, increments primary `call_delta=1`, collects 75%/90% threshold alerts via `collect_quota_threshold_alerts`, commits, and emits alerts through `_alert_sink`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:257-286]
8. On backup failure in `_run_backup`, increments backup `error_delta=1`, emits critical alert category `"astrology_all_providers_failed"`, and raises `AllProvidersFailedError`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:124-150]
9. On backup success in `_run_backup`, increments backup `call_delta=1` and `fallback_delta=1`, and emits warning alert category `"astrology_provider_fallback"`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:152-177]
10. Runs `detect_boundary_cautions`; if any reasons exist and `boundary_review_mode == "strict"`, raises `BoundaryReviewError` with `code="boundary_cusp_strict"`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:387-404]
11. Calls `_persist_snapshot` using `insert_if_absent`; if newly created merges dynamic chart data, otherwise reassembles from persisted `raw_positions_json`, returning `cache_hit=not created`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:326-345]

### `GetTransitsUseCase.execute`
1. Rejects with `ServiceDisabledError` if `service_enabled` or `transits_module_enabled` is false. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:162-165]
2. Loads snapshot by `kundli_id` (or raises `KundliNotFoundError`) and rejects `ref_date < record.birth_date` with `InvalidInputError` (`code="invalid_reference_date"`). [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:167-179]
3. `_resolve_current_positions` reads `daily_transits` for `today_ist` (calling `_refresh_daily_transits.execute` on miss), or calls `_local_engine.calculate_transit_positions` directly for non-today dates. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:63-79]
4. `_build_sign_cache` samples Jupiter/Saturn signs every 7 days plus `end_date` using `asyncio.gather`, binary-searches intervals where signs change, and forward-fills intermediate days. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:91-153]
5. Sets `horizon_end` to 48 months when `include_marriage_windows` and `marriage_windows_module_enabled` are both true (otherwise 30 months), setting `partial_result` when requested but disabled. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:213-219]
6. Computes `thirty_month_windows` via `windows_from_daily_signs` and optionally `marriage_windows` via `scan_marriage_windows_48m`. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:225-242]

### `RefreshDailyTransitsUseCase.execute`
1. Converts `target_date_ist` (defaulting to current IST date) at `0, 0, 0` to UTC via `ist_to_utc`. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:149-154]
2. Checks daily/monthly primary quota counters: if exceeded and not `(quota_fallback_on_cap and backup_enabled)`, raises `AllProvidersFailedError`; otherwise calls `_run_backup`. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:173-189]
3. Calls `_primary_engine.calculate_transit_positions`: on `ProviderCalculationError`, increments error counter and either raises `AllProvidersFailedError` (backup disabled) or calls `_run_backup`. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:191-213]
4. On primary success, increments call counter and emits any newly flipped 75%/90% alerts. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:214-243]
5. Serializes positions, upserts `daily_transits`, and if `prune_old` is true deletes rows older than `transit_date - timedelta(days=RETENTION_DAYS)`. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:245-259]

### `GenerateChartImageUseCase.execute`
1. Rejects with `ServiceDisabledError` if `service_enabled` or `chart_image_module_enabled` is false. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:49-52]
2. Locks row with `uow.kundlis.get_by_id_for_update(kundli_id)`; raises `KundliNotFoundError` if missing. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:55-57]
3. Returns existing `chart_image_media_id` with `reused=True` if present and `force_regenerate` is false. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:59-64]
4. Renders PNG via `asyncio.to_thread(self._chart_renderer.render_north_indian_png, record, display_birth_label)` and uploads via `_media_client.upload_chart_image`. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:67-83]
5. On upload exception, emits error alert `"chart_image_storage_failed"` and raises `ImageStorageFailedError` without updating the snapshot. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:84-105]
6. Updates snapshot with `media_id`, `next_version`, and UTC timestamp, commits, and returns `reused=False`. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:107-119]

## 6. Dependencies
- Internal: `shared.alerts` (`AlertPayload`, `AlertSink`), `shared.config_store` (`RuntimeConfigStore`), `shared.ids` (`generate_id`). [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:8-10]
- Internal: `astrology_kundli.settings` (`DEFAULT_RUNTIME_CONFIG`). [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:13-13]
- Internal: `astrology_kundli.domain` (`chart_assembly`, `entities`, `errors`, `fingerprint`, `validation`). [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:25-49]
- Internal: `astrology_kundli.domain` (`transits`, `vedic_rules`). [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:29-36]
- Internal: `astrology_kundli.ports` (`ChartImageRenderer`, `MediaStorageClient`, `ExtendedUnitOfWork`). [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:18-20]
- Internal: `astrology_kundli.ports` (`GazetteerProvider`). [services/astrology-kundli/src/astrology_kundli/application/resolve_location_use_case.py:10-10]
- External: Python standard library only (`__future__`, `asyncio`, `collections.abc`, `datetime`, `typing`). [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:3-8]

## 7. Configuration
- `service_enabled` (bool): runtime toggle validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:15-17]
- `backup_engine_enabled` (bool): runtime toggle validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:18-18]
- `quota_fallback_on_cap` (bool): runtime toggle validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:19-19]
- `transits_module_enabled` (bool): runtime toggle validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:20-20]
- `marriage_windows_module_enabled` (bool): runtime toggle validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:21-21]
- `chart_image_module_enabled` (bool): runtime toggle validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:22-22]
- `prokerala_timeout_seconds`, `prokerala_daily_limit`, `prokerala_monthly_limit` (int >= 1): positive integer keys validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:25-31]
- `planet_cusp_degrees`, `ascendant_cusp_degrees` (float > 0): positive float keys validated in admin config. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:32-37]
- `boundary_review_mode`: must be `"pass-with-caution"` or `"strict"`. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:76-82]
- `primary_provider` (non-empty str): validated in `validate_admin_config_patch`. [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:83-89]

## 8. Errors and edge cases handled
- `ServiceDisabledError` raised when `service_enabled` or `transits_module_enabled` is false. [services/astrology-kundli/src/astrology_kundli/application/get_transits_use_case.py:162-165]
- `KundliNotFoundError` raised when the requested snapshot does not exist. [services/astrology-kundli/src/astrology_kundli/application/get_kundli_use_case.py:47-48]
- `QuotaExceededError` raised by `GetOrCreateKundliUseCase` when quota cap is hit without fallback enabled. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:210-216]
- `AllProvidersFailedError` raised when quota cap is hit without fallback in `RefreshDailyTransitsUseCase` or when calculation providers fail. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:178-182]
- `BoundaryReviewError` raised in `GetOrCreateKundliUseCase` under `"strict"` mode with `code="boundary_cusp_strict"`. [services/astrology-kundli/src/astrology_kundli/application/get_or_create_kundli_use_case.py:398-404]
- `ImageStorageFailedError` raised in `GenerateChartImageUseCase` on any upload exception after emitting alert `"chart_image_storage_failed"`. [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:84-105]
- `InvalidInputError` raised by `validate_admin_config_patch` (`unknown_config_key`, `invalid_config_value`). [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:45-89]
- NOT_IN_CODE: retry loops, backoff, or rate limiting inside the application layer. searched: `grep.py "retry|backoff|sleep|rate_limit|throttle" --path services/astrology-kundli/src/astrology_kundli/application/`

## 9. Tests
- `services/astrology-kundli/tests/unit/test_kundli_use_case.py` [services/astrology-kundli/tests/unit/test_kundli_use_case.py:1-1]:
  - `test_2_1a_10_provider_failover_and_alerts` [services/astrology-kundli/tests/unit/test_kundli_use_case.py:240-240]
  - `test_2_1a_11_prokerala_quota_thresholds_and_cap_policy` [services/astrology-kundli/tests/unit/test_kundli_use_case.py:324-324]
  - `test_2_1a_12_boundary_caution_pass_with_caution_and_strict` [services/astrology-kundli/tests/unit/test_kundli_use_case.py:380-380]
- `services/astrology-kundli/tests/unit/test_transits_and_renderer.py` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:1-1]:
  - `test_2_2_1_shared_daily_transit_cache_zero_extra_prokerala_calls` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:166-166]
  - `test_2_2_2_non_today_reference_date_uses_swisseph_no_cache_overwrite` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:275-275]
  - `test_2_2_3_thirty_month_jupiter_saturn_windows_precision` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:387-387]
  - `test_2_2_6_include_marriage_windows_false` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:523-523]
  - `test_2_2_7_marriage_windows_module_disabled_partial_result` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:561-561]
  - `test_2_2_8_transits_module_disabled_503_core_unaffected` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:602-602]
  - `test_2_2_9_transits_invalid_reference_date_and_unknown_kundli` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:639-639]
  - `test_2_2_13_chart_image_module_disabled_503_and_unknown_404` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:753-753]
  - `test_2_2_22_startup_warm_failure_non_fatal_and_prune_365d` [services/astrology-kundli/tests/unit/test_transits_and_renderer.py:806-806]
- `services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:1-1]:
  - `test_2_2_11_chart_image_create_reuse_and_force_regenerate` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:132-132]
  - `test_2_2_12_media_storage_failure_502_alert_and_snapshot_unchanged` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:223-223]
  - `test_2_2_14_concurrent_chart_image_serialized_single_upload` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:309-309]
  - `test_2_2_15_display_birth_label_never_persisted_or_logged` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:360-360]
  - `test_2_2_16_quota_cap_without_fallback_returns_429` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:419-419]
  - `test_2_2_17_quota_cap_with_fallback_uses_swisseph_and_alerts` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:480-480]
  - `test_2_2_18_quota_threshold_alerts_75_and_90_deduplicated` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:533-533]
  - `test_2_2_19_admin_pause_disables_all_5_endpoints_and_hides_secrets` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:578-578]
  - `test_2_2_20_admin_metrics_accuracy` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:660-660]
  - `test_2_2_21_refresh_daily_transits_healthy_and_fallback` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:705-705]
  - `test_2_2_25_real_media_storage_upload_and_reuse` [services/astrology-kundli/tests/integration/test_transits_image_admin_integration.py:789-789]

## 10. Unknowns and gaps
- UNKNOWN: Default values of keys in `DEFAULT_RUNTIME_CONFIG` (defined outside this shard in `astrology_kundli.settings`). [services/astrology-kundli/src/astrology_kundli/application/admin_use_case.py:13-13]
- UNKNOWN: Concrete implementation details of `render_north_indian_png` and `upload_chart_image` (defined outside this shard). [services/astrology-kundli/src/astrology_kundli/application/generate_chart_image_use_case.py:67-83]
- UNKNOWN: `RefreshDailyTransitsUseCase.execute` does not check `service_enabled` or `transits_module_enabled` (unlike `GetTransitsUseCase`); whether callers gate it externally is outside this shard. [services/astrology-kundli/src/astrology_kundli/application/refresh_daily_transits_use_case.py:141-162]
