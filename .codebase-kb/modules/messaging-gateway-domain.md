---
doc: modules/messaging-gateway-domain
title: Messaging Gateway Domain & Ports
kind: module
covers:
  - services/messaging-gateway/src/*/domain/**
  - services/messaging-gateway/src/*/ports/**
verified: true
---

# Messaging Gateway Domain & Ports

## 1. Purpose
Pure, zero-I/O domain layer and protocol ports layer for `messaging-gateway` [services/messaging-gateway/src/messaging_gateway/domain/__init__.py:1-1]. It defines channel-neutral entities, outbound message DTOs, state enums and transition guards, business rules, domain errors, and protocols for repositories, external channel adapters, and cross-service HTTP clients [services/messaging-gateway/src/messaging_gateway/domain/messages.py:1-1] [services/messaging-gateway/src/messaging_gateway/domain/rules.py:1-1] [services/messaging-gateway/src/messaging_gateway/ports/__init__.py:1-1].

## 2. Responsibilities and behaviour
- The domain layer defines channel-neutral `@dataclass(slots=True)` entities for blocklist/allowlist entries, session state, burst buffers/items, normalized inbound/delivery events, provider send/media info, outbound messages, and outbox events [services/messaging-gateway/src/messaging_gateway/domain/entities.py:12-147].
- The domain layer defines five HTTP-mapped exceptions inheriting from `DomainError`: `InvalidGatewayInputError` (HTTP `400`, code `INVALID_INPUT`), `WebhookSignatureError` (HTTP `401`, code `INVALID_SIGNATURE`), `UnknownChannelError` (HTTP `404`, code `UNKNOWN_CHANNEL`), `WebhookChallengeForbiddenError` (HTTP `403`, code `INVALID_VERIFY_TOKEN`), and `WebhookChallengeUnsupportedError` (HTTP `405`, code `CHALLENGE_NOT_SUPPORTED`) [services/messaging-gateway/src/messaging_gateway/domain/errors.py:8-68].
- The domain layer defines channel-neutral Pydantic `BaseModel` DTOs with `ConfigDict(extra="ignore")` for outbound interactive payloads (`InteractiveButtonsPayload`, `InteractiveListPayload`, `InteractiveCtaUrlPayload`, `InteractiveFlowFormPayload` unified as `InteractivePayload` with `discriminator="subtype"`) and `SendMessageCommand`, plus the `@dataclass(slots=True)` `MediaResolveResult` [services/messaging-gateway/src/messaging_gateway/domain/messages.py:13-95].
- The state machine constrains `BurstStatus` transitions via `_BURST_TRANSITIONS` (`COMPLETED` and `FAILED` are terminal) and enforces monotonic `DeliveryStatus` advancement (`ACCEPTED` < `DELIVERED` < `READ`, with `FAILED` allowed only from `ACCEPTED` or `DELIVERED`) [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:31-68].
- Inbound gating precedence is `is_blocked` (`drop_blocked`) > `access_mode == "approved_only"` without allowlist (`drop_disallowed`) > `global_pause_enabled` for non-tester users outside `active_session_window_minutes` (`pause_notice`) > `allow` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:88-113].
- `mask_channel_user_id` returns `****` when length is `<= 4`, otherwise `***` followed by the last 4 characters [services/messaging-gateway/src/messaging_gateway/domain/rules.py:80-85].
- `should_send_notice` returns `True` when `last_sent_at is None`, `cooldown_sec <= 0`, or `now >= last_sent_at + timedelta(seconds=cooldown_sec)` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:116-127].
- `compute_burst_run_at` flushes immediately when `not burst_enabled`, `item_count >= max_items`, or a single `interactive` item arrives; otherwise it picks quiet wait by `voice_count` (`>= 2` multi-voice, `== 1` single-voice), `interactive` (normal text wait), 1–3 word text (short text wait), or normal text wait, capped at `first_item_at + timedelta(seconds=max_wait_sec)` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:130-166].
- `validate_config_patch` rejects empty patches, unknown keys, invalid `access_mode` values, `stuck_voice_timeout_sec <= 180` or booleans, non-bool flags, integer keys below `_INT_CONFIG_MIN`, and blank strings in `_STR_CONFIG_KEYS` (stripping valid strings) [services/messaging-gateway/src/messaging_gateway/domain/rules.py:169-217].
- `classify_inbound_modality` maps `text`, `voice`, `interactive` to `supported_burst`; `image`, `document`, `video`, `location` (and any unknown modality) to `unsupported_media`; and `sticker`, `reaction` to `silent_ignore` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:222-236].
- `compute_outbox_backoff_sec` computes `min(2 ** max(attempts, 1), 60)` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:239-241].
- `build_user_turn_received_envelope` and `build_delivery_updated_envelope` construct `schema_version` `"1.0"` signal envelopes with UTC ISO timestamps ending in `Z` via `format_utc_iso` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:244-245] [services/messaging-gateway/src/messaging_gateway/domain/rules.py:251-293] [services/messaging-gateway/src/messaging_gateway/domain/rules.py:325-355].
- `evaluate_reachability` computes `window_expires_at` as `last_inbound_at + timedelta(hours=session_window_hours)` when both `last_inbound_at` and `session_window_hours` are not `None`, and returns `(False, "Blocked", ...)`, `(False, "Disallowed", ...)`, `(False, "Window Closed", ...)` (when `session_window_hours is not None`), or `(True, "Window Open", ...)` in that order [services/messaging-gateway/src/messaging_gateway/domain/rules.py:296-322].
- The ports layer defines `Protocol` contracts for external HTTP clients (`MediaStorageClient`, `VoiceSpeechClient`, `ConversationBrainClient`) [services/messaging-gateway/src/messaging_gateway/ports/clients.py:63-117].
- The ports layer defines the pluggable `ChannelAdapter` provider `Protocol` and the `ChannelAdapterRegistry` lookup `Protocol` [services/messaging-gateway/src/messaging_gateway/ports/providers.py:20-76].
- The ports layer defines repository `Protocol` interfaces and unit-of-work protocols (`GatewayUnitOfWork`, `WorkerGatewayUnitOfWork`) [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:1-1] [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:197-234].

## 3. Public interface

### Domain rules & state machine
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `DEFAULT_SERVICE_CONFIG` | const | `dict[str, Any]` | Default values for all 18 runtime config keys | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:16-49] |
| `GateDecision` | type | `Literal["allow", "drop_blocked", "drop_disallowed", "pause_notice"]` | Inbound gate return type | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:77-77] |
| `ModalityClass` | type | `Literal["supported_burst", "unsupported_media", "silent_ignore"]` | Inbound modality classification return type | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:220-220] |
| `mask_channel_user_id` | function | `(channel_user_id: str) -> str` | Masks user ID to last 4 chars for logging | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:80-85] |
| `evaluate_inbound_gate` | function | `(*, is_blocked, access_mode, allowlist_entry, global_pause_enabled, active_session_window_minutes, session_state, now) -> GateDecision` | Evaluates blocklist > access_mode > global_pause | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:88-113] |
| `should_send_notice` | function | `(*, last_sent_at, now, cooldown_sec) -> bool` | Checks if notice cooldown elapsed | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:116-127] |
| `compute_burst_run_at` | function | `(*, burst_enabled, item_count, voice_count, latest_modality, latest_text, first_item_at, now, config) -> datetime` | Computes burst flush deadline with caps | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:130-166] |
| `validate_config_patch` | function | `(updates: dict[str, Any]) -> dict[str, Any]` | Validates partial admin config update | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:169-217] |
| `classify_inbound_modality` | function | `(modality: str) -> ModalityClass` | Classifies normalized inbound modality | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:227-236] |
| `compute_outbox_backoff_sec` | function | `(attempts: int) -> int` | Exponential backoff capped at `60` seconds | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:239-241] |
| `format_utc_iso` | function | `(dt: datetime) -> str` | Formats `datetime` ISO string replacing `+00:00` with `Z` | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:244-245] |
| `build_user_turn_received_envelope` | function | `(*, event_id, burst, items, occurred_at) -> dict[str, Any]` | Builds `user.turn.received` envelope | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:251-293] |
| `evaluate_reachability` | function | `(*, is_blocked, access_mode, is_allowlisted, last_inbound_at, now, session_window_hours) -> tuple[bool, str, datetime \| None]` | Checks reachability and optional session window | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:296-322] |
| `build_delivery_updated_envelope` | function | `(*, event_id, message_id, turn_id, trace_id, channel, channel_user_id, status, failure_reason, updated_at) -> dict[str, Any]` | Builds `message.delivery.updated` envelope | [services/messaging-gateway/src/messaging_gateway/domain/rules.py:325-355] |
| `BurstStatus` | enum | `StrEnum` | `COLLECTING`, `TRANSCRIBING`, `COMPLETED`, `FAILED` | [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:8-12] |
| `DeliveryStatus` | enum | `StrEnum` | `PENDING`, `ACCEPTED`, `DELIVERED`, `READ`, `FAILED`, `UNCERTAIN`, `WINDOW_CLOSED` | [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:15-22] |
| `OutboxStatus` | enum | `StrEnum` | `PENDING`, `DELIVERED`, `DEAD_LETTER` | [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:25-28] |
| `can_transition_burst` | function | `(current: BurstStatus, target: BurstStatus) -> bool` | Checks `_BURST_TRANSITIONS[current]` | [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:52-54] |
| `should_advance_delivery_status` | function | `(current: DeliveryStatus, incoming: DeliveryStatus) -> bool` | Monotonic delivery receipt guard | [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:57-68] |
| `InvalidGatewayInputError` | class | `(message: str, *, details: dict[str, object] \| None = None)` | HTTP `400`, code `INVALID_INPUT` | [services/messaging-gateway/src/messaging_gateway/domain/errors.py:8-20] |
| `WebhookSignatureError` | class | `(message: str = "Invalid webhook signature")` | HTTP `401`, code `INVALID_SIGNATURE` | [services/messaging-gateway/src/messaging_gateway/domain/errors.py:23-32] |
| `UnknownChannelError` | class | `(channel: str)` | HTTP `404`, code `UNKNOWN_CHANNEL` | [services/messaging-gateway/src/messaging_gateway/domain/errors.py:35-44] |
| `WebhookChallengeForbiddenError` | class | `(message: str = "Invalid webhook verify token")` | HTTP `403`, code `INVALID_VERIFY_TOKEN` | [services/messaging-gateway/src/messaging_gateway/domain/errors.py:47-56] |
| `WebhookChallengeUnsupportedError` | class | `(channel: str)` | HTTP `405`, code `CHALLENGE_NOT_SUPPORTED` | [services/messaging-gateway/src/messaging_gateway/domain/errors.py:59-68] |
| `InteractiveButtonItem` | class | `BaseModel` (`id`, `title`) | Button item for interactive buttons payload | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:13-16] |
| `InteractiveButtonsPayload` | class | `BaseModel` (`subtype: Literal["buttons"]`) | Interactive buttons outbound payload | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:19-25] |
| `InteractiveListItem` | class | `BaseModel` (`id`, `title`, `description`) | Row item for interactive list payload | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:28-32] |
| `InteractiveListPayload` | class | `BaseModel` (`subtype: Literal["list"]`) | Interactive list outbound payload | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:35-42] |
| `InteractiveCtaUrlPayload` | class | `BaseModel` (`subtype: Literal["cta_url"]`) | Interactive CTA URL outbound payload | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:45-52] |
| `InteractiveFlowFormPayload` | class | `BaseModel` (`subtype: Literal["flow_form"]`) | Interactive flow form outbound payload | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:55-65] |
| `InteractivePayload` | type | `Annotated[..., Field(discriminator="subtype")]` | Discriminated union of interactive payload models | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:68-74] |
| `SendMessageCommand` | class | `BaseModel` (`channel`, `channel_user_id`, `message_type`, ...) | Channel-neutral outbound send command DTO | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:77-87] |
| `MediaResolveResult` | dataclass | `(ok, retryable=False, error_code=None, source=None)` | Outcome of adapter media download resolution | [services/messaging-gateway/src/messaging_gateway/domain/messages.py:90-95] |

### Ports (Protocols & client result types)
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `MediaStoreResult` | dataclass | `(status, media_id=None, error_code=None, error_message=None)` | Outcome of `POST /v1/media` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:9-16] |
| `MediaTempLinkResult` | dataclass | `(status, download_url=None, file_type=None, error_code=None, error_message=None)` | Outcome of `POST /v1/media/{media_id}/temp-link` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:19-27] |
| `MediaDownloadResult` | dataclass | `(ok, data=None, content_type=None, error_code=None, error_message=None)` | Outcome of `GET {download_url}` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:30-38] |
| `SttResult` | dataclass | `(status, transcript=None, detected_language=None, audio_duration_sec=None, error_code=None, error_message=None)` | Outcome of `POST /v1/stt` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:41-50] |
| `BrainDeliveryResult` | dataclass | `(status_code, ok, permanent_error=False, error_message=None)` | Outcome of delivering a `SignalEnvelope` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:53-60] |
| `MediaStorageClient` | Protocol | `store_media_from_url`, `get_temp_link`, `download_temp_bytes` | Async client for `media-storage` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:63-89] |
| `VoiceSpeechClient` | Protocol | `transcribe` | Async client for `voice-speech` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:92-103] |
| `ConversationBrainClient` | Protocol | `deliver_signal` | Async client for `conversation-brain` | [services/messaging-gateway/src/messaging_gateway/ports/clients.py:106-117] |
| `ChannelAdapter` | Protocol | `channel_name`, `session_window_hours`, `normalize_user_id`, `validate_outbound`, `verify_challenge`, `verify_webhook_signature`, `parse_webhook`, `resolve_media_download`, `send_text`, `send_voice`, `send_image`, `send_interactive`, `mark_read_and_typing` | Pluggable channel adapter interface | [services/messaging-gateway/src/messaging_gateway/ports/providers.py:20-66] |
| `ChannelAdapterRegistry` | Protocol | `get`, `contains`, `list_channels` | Lookup port for registered channel adapters | [services/messaging-gateway/src/messaging_gateway/ports/providers.py:69-76] |
| `BlocklistRepository` | Protocol | `exists`, `upsert`, `remove` | Blocklist persistence contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:21-26] |
| `AllowlistRepository` | Protocol | `get`, `upsert`, `remove` | Allowlist persistence contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:29-38] |
| `SessionStateRepository` | Protocol | `get`, `upsert` | Channel session state contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:41-45] |
| `InboundDedupRepository` | Protocol | `insert_if_new`, `prune_older_than` | Inbound deduplication contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:48-52] |
| `BurstRepository` | Protocol | `acquire_user_lock`, `get_collecting_for_user`, `create_buffer`, `update_buffer`, `add_item`, `prune_older_than` | Burst buffer ingest contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:55-63] |
| `WorkerBurstRepository` | Protocol | extends `BurstRepository` + `claim_pending_voice_items`, `update_item_media_fetch`, `get_buffer_with_items`, `has_pending_voice_items`, `claim_due_bursts`, `claim_stuck_transcribing_bursts`, `update_item_transcript` | Worker burst claiming and STT contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:66-104] |
| `OutboundMessageRepository` | Protocol | `try_reserve_pending`, `get_by_idempotency_key`, `update_outcome`, `get_by_provider_message_id`, `update_delivery_status`, `prune_older_than` | Outbound message persistence contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:107-134] |
| `OutboxEventLike` | Protocol | structural fields matching outbox events | Returned by `claim_due` | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:137-156] |
| `OutboxRepository` | Protocol | `enqueue`, `claim_due`, `mark_delivered`, `mark_retry`, `mark_dead_letter`, `count_by_status`, `prune_older_than` | Transactional outbox contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:152-174] |
| `NoticeCooldownRepository` | Protocol | `get_last_sent_at`, `upsert_last_sent_at` | Notice cooldown persistence contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:177-187] |
| `ConfigRepository` | Protocol | `get_all`, `set_many` | Runtime config persistence contract | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:190-194] |
| `GatewayUnitOfWork` | Protocol | 9 repository properties + `__aenter__`, `__aexit__`, `commit`, `rollback` | Async UoW for request/use-case handlers | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:197-225] |
| `WorkerGatewayUnitOfWork` | Protocol | extends `GatewayUnitOfWork`, narrows `bursts` to `WorkerBurstRepository` | Async UoW for background workers | [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:228-234] |

## 4. Data and state
- `BlocklistEntry`: `@dataclass(slots=True)` with `id`, `channel_user_id`, `reason`, `created_at`, `created_by` (default `"system"`) [services/messaging-gateway/src/messaging_gateway/domain/entities.py:12-18].
- `AllowlistEntry`: `id`, `channel_user_id`, `is_tester` (default `False`), `note`, `created_at`, `updated_at`, `updated_by` (default `"system"`) [services/messaging-gateway/src/messaging_gateway/domain/entities.py:21-29].
- `ChannelSessionState`: `channel`, `channel_user_id`, `last_inbound_at`, `last_activity_at`, `last_inbound_provider_msg_id`, `updated_at` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:32-39].
- `BurstBuffer`: `burst_id`, `turn_id`, `channel`, `channel_user_id`, `status`, `item_count`, `voice_count`, `first_item_at`, `last_item_at`, `run_at`, `trace_id`, `stt_started_at`, `locked_until`, `failure_reason`, `created_at`, `updated_at` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:42-59].
- `BurstItem`: `id`, `burst_id`, `item_index`, `provider_message_id`, `original_modality`, `arrived_at`, `text`, `audio_media_id`, `provider_media_id`, `media_fetch_status` (default `"stored"`), `fetch_locked_until`, `audio_duration_sec`, `detected_language`, `interactive_reply_json` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:62-77].
- `NormalizedInboundEvent`: `channel`, `channel_user_id`, `provider_message_id`, `modality`, `arrived_at`, `text`, `provider_media_id`, `interactive_reply` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:80-89].
- `NormalizedDeliveryEvent`: `channel`, `provider_message_id`, `status`, `occurred_at`, `failure_reason` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:92-98].
- `ProviderSendResult`: `status`, `provider_message_id`, `failure_reason` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:101-105].
- `MediaSourceInfo`: `source_url`, `auth_header`, `mime_type` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:108-112].
- `OutboundMessage`: `message_id`, `idempotency_key`, `channel`, `channel_user_id`, `message_type`, `status`, `trace_id`, `turn_id`, `media_id`, `provider_message_id`, `used_text_fallback` (default `False`), `failure_reason`, `response_json`, `created_at`, `updated_at` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:115-131].
- `OutboxEvent`: `event_id`, `event_type`, `target_path`, `payload_json`, `trace_id`, `turn_id`, `status` (default `OutboxStatus.PENDING`), `attempts` (default `0`), `run_at`, `locked_until`, `last_error`, `created_at` [services/messaging-gateway/src/messaging_gateway/domain/entities.py:134-147].
- `InteractiveButtonItem` (`id`, `title`), `InteractiveButtonsPayload` (`subtype`, `body_text`, `header_text`, `footer_text`, `buttons`), `InteractiveListItem` (`id`, `title`, `description`), `InteractiveListPayload` (`subtype`, `body_text`, `header_text`, `footer_text`, `list_button_text`, `list_items`), `InteractiveCtaUrlPayload` (`subtype`, `body_text`, `header_text`, `footer_text`, `cta_display_text`, `cta_url`), and `InteractiveFlowFormPayload` (`subtype`, `body_text`, `header_text`, `footer_text`, `flow_id`, `flow_cta`, `flow_token`, `flow_screen`, `flow_data`) are Pydantic `BaseModel` classes with `ConfigDict(extra="ignore")`, combined into `InteractivePayload` with `Field(discriminator="subtype")` [services/messaging-gateway/src/messaging_gateway/domain/messages.py:13-74].
- `SendMessageCommand`: Pydantic `BaseModel` (`ConfigDict(extra="ignore")`) with `channel`, `channel_user_id`, `message_type` (`Literal["text", "voice", "image", "interactive"]`), `turn_id`, `text`, `media_id`, `fallback_text`, `caption`, `interactive` [services/messaging-gateway/src/messaging_gateway/domain/messages.py:77-87].
- `MediaResolveResult`: `@dataclass(slots=True)` with `ok`, `retryable` (default `False`), `error_code`, `source` (`MediaSourceInfo | None`) [services/messaging-gateway/src/messaging_gateway/domain/messages.py:90-95].

## 5. Key flows

### Burst deadline calculation (`compute_burst_run_at`)
1. Reads `burst_max_items` (default `5`) and `burst_max_wait_sec` (default `60`) from `config` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:142-143].
2. Returns `now` immediately if `not burst_enabled`, `item_count >= max_items`, or `latest_modality == "interactive" and item_count == 1` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:145-148].
3. Selects `quiet_sec`: `voice_count >= 2` -> `burst_wait_multi_voice_sec` (`34`), `voice_count == 1` -> `burst_wait_single_voice_sec` (`18`), `interactive` -> `burst_wait_normal_text_sec` (`6`), `1 <= len(latest_text.split()) <= 3` -> `burst_wait_short_text_sec` (`12`), else `burst_wait_normal_text_sec` (`6`) [services/messaging-gateway/src/messaging_gateway/domain/rules.py:150-159].
4. Returns `now` if `quiet_sec <= 0`, otherwise `min(now + timedelta(seconds=quiet_sec), first_item_at + timedelta(seconds=max_wait_sec))` [services/messaging-gateway/src/messaging_gateway/domain/rules.py:161-166].

### Delivery status monotonicity (`should_advance_delivery_status`)
1. Returns `False` if `current` is `FAILED` or `READ` [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:62-63].
2. If `incoming == DeliveryStatus.FAILED`, returns `True` only when `current` is `ACCEPTED` or `DELIVERED` [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:64-65].
3. Otherwise returns `_DELIVERY_RANK[incoming] > _DELIVERY_RANK[current]` when both are in `_DELIVERY_RANK` (`ACCEPTED: 1`, `DELIVERED: 2`, `READ: 3`), else `False` [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:45-49] [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:66-68].

## 6. Dependencies
- Internal: `shared.errors.DomainError` [services/messaging-gateway/src/messaging_gateway/domain/errors.py:5-5].
- Internal (intra-shard): `OutboxStatus` imported by entities [services/messaging-gateway/src/messaging_gateway/domain/entities.py:9-9]; `MediaSourceInfo` imported by messages [services/messaging-gateway/src/messaging_gateway/domain/messages.py:10-10]; entities and `InvalidGatewayInputError` imported by rules [services/messaging-gateway/src/messaging_gateway/domain/rules.py:8-14]; entities and message DTOs imported by provider ports [services/messaging-gateway/src/messaging_gateway/ports/providers.py:8-17]; entities imported by repository ports [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:10-18].
- External: `pydantic` (`BaseModel`, `ConfigDict`, `Field`) [services/messaging-gateway/src/messaging_gateway/domain/messages.py:8-8]; Python standard library (`dataclasses`, `datetime`, `typing`, `collections.abc`, `types`) [services/messaging-gateway/src/messaging_gateway/domain/messages.py:5-6] [services/messaging-gateway/src/messaging_gateway/domain/rules.py:5-6] [services/messaging-gateway/src/messaging_gateway/ports/repositories.py:5-8].

## 7. Configuration
NOT_IN_CODE: no environment variable reads or settings classes in domain/ or ports/. searched: grep "os\.environ|getenv|Settings|config\.py" --path services/messaging-gateway/src/messaging_gateway/domain and services/messaging-gateway/src/messaging_gateway/ports
Runtime config defaults are declared as `DEFAULT_SERVICE_CONFIG` (`access_mode`, `global_pause_enabled`, `active_session_window_minutes`, `burst_enabled`, `burst_wait_normal_text_sec`, `burst_wait_short_text_sec`, `burst_wait_single_voice_sec`, `burst_wait_multi_voice_sec`, `burst_max_wait_sec`, `burst_max_items`, `max_inbound_text_chars`, `stuck_voice_timeout_sec`, `notice_cooldown_sec`, `notice_global_pause`, `notice_unsupported_media`, `notice_text_too_long`, `notice_voice_store_error`, `notice_voice_stt_error`) [services/messaging-gateway/src/messaging_gateway/domain/rules.py:16-49].

## 8. Errors and edge cases handled
- `validate_config_patch` explicitly rejects `bool` values for integer config keys (`isinstance(value, bool)`) [services/messaging-gateway/src/messaging_gateway/domain/rules.py:189-189] [services/messaging-gateway/src/messaging_gateway/domain/rules.py:204-204].
- `can_transition_burst` performs a direct dictionary lookup `_BURST_TRANSITIONS[current]`, assuming `current` is a `BurstStatus` member [services/messaging-gateway/src/messaging_gateway/domain/state_machine.py:52-54].
- `WebhookSignatureError` defaults its message to `"Invalid webhook signature"` with HTTP `401` and code `INVALID_SIGNATURE` [services/messaging-gateway/src/messaging_gateway/domain/errors.py:23-32].
- `UnknownChannelError` maps an unregistered channel to HTTP `404` (`UNKNOWN_CHANNEL`), `WebhookChallengeForbiddenError` defaults to `"Invalid webhook verify token"` with HTTP `403` (`INVALID_VERIFY_TOKEN`), and `WebhookChallengeUnsupportedError` maps unsupported GET challenges to HTTP `405` (`CHALLENGE_NOT_SUPPORTED`) [services/messaging-gateway/src/messaging_gateway/domain/errors.py:35-68].

## 9. Tests
- test_4_1a_ingest_gating_unit.py: `test_4_1a_04_blocklist_wins_over_allowlist_and_tester`, `test_4_1a_05_approved_only_mode_drops_unlisted_allows_listed`, `test_4_1a_06_global_pause_15m_active_session_and_tester_bypass`, `test_4_1a_07_global_pause_notice_cooldown_300s`, `test_4_1a_08_normalize_whatsapp_e164_digits_only` [services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py:509-509] [services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py:550-550] [services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py:587-587] [services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py:652-652] [services/messaging-gateway/tests/unit/test_4_1a_ingest_gating_unit.py:702-702].
- test_4_1b_inbound_burst_stt_unit.py: `test_4_1b_04_sticker_and_reaction_silently_ignored`, `test_4_1b_05_interactive_replies_parsed_deterministically`, `test_4_1b_07_compute_burst_run_at_all_rules` [services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py:834-834] [services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py:864-864] [services/messaging-gateway/tests/unit/test_4_1b_inbound_burst_stt_unit.py:976-976].
- test_4_2_outbound_reachability_receipts_unit.py: `test_4_2_02_invalid_outbound_payload_limits_return_400`, `test_4_2_04_invalid_interactive_payloads_rejected_without_send`, `test_4_2_15_monotonic_delivery_status_transitions` [services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py:559-559] [services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py:626-626] [services/messaging-gateway/tests/unit/test_4_2_outbound_reachability_receipts_unit.py:688-688].
- test_4_2_fix1_unit.py: `test_4_2_fix1_03_interactive_reply_canonical_brain_schema`, `test_4_2_fix1_08_send_interactive_fields_and_validation` [services/messaging-gateway/tests/unit/test_4_2_fix1_unit.py:104-104] [services/messaging-gateway/tests/unit/test_4_2_fix1_unit.py:393-393].

## 10. Unknowns and gaps
- UNKNOWN: Concrete DB persistence constraints, HTTP client retry/timeout semantics, and provider webhook HMAC implementation live in adapters outside this shard's covers.
- UNKNOWN: `build_user_turn_received_envelope` and `build_delivery_updated_envelope` docstrings reference `events.md §1` and `events.md §2`; those spec files are not in this shard's covers [services/messaging-gateway/src/messaging_gateway/domain/rules.py:258-258] [services/messaging-gateway/src/messaging_gateway/domain/rules.py:337-337].
- UNKNOWN: `validate_config_patch` docstring references `§12 schema & bounds`; that spec is not in this shard's covers [services/messaging-gateway/src/messaging_gateway/domain/rules.py:170-170].
