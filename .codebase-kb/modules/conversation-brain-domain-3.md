---
doc: modules/conversation-brain-domain-3
title: Conversation Brain Ports — Client, Provider, and Repository Protocols
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/ports/clients.py
  - services/conversation-brain/src/conversation_brain/ports/providers.py
  - services/conversation-brain/src/conversation_brain/ports/repositories.py
verified: true
---

# Conversation Brain Ports — Client, Provider, and Repository Protocols

## 1. Purpose
- clients.py declares internal service HTTP client protocols and frozen result dataclasses for conversation-brain. [services/conversation-brain/src/conversation_brain/ports/clients.py:1-1]
- providers.py declares external/pluggable provider protocols and result dataclasses for conversation-brain. [services/conversation-brain/src/conversation_brain/ports/providers.py:1-1]
- repositories.py declares the repository and UnitOfWork protocols for conversation-brain. [services/conversation-brain/src/conversation_brain/ports/repositories.py:1-1]

## 2. Responsibilities and behaviour
- Every client contract in clients.py is a `Protocol` whose methods are `async`. [services/conversation-brain/src/conversation_brain/ports/clients.py:7-7] [services/conversation-brain/src/conversation_brain/ports/clients.py:131-132]
- Every result type in clients.py is declared with `@dataclass(frozen=True)`. [services/conversation-brain/src/conversation_brain/ports/clients.py:10-128]
- `ScriptureKnowledgePort` in providers.py is a `Protocol` whose docstring notes v1 adapter `LlmScriptureAdapter`. [services/conversation-brain/src/conversation_brain/ports/providers.py:6-6] [services/conversation-brain/src/conversation_brain/ports/providers.py:18-19]
- Every repository contract in repositories.py is a `Protocol`, and the entity types come from `conversation_brain.domain.entities`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:6-21] [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-24]
- `BrainUnitOfWork` groups the 14 repositories as read-only properties from `users` to `shadow_trial_logs`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-290]
- `BrainUnitOfWork` is an async context manager with explicit `commit` and `rollback`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:292-303]
- `TurnWorkRepos` is a narrower surface than `BrainUnitOfWork`: it has four repository properties and declares no `commit`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:233-246] [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303]
- `TurnChatMessageRepository` is the narrowed chat contract that `TurnWorkRepos.chat_messages` returns. [services/conversation-brain/src/conversation_brain/ports/repositories.py:245-246]

## 3. Public interface
All methods declared on the protocols across these three files are `async`. [services/conversation-brain/src/conversation_brain/ports/clients.py:131-132] [services/conversation-brain/src/conversation_brain/ports/providers.py:21-21] [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-25]

### Client protocols (`clients.py`)
| Protocol | Methods | Notes | Source |
|---|---|---|---|
| `MediaClient` | `check_media_info`, `batch_delete` | `check_media_info` returns `MediaInfoResult`; `batch_delete` takes `idempotency_key` and returns `BatchDeleteResult` | [services/conversation-brain/src/conversation_brain/ports/clients.py:131-145] |
| `AstrologyClient` | `resolve_location`, `get_or_create_chart`, `generate_or_get_chart_image`, `get_chart`, `get_transits` | Defaults: `timezone = "Asia/Kolkata"`, `ayanamsa = "lahiri"`, `force_regenerate = False`, `include_marriage_windows = True` | [services/conversation-brain/src/conversation_brain/ports/clients.py:148-199] |
| `MessagingGatewayClient` | `send_message`, `show_typing`, `check_reachability` | `send_message` returns `SendMessageResult`; `show_typing` returns `None`; `check_reachability` returns `ReachabilityResult` | [services/conversation-brain/src/conversation_brain/ports/clients.py:202-230] |
| `OrdersClient` | `check_entitlement`, `get_balance_history`, `spend_credits`, `reserve_hold`, `release_hold`, `commit_hold`, `heartbeat_hold`, `get_catalog_offers`, `start_payment`, `submit_manual_claim` | `get_balance_history` `limit` defaults to `1`; last three return `list[dict[str, Any]]` or `dict[str, Any]` | [services/conversation-brain/src/conversation_brain/ports/clients.py:233-324] |
| `LlmClient` | `generate` | `expected_output_format` defaults to `"plain_text"`; returns `dict[str, Any]` | [services/conversation-brain/src/conversation_brain/ports/clients.py:327-338] |
| `VoiceSpeechClient` | `generate_tts` | Takes `text`, `language`, `priority`, `turn_id`, `part_index`, optional `protected_terms`; returns `dict[str, Any]` | [services/conversation-brain/src/conversation_brain/ports/clients.py:341-351] |

### Provider protocols (`providers.py`)
| Protocol | Methods | Notes | Source |
|---|---|---|---|
| `ScriptureKnowledgePort` | `enrich_remedies` | Keyword-only args `topic`, `chart_summary`, `language`, optional `constraints`, `trace_id`, `turn_id`; returns `ScriptureEnrichment \| None` | [services/conversation-brain/src/conversation_brain/ports/providers.py:18-30] |

### Repository and UnitOfWork protocols (`repositories.py`)
| Protocol | Methods | Notes | Source |
|---|---|---|---|
| `UserAccountRepository` | `get_by_id`, `get_by_channel_user`, `create`, `save`, `delete` | User account by id or by `channel` + `channel_user_id`; `delete` returns `bool` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-37] |
| `ConversationStateRepository` | `get`, `get_for_update`, `create`, `save` | State keyed by `user_id` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:40-47] |
| `UserMemoryRepository` | `get`, `create`, `save` | `UserLongTermMemory` per `user_id` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:50-55] |
| `BirthProfileRepository` | `get_by_id`, `list_for_user`, `get_self_profile`, `create`, `save` | Birth profiles by id or user | [services/conversation-brain/src/conversation_brain/ports/repositories.py:58-67] |
| `CompactedSummaryRepository` | `create`, `list_for_user` | `CompactedSummary` records | [services/conversation-brain/src/conversation_brain/ports/repositories.py:70-73] |
| `TurnQueueRepository` | `get`, `insert_if_absent`, `claim_next_due`, `save`, `renew_lease`, `release_lease`, `count_by_status` | Turn queue; `insert_if_absent` returns `bool`, `claim_next_due(now, lease_seconds)` returns one item or `None` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:76-99] |
| `ChatMessageRepository` | `create`, `get_by_gateway_message_id`, `save`, `list_for_user`, `list_uncompacted_for_user`, `mark_compacted`, `list_private_audio_media_ids` | Chat history; `mark_compacted` returns `int` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:102-118] |
| `CrisisCheckInJobRepository` | `create`, `claim_due_jobs`, `save`, `list_for_user`, `count_by_status` | Crisis check-in jobs; claim `limit` defaults to `20` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:121-136] |
| `DelayedFlowJobRepository` | `create`, `claim_due_jobs`, `save`, `cancel_pending_for_user`, `list_for_user` | Delayed flow jobs; claim `limit` defaults to `20`; cancel returns `int` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:139-154] |
| `HoldSettlementOutboxRepository` | `enqueue`, `claim_due_items`, `save`, `list_all` | Hold settlement outbox; claim `limit` defaults to `20` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:157-176] |
| `NotifiedReleasedHoldRepository` | `record`, `exists` | Set-like store keyed by `hold_id` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:179-182] |
| `ProcessedEventRepository` | `exists`, `record` | `record(event_id, event_type)` returns `bool` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:185-188] |
| `OutboundNotificationRepository` | `enqueue`, `claim_due`, `save`, `list_all` | Outbound notifications; claim `limit` defaults to `20` | [services/conversation-brain/src/conversation_brain/ports/repositories.py:191-210] |
| `ShadowTrialLogRepository` | `create`, `list_for_user`, `count_by_mode` | Shadow trial log entries | [services/conversation-brain/src/conversation_brain/ports/repositories.py:213-218] |
| `TurnChatMessageRepository` | `create`, `list_for_user`, `list_uncompacted_for_user`, `mark_compacted` | Docstring: "Narrow chat-message surface used during turn orchestration." | [services/conversation-brain/src/conversation_brain/ports/repositories.py:221-230] |
| `TurnWorkRepos` | `profiles`, `memories`, `compacted_summaries`, `chat_messages` | Docstring: "Narrow repository surface used during turn orchestration (no open lock)." | [services/conversation-brain/src/conversation_brain/ports/repositories.py:233-246] |
| `BrainUnitOfWork` | 14 repository properties, `__aenter__`, `__aexit__`, `commit`, `rollback` | Async context-managed transaction boundary | [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303] |

## 4. Data and state
These modules declare no storage of their own. clients.py and providers.py define frozen result dataclasses; repositories.py imports entity types from `conversation_brain.domain.entities`. [services/conversation-brain/src/conversation_brain/ports/clients.py:10-128] [services/conversation-brain/src/conversation_brain/ports/providers.py:9-15] [services/conversation-brain/src/conversation_brain/ports/repositories.py:8-21]

### Client result dataclasses (`clients.py`)
| Dataclass | Fields and defaults | Source |
|---|---|---|
| `SendMessageResult` | `status: str`, `message_id: str \| None = None`, `failure_reason: str \| None = None`, `error_code: str \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:10-15] |
| `ReachabilityResult` | `reachable: bool`, `reason: str`, `window_expires_at: datetime \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:18-22] |
| `HoldSettlementResult` | `status: str`, `hold_id: str`, `credits_affected: int = 0` | [services/conversation-brain/src/conversation_brain/ports/clients.py:25-29] |
| `HoldHeartbeatResult` | `status: str`, `hold_id: str`, `expires_at: datetime \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:32-36] |
| `TransitsResult` | `kundli_id: str`, `status: str = "Success"`, `raw_data: dict[str, Any] \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:39-43] |
| `BatchDeleteResult` | `deleted_count: int`, `results: dict[str, str] \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:46-49] |
| `MediaInfoResult` | `media_id: str`, `status: str` (comment: `"active" \| "not_found" \| "expired"`), `file_type: str \| None = None`, `size_bytes: int \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:52-57] |
| `LocationCandidate` | `city: str`, `district: str`, `state: str`, `latitude: float`, `longitude: float`, `timezone: str = "Asia/Kolkata"` | [services/conversation-brain/src/conversation_brain/ports/clients.py:60-67] |
| `LocationResolveResult` | `match_type: str` (comment: `"exact" \| "ambiguous"`), `resolved: LocationCandidate \| None = None`, `candidates: tuple[LocationCandidate, ...] = ()` | [services/conversation-brain/src/conversation_brain/ports/clients.py:70-74] |
| `KundliResult` | `kundli_id: str`, `cache_hit: bool = False`, `approximate_time: bool = False`, `boundary_caution: bool = False`, `chart_image_media_id: str \| None = None`, `raw_data: dict[str, Any] \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:77-84] |
| `ChartImageResult` | `kundli_id: str`, `media_id: str`, `reused: bool = False` | [services/conversation-brain/src/conversation_brain/ports/clients.py:87-91] |
| `EntitlementCheckResult` | `eligible: bool`, `credits_required: int`, `available_credits: int`, `held_credits: int`, `shortfall_credits: int`, `resolved_action_type: str`, `is_free_allowance: bool = False`, `welcome_just_granted: bool = False`, `profile_already_unlocked: bool = False` | [services/conversation-brain/src/conversation_brain/ports/clients.py:94-104] |
| `BalanceHistoryResult` | `available_credits: int`, `held_credits: int`, `welcome_granted: bool` | [services/conversation-brain/src/conversation_brain/ports/clients.py:107-111] |
| `SpendCreditsResult` | `status: str`, `credits_spent: int`, `available_credits: int = 0`, `service_order_id: str \| None = None`, `ledger_entry_id: str \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:114-120] |
| `ReserveHoldResult` | `status: str`, `hold_id: str`, `credits_held: int = 0`, `expires_at: datetime \| None = None` | [services/conversation-brain/src/conversation_brain/ports/clients.py:123-128] |

### Provider result dataclasses (`providers.py`)
| Dataclass | Fields and defaults | Source |
|---|---|---|
| `ScriptureEnrichment` | `remedies: tuple[str, ...] = ()`, `scripture_notes: tuple[str, ...] = ()`, `raw_json: dict[str, Any] \| None = None` | [services/conversation-brain/src/conversation_brain/ports/providers.py:9-15] |

## 5. Key flows
Implementations of these contracts, for orientation. Full adapter behaviour belongs to adapter and application docs. [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303]

1. HTTP client adapters exist for each client protocol: `HttpAstrologyClient`, `HttpMessagingGatewayClient`, `HttpLlmClient`, `HttpMediaClient`, `HttpOrdersClient`, and `HttpVoiceSpeechClient`. [services/conversation-brain/src/conversation_brain/adapters/clients/astrology_client.py:40-40] [services/conversation-brain/src/conversation_brain/adapters/clients/gateway_client.py:15-15] [services/conversation-brain/src/conversation_brain/adapters/clients/llm_client.py:29-29] [services/conversation-brain/src/conversation_brain/adapters/clients/media_client.py:16-16] [services/conversation-brain/src/conversation_brain/adapters/clients/orders_client.py:31-31] [services/conversation-brain/src/conversation_brain/adapters/clients/voice_client.py:16-16]
2. Deterministic fakes for tests exist for each client protocol in fakes.py: `FakeMessagingGatewayClient`, `FakeOrdersClient`, `FakeLlmClient`, `FakeVoiceSpeechClient`, `FakeMediaClient`, and `FakeAstrologyClient`. [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:80-81] [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:187-188] [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:454-455] [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:509-510] [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:545-546] [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:594-595]
3. `LlmScriptureAdapter` implements the v1 `ScriptureKnowledgePort` by taking an `LlmClient` and calling `task_type='scripture_remedy_enrichment'`; fake_scripture_adapter.py provides the test fake. [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:14-18] [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:1-1]
4. `build_container` defaults `uow_factory` to a function returning `SqlAlchemyBrainUnitOfWork` when none is injected. [services/conversation-brain/src/conversation_brain/bootstrap.py:143-150]
5. Entering `SqlAlchemyBrainUnitOfWork` opens one session and builds the SQLAlchemy repositories on it. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:123-142]
6. `commit` on that class commits the session, and raises `RuntimeError` when no session is active. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:173-176]
7. Leaving the context with an exception rolls back; the session is then closed. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:144-156]
8. `InMemoryBrainUnitOfWork` is the in-memory implementation backed by `InMemoryBrainStore`. [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:1366-1384]
9. `ShortUoWBuffer` implements `TurnWorkRepos` so that, per its docstring, no DB session or lock stays open across slow calls. [services/conversation-brain/src/conversation_brain/application/short_uow_buffer.py:172-173]
10. `ShortUoWBuffer.flush` writes the buffered profiles, memory, summaries, messages and compacted ids into a given `write_uow`. [services/conversation-brain/src/conversation_brain/application/short_uow_buffer.py:215-229]

## 6. Dependencies
- Internal (clients.py): none. [services/conversation-brain/src/conversation_brain/ports/clients.py:1-8]
- Internal (providers.py): none. [services/conversation-brain/src/conversation_brain/ports/providers.py:1-7]
- Internal (repositories.py): `conversation_brain.domain.entities`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:8-21]
- External: standard library only (`__future__`, `dataclasses`, `datetime`, `typing`). [services/conversation-brain/src/conversation_brain/ports/clients.py:3-7] [services/conversation-brain/src/conversation_brain/ports/providers.py:3-6] [services/conversation-brain/src/conversation_brain/ports/repositories.py:5-6]
- Used by: client adapters and application services import from `conversation_brain.ports.clients`. [services/conversation-brain/src/conversation_brain/adapters/clients/orders_client.py:21-21] [services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:115-115]
- Used by: adapter, application, domain, and bootstrap modules import from `conversation_brain.ports.providers`. [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:9-9] [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:7-7] [services/conversation-brain/src/conversation_brain/application/reading_orchestrator.py:79-79] [services/conversation-brain/src/conversation_brain/domain/reading_rules.py:10-10] [services/conversation-brain/src/conversation_brain/bootstrap.py:62-62]
- Used by: the SQLAlchemy UnitOfWork imports the repository protocols. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:23-38]
- Used by: `create_app` types its `uow_factory` parameter as returning `BrainUnitOfWork`. [services/conversation-brain/src/conversation_brain/main.py:29-32]
- Used by: the application layer imports `BrainUnitOfWork` and `TurnWorkRepos`. [services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:124-124]

## 7. Configuration
- NOT_IN_CODE: no env vars or settings are read in `clients.py`, `providers.py`, or `repositories.py`. searched: grep `environ|getenv|settings|os\.` under `services/conversation-brain/src/conversation_brain/ports/` (0 matches). [services/conversation-brain/src/conversation_brain/ports/clients.py:1-8] [services/conversation-brain/src/conversation_brain/ports/providers.py:1-7] [services/conversation-brain/src/conversation_brain/ports/repositories.py:1-21]

## 8. Errors and edge cases handled
- NOT_IN_CODE: the protocols across all three files raise no exceptions and declare no `ABC`, `abstractmethod`, or `runtime_checkable`. searched: grep `raise |ABC|abstractmethod|runtime_checkable` under `services/conversation-brain/src/conversation_brain/ports/` (0 matches). [services/conversation-brain/src/conversation_brain/ports/clients.py:131-351] [services/conversation-brain/src/conversation_brain/ports/providers.py:18-30] [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-303]
- Accessing a repository on an inactive `SqlAlchemyBrainUnitOfWork` raises `RuntimeError`. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:62-65]
- `InMemoryBrainUnitOfWork.rollback` restores only `processed_events`, `outbound_notifications`, `delayed_jobs` and `notified_released_holds` from its snapshot. [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:1418-1429]

## 9. Tests
- `test_3_2b_13_http_orders_client_heartbeat_commit_release_contract` covers HttpOrdersClient hold heartbeat, commit, and release contracts. [services/conversation-brain/tests/contract/test_reading_clients_3_2b_contract.py:26-26]
- `test_3_2b_14_http_astrology_llm_and_scripture_adapter_contract` covers HttpAstrologyClient, HttpLlmClient, and LlmScriptureAdapter. [services/conversation-brain/tests/contract/test_reading_clients_3_2b_contract.py:196-196]
- Test doubles subclass the in-memory UnitOfWork, for example `_SpyUoW`. [services/conversation-brain/tests/unit/test_goal_guided_unit.py:89-89]
- `test_3_1a_15_alembic_schema_constraints_indexes_and_config_seed` covers the Postgres schema behind these repositories. [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:95-98]
- `test_3_1a_17_postgres_concurrent_per_user_turn_serialization` covers concurrent turn claiming on Postgres. [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:321-324]

## 10. Unknowns and gaps
- UNKNOWN: client and provider protocols do not specify HTTP paths, timeouts, retry policies, or error shapes; those are defined only by adapter implementations. [services/conversation-brain/src/conversation_brain/ports/clients.py:131-351] [services/conversation-brain/src/conversation_brain/ports/providers.py:18-30]
- UNKNOWN: `OrdersClient.get_catalog_offers`, `OrdersClient.start_payment`, `OrdersClient.submit_manual_claim`, `LlmClient.generate`, and `VoiceSpeechClient.generate_tts` return untyped `dict[str, Any]` or `list[dict[str, Any]]` payloads without schema definitions in the port. [services/conversation-brain/src/conversation_brain/ports/clients.py:301-351]
- UNKNOWN: the repository protocols do not state ordering, locking, idempotency or lease semantics; those are defined only by implementations. [services/conversation-brain/src/conversation_brain/ports/repositories.py:76-99]
- UNKNOWN: `get_for_update` has no stated locking contract in the port; see the adapter docs for what each implementation does. [services/conversation-brain/src/conversation_brain/ports/repositories.py:43-43]
