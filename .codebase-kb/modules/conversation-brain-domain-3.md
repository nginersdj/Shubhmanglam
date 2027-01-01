---
doc: modules/conversation-brain-domain-3
title: Conversation Brain Ports — Repository and UnitOfWork Protocols
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/ports/repositories.py
verified: true
---

# Conversation Brain Ports — Repository and UnitOfWork Protocols

## 1. Purpose
The module declares the repository and UnitOfWork protocols for conversation-brain. [services/conversation-brain/src/conversation_brain/ports/repositories.py:1-1]

## 2. Responsibilities and behaviour
- Every contract is a `typing.Protocol`, and the entity types come from `conversation_brain.domain.entities`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:6-303]
- `BrainUnitOfWork` groups the repositories as read-only properties from `users` to `shadow_trial_logs`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-290]
- `BrainUnitOfWork` is an async context manager with explicit `commit` and `rollback`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:292-303]
- `TurnWorkRepos` is a narrower surface than `BrainUnitOfWork`: it has four repository properties and declares no `commit`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:233-246] [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303]
- `TurnChatMessageRepository` is the narrowed chat contract that `TurnWorkRepos.chat_messages` returns. [services/conversation-brain/src/conversation_brain/ports/repositories.py:245-246]

## 3. Public interface
All methods on the repository protocols are `async`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-230]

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
- The module declares no storage of its own; it imports `BirthProfile`, `ChatMessage`, `ConversationState`, `TurnQueueItem`, `UserAccount` and the other entity types. [services/conversation-brain/src/conversation_brain/ports/repositories.py:8-21]

## 5. Key flows
Implementations of these contracts, for orientation. Their full behaviour belongs to the adapter and application docs. [services/conversation-brain/src/conversation_brain/ports/repositories.py:249-303]

1. `build_container` defaults `uow_factory` to a function returning `SqlAlchemyBrainUnitOfWork` when none is injected. [services/conversation-brain/src/conversation_brain/bootstrap.py:143-150]
2. Entering `SqlAlchemyBrainUnitOfWork` opens one session and builds the SQLAlchemy repositories on it. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:123-142]
3. `commit` on that class commits the session, and raises `RuntimeError` when no session is active. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:173-176]
4. Leaving the context with an exception rolls back; the session is then closed. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:144-150]
5. `InMemoryBrainUnitOfWork` is the in-memory implementation backed by `InMemoryBrainStore`. [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:1366-1384]
6. `ShortUoWBuffer` implements `TurnWorkRepos` so that, per its docstring, no DB session or lock stays open across slow calls. [services/conversation-brain/src/conversation_brain/application/short_uow_buffer.py:172-173]
7. `ShortUoWBuffer.flush` writes the buffered profiles, memory, summaries, messages and compacted ids into a given `write_uow`. [services/conversation-brain/src/conversation_brain/application/short_uow_buffer.py:215-229]

## 6. Dependencies
- Internal: `conversation_brain.domain.entities`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:8-21]
- External: standard library only, `datetime` and `typing`. [services/conversation-brain/src/conversation_brain/ports/repositories.py:5-6]
- Used by: the SQLAlchemy UnitOfWork imports the repository protocols. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:23-38]
- Used by: `create_app` types its `uow_factory` parameter as returning `BrainUnitOfWork`. [services/conversation-brain/src/conversation_brain/main.py:29-32]
- Used by: the application layer imports `BrainUnitOfWork` and `TurnWorkRepos`. [services/conversation-brain/src/conversation_brain/application/process_turn_use_case.py:123-123]

## 7. Configuration
NOT_IN_CODE: no env vars or settings are read in this module. searched: read of the whole file, imports are only `__future__`, `datetime`, `typing` and the entities. [services/conversation-brain/src/conversation_brain/ports/repositories.py:1-21]

## 8. Errors and edge cases handled
- NOT_IN_CODE: the protocols raise no exceptions and declare only signatures. searched: grep "raise |ABC|abstractmethod|runtime_checkable" on this file, no matches. [services/conversation-brain/src/conversation_brain/ports/repositories.py:24-303]
- Accessing a repository on an inactive `SqlAlchemyBrainUnitOfWork` raises `RuntimeError`. [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:62-65]
- `InMemoryBrainUnitOfWork.rollback` restores only `processed_events`, `outbound_notifications`, `delayed_jobs` and `notified_released_holds` from its snapshot. [services/conversation-brain/src/conversation_brain/adapters/clients/fakes.py:1418-1429]

## 9. Tests
- Test doubles subclass the in-memory UnitOfWork, for example `_SpyUoW`. [services/conversation-brain/tests/unit/test_goal_guided_unit.py:89-89]
- `test_3_1a_15_alembic_schema_constraints_indexes_and_config_seed` covers the Postgres schema behind these repositories. [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:95-98]
- `test_3_1a_17_postgres_concurrent_per_user_turn_serialization` covers concurrent turn claiming on Postgres. [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:321-324]

## 10. Unknowns and gaps
- UNKNOWN: the protocols do not state ordering, locking, idempotency or lease semantics; those are defined only by implementations. [services/conversation-brain/src/conversation_brain/ports/repositories.py:76-99]
- UNKNOWN: `get_for_update` has no stated locking contract in the port; see the adapter docs for what each implementation does. [services/conversation-brain/src/conversation_brain/ports/repositories.py:43-43]
