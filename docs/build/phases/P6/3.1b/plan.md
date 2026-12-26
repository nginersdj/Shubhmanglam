# Task 3.1b — Implementation Plan (`conversation-brain` Priority Gates, Consent, Age Guards & Admin Controls)

**Phase:** P6 (`conversation-brain` Part 1: Safety, Priority Gates & Turn Queue)
**Requirements:** `REQ-CONV-006`, `REQ-CONV-008`, `REQ-CONV-009`
**Acceptance Tests:** `conversation-brain#4`, `conversation-brain#5`, `conversation-brain#6`, `conversation-brain#20`, `conversation-brain#21`, `conversation-brain#22`, `conversation-brain#25`
**Cases:** `docs/build/phases/P6/3.1b/cases.md`

---

## 1. Files to Create or Change (by Layer)

### Domain Layer (`src/conversation_brain/domain/`, pure Python, zero I/O)
- **Create `priority_gates.py`**
  - Strict-order deterministic gate evaluators matching `conversation-brain.md` §6.2 & `D-019`:
    1. `abuse_paused` → silent drop
    2. Polite human-help request (regex) → ops alert (6h cooldown) + polite reply, no pause
    3. Opt-out keywords (`stop`, `unsubscribe`, `band karo`) & same-turn auto-resume when `is_opted_out=True`
    4. Reply-mode commands (`text only`, `voice only`, `both`) → update `reply_mode`
    5. Abuse 2-strike (deterministic profanity/abuse detector, `abuse_window_hours=24`, no auto-decay of Strike 1 on normal turns; Strike 2 pauses & sends 1 handover goodbye)
    6. Sexual advances (deterministic boundary detector)
    7. Hard refusals (death prediction, pre-natal sex determination, black magic, gambling/crypto tips, medical advice, credential requests)
    8. Consent gate (`consent_status != "accepted"`: detect explicit yes button/text vs decline; hold `held_first_message` on first turn without overwriting; replay on accept; re-prompt on return after decline)
    9. Underage block check (`is_underage_blocked=True` → polite 18+ refusal)
  - Effective flow resolver: `resolve_effective_flow(user, config)` implementing `user.flow_override > tester_flow_overrides[tester_group] > default_flow` (`D-025`).
  - Gate outcome dataclass (`GateAction` / `GateDecision`) with reply text, state mutations, alert metadata, and `should_continue` / `replay_text` flags.
- **Create `birth_rules.py`**
  - Pure age calculation and guards (`evaluate_age_guard`, `filter_child_safe_topics`, `has_child_context`):
    - `<10` with child context (e.g. `"mera beta"`, `"meri beti"`, `"child"`, `"son"`, `"daughter"`) → `relationship="child"`, `is_under_12=True`
    - `<10` without child context → ask clarifying question (`"Kya yeh aapke bete/beti ke liye hai?"`), do not block
    - Self `10..17` → `is_underage_blocked=True`, polite 18+ refusal
    - `18+` → allowed
    - Child `<12` (`10..11` or `<10` child) → `is_under_12=True`; `filter_child_safe_topics(...)` strips marriage/career/money topics
- **Edit `errors.py`** (only if needed)
  - Reuse/add `UserNotFoundError(404)` and `InvalidConfigError(422)` subclasses of `shared.DomainError`.

### Ports Layer (`src/conversation_brain/ports/`)
- **Edit `clients.py`**
  - Add `MediaBatchDeleteResult` dataclass and `MediaClient` Protocol: `batch_delete(media_ids: list[str], *, idempotency_key: str, trace_id: str | None = None) -> MediaBatchDeleteResult`.
- **Edit `repositories.py`**
  - Add `delete(user_id: str) -> bool` on `UserAccountRepository`.
  - Add `list_private_audio_media_ids(user_id: str) -> list[str]` on `ChatMessageRepository` (returns distinct non-null `audio_media_id`s only — never `chart_media_id`).
  - Add `count_by_status() -> dict[str, int]` (or minimal metrics helper) on `TurnQueueRepository` / `CrisisCheckInJobRepository` for `GET /v1/admin/metrics`.

### Adapters Layer (`src/conversation_brain/adapters/`)
- **Create `clients/media_client.py`**
  - `HttpMediaClient` implementing `MediaClient` via `httpx.AsyncClient` against `media-storage.yaml` `POST /v1/media/batch-delete` with `X-Internal-Api-Key`, `X-Caller-Service="conversation-brain"`, `X-Idempotency-Key`, `X-Trace-Id`.
- **Edit `clients/fakes.py`**
  - Add `FakeMediaClient` recording `batch_delete` calls and supporting configurable error injection.
- **Edit `db/repositories.py`**
  - Implement `SqlAlchemyUserAccountRepository.delete(user_id)`, `SqlAlchemyChatMessageRepository.list_private_audio_media_ids(user_id)`, and lightweight queue/job count queries for admin metrics.

### Application Layer (`src/conversation_brain/application/`)
- **Edit `dto.py`**
  - Add typed dataclasses for `ResumeUserResult`, `UpdateRoutingResult`, `DeleteUserResult`, and admin metrics snapshot.
- **Edit `process_turn_use_case.py`**
  - Extend `_handle_claimed_turn(item)` to:
    1. Load `user_accounts` and `conversation_states` + runtime config.
    2. Evaluate `domain/priority_gates.py` in strict §6.2 order (with `clock()` passed in for deterministic 24h abuse window & 6h alert cooldown).
    3. Persist mutated flags (`abuse_paused`, `abuse_strike_count`, `abuse_last_strike_at`, `is_opted_out`, `opted_out_at`, `reply_mode`, `consent_status`, `consent_accepted_at`, `consent_declined_at`, `held_first_message`, `last_angry_alert_at`) and emit alerts via `AlertSink` when indicated.
    4. Send gate replies via `MessagingGatewayClient.send_message` with deterministic idempotency keys (`msg:<turn_id>:gate:a1`).
    5. On opt-out auto-resume or consent acceptance with `held_first_message`, immediately continue processing the returning/replayed text in the same pass (calling downstream handler hook `_continue_after_gates(user, state, text, item)`).
    6. Log structured `INFO` events with `trace_id`, `turn_id`, `user_id`, `status` — never raw `channel_user_id` or raw message text.
- **Create `admin_user_use_case.py`**
  - `AdminUserUseCase`:
    - `resume(user_id, operator_id, trace_id)`: clears `abuse_paused=False`, `abuse_strike_count=0`, `is_underage_blocked=False`; raises `404` if missing; logs audit event.
    - `update_routing(user_id, tester_group, flow_override, operator_id, trace_id)`: updates provided routing fields (`legacy` | `conv_v2` | `agent_trial` | `None`); raises `404` if missing; logs audit event.
    - `delete(user_id, operator_id, trace_id)`: fetches distinct non-null `audio_media_id`s only, deletes `user_accounts` row (cascading all `db_brain` child tables in one transaction), commits, then — **only if `len(audio_media_ids) > 0`** — calls `MediaClient.batch_delete(audio_media_ids, idempotency_key=f"del-user:{user_id}", trace_id=trace_id)` (best-effort; emits ops alert on error without failing deletion); returns `DeleteUserResult(user_id, media_deleted_count)`.

### API Layer (`src/conversation_brain/api/`)
- **Edit `schemas.py`**
  - Add `ResumeUserData`, `UpdateRoutingRequest` (`tester_group: str | None = None`, `flow_override: Literal["legacy", "conv_v2", "agent_trial"] | None = None`), `UpdateRoutingData`, `DeleteUserData`, and config/metrics DTOs.
- **Create `admin_router.py`**
  - Auth dependency enforcing `X-Admin-Api-Key` (`401` on missing/invalid) and `X-Operator-Id` (`403` on missing/blank for mutations, matching `conversation-brain.yaml` and `libs/shared/auth.py`).
  - Endpoints:
    - `POST /v1/admin/users/{user_id}/resume`
    - `PATCH /v1/admin/users/{user_id}/routing`
    - `DELETE /v1/admin/users/{user_id}`
    - `GET /v1/admin/config`
    - `PATCH /v1/admin/config` (validates known keys/types/bounds, returns `422` on invalid config, updates `RuntimeConfigStore` & invalidates 30s cache immediately)
    - `GET /v1/admin/metrics`

### Composition Root (`src/conversation_brain/`)
- **Edit `bootstrap.py`**
  - Wire `HttpMediaClient` (or injected fake in tests) using `settings.media_storage_url` and `settings.internal_api_key`.
  - Wire `AdminUserUseCase` and register `admin_router` in `main.py` / app factory.
  - Ensure `config_store` exposes/supports immediate cache invalidation and validation for `PATCH /v1/admin/config`.
- **Edit `main.py`**
  - Mount `admin_router`.

---

## 2. Contracts, Tables & Migrations Involved

- **Contracts produced:** `docs/tech/contracts/api/conversation-brain.yaml` (`/v1/admin/users/{user_id}/resume`, `/v1/admin/users/{user_id}/routing`, `/v1/admin/users/{user_id}`, `/v1/admin/config`, `/v1/admin/metrics`).
- **Contracts consumed:** `docs/tech/contracts/api/media-storage.yaml` (`POST /v1/media/batch-delete` with `X-Idempotency-Key: del-user:<user_id>` and `minItems: 1`).
- **Tables used (no new migration required):** All required columns (`abuse_paused`, `abuse_strike_count`, `abuse_last_strike_at`, `is_opted_out`, `opted_out_at`, `reply_mode`, `consent_status`, `consent_accepted_at`, `consent_declined_at`, `held_first_message`, `is_underage_blocked`, `tester_group`, `flow_override`, `last_angry_alert_at`, `chat_messages.audio_media_id`, `chat_messages.chart_media_id`, `service_config`) already exist in `0001_initial_brain_schema.py`.

---

## 3. Order of Work

1. Write tests for all approved cases (`3.1b#1`–`3.1b#20`) in a new chat (`test-design`, Step 2) and lock them via `tests_lock.py`.
2. Implement pure domain modules (`priority_gates.py`, `birth_rules.py`, `errors.py`).
3. Extend `ports/` (`clients.py`, `repositories.py`) and `adapters/` (`media_client.py`, `fakes.py`, `db/repositories.py`).
4. Implement `application/` (`dto.py`, `admin_user_use_case.py`, and gate wiring in `process_turn_use_case.py`).
5. Implement `api/` (`schemas.py`, `admin_router.py`) and wire in `bootstrap.py` + `main.py`.
6. Run `test-runner` loop (max 3 rounds) and `quality-reviewer`.

---

## 4. Open Questions

None — all design decisions are settled by `D-019`, `D-025`, `conversation-brain.md`, and `conversation-brain.yaml`.

---

## 5. Deliberately Not Being Done in `3.1b`

- Birth-detail collection, partial DOB stitching, India city disambiguation, and Kundli generation (`P7` / `3.2a`).
- Probing, reading orchestration, credit holds, TTS, paywall/UTR, and callbacks (`P7` / `3.2b`–`3.2c`).
- Legacy 6-stage + Mind Pass, Conversational v2, and Agent Trial / Shadow flow execution (`P8` / `3.3`).
- Any edits to `libs/shared/` or `services/media-storage/`.
- Any changes to existing locked `3.1a` test files.
