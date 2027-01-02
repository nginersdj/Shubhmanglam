# Task C4.6 Report — Decompose `whatsapp/media.py` & `whatsapp/adapter.py`

- **Status:** `awaiting_commit`
- **Base commit:** `662fc188dcfb933a6a8cbd524a541b1ad91c0ca6`
- **Round:** 1

## Files Changed
- `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/media.py` (`147L -> 144L`; extracted `_parse_media_resolve_response`, `resolve_whatsapp_media_download` `73L -> 29L`)
- `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/adapter.py` (`276L -> 277L`; extracted `_messages_request_target` and `_parse_send_success_response`, `_post_message_payload` `53L -> 25L`, `mark_read_and_typing` `34L -> 28L`)

## Round 1 Test Results
- `python3 .agents/scripts/tests_lock.py check` → PASS (`218 locked test file(s) unchanged`)
- `uv run pytest services/messaging-gateway/tests/unit services/messaging-gateway/tests/contract -q` → PASS (`118 passed in 1.60s`)
- `uv run pytest services/messaging-gateway/tests/contract/test_chg_004_golden_contract.py -q` → PASS (`19 passed in 0.79s`)
- `uv run pytest services/messaging-gateway/tests/integration/test_chg_004_golden_integration.py -q` → PASS (`2 passed in 1.12s`, run outside sandbox)
- `code_health.py --require whatsapp/media.py::resolve_whatsapp_media_download --require whatsapp/adapter.py::WhatsAppAdapter._post_message_payload` → PASS (`long_function: 20 -> 14`, `complex: 10 -> 9`, `unused: 5 -> 0`)
- `uv run ruff check .` / `ruff format --check .` / `lint-imports` / `mypy services/messaging-gateway/src` → PASS
- Pre-existing finding (from `C4.1`, uncommitted): `uv run mypy .` reports 9 typing errors in locked `_golden_helpers.py` and `test_chg_004_golden_contract.py`.
- Not run: full 21-test integration suite (gated at `C4.14`/`C4.15`).

## Quality Review Summary
- Verdict: `PASSED` — `resolve_whatsapp_media_download` `73L -> 29L`, `_post_message_payload` `53L -> 25L`, `code_health.py PASSED`, zero regressions or new risks.
- Pre-existing risks carried forward (0 introduced by `C4.6`): (1) `http_429 -> retryable=False` in `media.py:68` (matches golden snapshot); (2) narrow `httpx.TransportError` catch in `adapter.py:159` & `media.py:120`; (3) `_acquire_client` ignores `timeout_sec` on injected client & unpooled client per call; (4) unescaped `provider_media_id` URL interpolation in `media.py:39`; (5) empty-2xx/whitespace/non-2xx warning-log inconsistencies.
- Cleanups/docs deferred: `_MIME_EXT_MAP` hoist, URL/Bearer repetition, `README.md:54/61` `FAKE_MEDIA_BASE_URL` default `"" -> None` (`C4.15`).

## Human Checks
None (`C4.15`).
