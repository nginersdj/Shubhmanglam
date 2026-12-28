# Phase C1 — CHG-001: Messaging Gateway Provider Isolation

## Scope
Isolate all WhatsApp-specific logic, settings, webhook authentication, outbound limits, and `flow_reply` mapping inside `services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/` behind `ChannelAdapterRegistry` (`adapters/providers/registry.py`), cut over directly to `/v1/webhooks/{channel}` (`404`/`405`/`403`/`401`), align `messaging-gateway` to typed `domain/` `Interactive*Payload` models, switch env vars to `DEFAULT_CHANNEL` + `GATEWAY_WHATSAPP__*` (including `GATEWAY_WHATSAPP__FAKE_MEDIA_BASE_URL`), and update all locked gateway/E2E tests cleanly with no re-export shims (`D-077`, `REQ-MSG-028`).

## Out of scope
- Editing `services/conversation-brain/` (already calls `POST /v1/messages` over HTTP matching `messaging-gateway.yaml`).
- Adding a real second provider (mock second provider in tests proves isolation).
- Database migrations for `blocklist_entries` / `allowlist_entries` (intentionally kept as one shared table).
- Unrelated drift (`MEDIA_STORAGE_URL` vs `MEDIA_STORAGE_BASE_URL`, ignored `LOG_LEVEL` in `libs/shared`).
- Modifying `libs/shared/src/shared/auth.py`.

## Tasks in order
1. **`C1.1`** — Add `domain/` DTOs (`Interactive*Payload`, `SendMessageCommand`, `MediaResolveResult`, `MediaSourceInfo`), `ChannelAdapterRegistry`, and `adapters/providers/whatsapp/` subpackage (purely additive).
2. **`C1.2`** — Cut over `ports/providers.py`, `bootstrap.py`, `settings.py`, `api/router.py`, `domain/rules.py`, `application/`, delete old `whatsapp_adapter.py` & `fake_whatsapp_adapter.py`, add `import-linter` boundary rule, update `.env.example` / Compose / `tests/e2e/conftest.py:326` and all 12 locked gateway tests, add mock second-provider test.

## Contracts used and produced
- **Updated:** `docs/tech/contracts/api/messaging-gateway.yaml` (`/v1/webhooks/{channel}`, `404`/`405`/`403`/`401`, relaxed `channel` string, optional `channel` hint on admin blocklist/allowlist, provider-agnostic `minItems: 1` for interactive arrays).
- **Unchanged:** `conversation-brain.yaml`, `events.md`, `ownership.md`.

## Test strategy
- **Unit:** `domain/` interactive/command models, `WhatsAppAdapter` limits/errors/`MediaResolveResult`/best-effort typing, mock second provider.
- **Contract:** `/v1/webhooks/{channel}` (`404`/`405`/`403`/`401`), `POST /v1/messages` (`422` shape vs `400` adapter limits), `GATEWAY_WHATSAPP__*` + `DEFAULT_CHANNEL` config contract, static AST + `import-linter` boundary checks.
- **Integration:** Full `services/messaging-gateway/tests/integration/` suite against Postgres test DB with fakes.
- **Human:** Real-provider WhatsApp smoke check (`e2e#7`, deferred from `P10`) after `C1` merges.

## Integration points with earlier phases
- Builds on `P9` (`messaging-gateway`) and `P10` (`5.1-fix1` `tests/e2e/` fake media URL fixture).
- `tests/e2e/docker-compose.e2e.yml` and `tests/e2e/conftest.py:326` updated to `GATEWAY_WHATSAPP__*`.

## Done criteria
- All `CHG-001#1`–`CHG-001#10` and `messaging-gateway#19` pass.
- `ruff`, `mypy --strict`, `import-linter`, and full `services/messaging-gateway` pytest suite pass.
- Zero imports from `adapters/providers/whatsapp/` and zero hardcoded `"whatsapp"` channel literals outside `adapters/providers/whatsapp/` and registration in `bootstrap.py`.
- Phase verified by `phase-verifier`.
