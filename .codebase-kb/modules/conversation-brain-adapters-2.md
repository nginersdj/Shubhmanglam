---
doc: modules/conversation-brain-adapters-2
title: Conversation Brain DB & Scripture Provider Adapters
kind: module
covers:
  - services/conversation-brain/src/conversation_brain/adapters/db/models.py
  - services/conversation-brain/src/conversation_brain/adapters/db/repositories.py
  - services/conversation-brain/src/conversation_brain/adapters/db/uow.py
  - services/conversation-brain/src/conversation_brain/adapters/providers/__init__.py
  - services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py
  - services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py
verified: true
---

# Conversation Brain DB & Scripture Provider Adapters

## 1. Purpose
This shard contains the SQLAlchemy 2.1 ORM models for all 14 `db_brain` tables [services/conversation-brain/src/conversation_brain/adapters/db/models.py:1-1].
It provides 13 async SQLAlchemy repository implementations and `SqlAlchemyBrainUnitOfWork` to manage per-context transactions over those models [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1-1] [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:39-40].
It also contains the provider adapters package with `LlmScriptureAdapter` (backed by `LlmClient`) and `FakeScriptureAdapter` (deterministic test double) [services/conversation-brain/src/conversation_brain/adapters/providers/__init__.py:1-1] [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:24-25] [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:10-11].

## 2. Responsibilities and behaviour
- The DB models module declares `Base` and 14 PostgreSQL-oriented ORM tables using `JSONB` columns and `DateTime(timezone=True)` timestamps [services/conversation-brain/src/conversation_brain/adapters/db/models.py:24-29] [services/conversation-brain/src/conversation_brain/adapters/db/models.py:53-55].
- Repository `save` methods perform upsert-style fallbacks by delegating to `create` (or `insert_if_absent` / `enqueue`) when the primary key row is not found [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:293-296] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:375-378] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:427-430] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:500-503] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:643-647] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:720-723] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:843-846] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:929-932] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1024-1030].
- `SqlAlchemyTurnQueueRepository.insert_if_absent`, `SqlAlchemyHoldSettlementOutboxRepository.enqueue`, `SqlAlchemyNotifiedReleasedHoldRepository.record`, and `SqlAlchemyProcessedEventRepository.record` use PostgreSQL `on_conflict_do_nothing` for idempotent inserts [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:567-582] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:970-984] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1053-1056] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1075-1082].
- `SqlAlchemyTurnQueueRepository.claim_next_due` uses raw SQL with `FOR UPDATE OF cs, t SKIP LOCKED` joining `turn_queue_items` and `conversation_states` to serialize claims per user across concurrent workers [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:593-623].
- `SqlAlchemyTurnQueueRepository.renew_lease` extends `locked_until` on the turn row and updates `ConversationStateModel.active_turn_locked_until` when `active_turn_id` matches `turn_id` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:655-672].
- `SqlAlchemyCrisisCheckInJobRepository.claim_due_jobs`, `SqlAlchemyDelayedFlowJobRepository.claim_due_jobs`, and `SqlAlchemyHoldSettlementOutboxRepository.claim_due_items` use `with_for_update(skip_locked=True)` with default `limit: int = 20` and lease expiration [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:803-841] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:890-927] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:994-1022].
- `SqlAlchemyBrainUnitOfWork` opens a session and constructs all 13 repository instances on `__aenter__`, rolls back if an exception occurred on `__aexit__`, and closes/clears all references in `finally` [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:116-162].
- Accessing any repository property, `commit`, or `rollback` outside an active context raises `RuntimeError` [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:59-62] [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:164-172].
- `LlmScriptureAdapter.enrich_remedies` calls `self._llm_client.generate` with `task_type="scripture_remedy_enrichment"`, `expected_output_format="structured_json"`, and `output_schema=_SCRIPTURE_SCHEMA` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:52-61].
- `LlmScriptureAdapter.enrich_remedies` logs `scripture_enrichment_failed` and returns `None` on any `Exception` or when neither `result_json` nor `structured_output` in the response is a `dict` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:62-75].
- `FakeScriptureAdapter.enrich_remedies` appends each invocation's arguments to `self.calls`, raises `self.fail_with` if configured, or returns `self.default_result` [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:34-56].

## 3. Public interface
| Symbol | Kind | Signature | Behaviour | Source |
|---|---|---|---|---|
| `Base` | class | `DeclarativeBase` | Declarative base for ORM models | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:28-29] |
| `UserAccountModel` | class | `Base` | ORM model for `user_accounts` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:32-101] |
| `BirthProfileModel` | class | `Base` | ORM model for `birth_profiles` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:104-160] |
| `ConversationStateModel` | class | `Base` | ORM model for `conversation_states` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:163-232] |
| `TurnQueueItemModel` | class | `Base` | ORM model for `turn_queue_items` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:235-271] |
| `UserLongTermMemoryModel` | class | `Base` | ORM model for `user_long_term_memories` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:274-289] |
| `ChatMessageModel` | class | `Base` | ORM model for `chat_messages` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:292-324] |
| `CompactedSummaryModel` | class | `Base` | ORM model for `compacted_summaries` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:327-345] |
| `ShadowTrialLogModel` | class | `Base` | ORM model for `shadow_trial_logs` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:348-376] |
| `CrisisCheckInJobModel` | class | `Base` | ORM model for `crisis_checkin_jobs` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:379-414] |
| `DelayedFlowJobModel` | class | `Base` | ORM model for `delayed_flow_jobs` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:417-450] |
| `ProcessedEventModel` | class | `Base` | ORM model for `processed_events` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:453-460] |
| `HoldSettlementOutboxModel` | class | `Base` | ORM model for `hold_settlement_outbox` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:463-495] |
| `NotifiedReleasedHoldModel` | class | `Base` | ORM model for `notified_released_holds` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:498-504] |
| `ServiceConfigModel` | class | `Base` | ORM model for `service_config` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:507-515] |
| `SqlAlchemyUserAccountRepository` | class | `(session: AsyncSession)` | `get_by_id`, `get_by_channel_user`, `create`, `save`, `delete` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:242-323] |
| `SqlAlchemyConversationStateRepository` | class | `(session: AsyncSession)` | `get`, `get_for_update` (`with_for_update()`), `create`, `save` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:326-404] |
| `SqlAlchemyUserMemoryRepository` | class | `(session: AsyncSession)` | `get`, `create`, `save` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:407-436] |
| `SqlAlchemyBirthProfileRepository` | class | `(session: AsyncSession)` | `get_by_id`, `list_for_user`, `get_self_profile`, `create`, `save` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:439-526] |
| `SqlAlchemyCompactedSummaryRepository` | class | `(session: AsyncSession)` | `create`, `list_for_user` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:529-553] |
| `SqlAlchemyTurnQueueRepository` | class | `(session: AsyncSession)` | `get`, `insert_if_absent`, `claim_next_due`, `save`, `renew_lease`, `count_by_status` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:556-680] |
| `SqlAlchemyChatMessageRepository` | class | `(session: AsyncSession)` | `create`, `get_by_gateway_message_id`, `save`, `list_for_user`, `list_uncompacted_for_user`, `mark_compacted`, `list_private_audio_media_ids` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:683-778] |
| `SqlAlchemyCrisisCheckInJobRepository` | class | `(session: AsyncSession)` | `create`, `claim_due_jobs`, `save`, `list_for_user`, `count_by_status` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:781-867] |
| `SqlAlchemyDelayedFlowJobRepository` | class | `(session: AsyncSession)` | `create`, `claim_due_jobs`, `save`, `cancel_pending_for_user`, `list_for_user` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:870-957] |
| `SqlAlchemyHoldSettlementOutboxRepository` | class | `(session: AsyncSession)` | `enqueue`, `claim_due_items`, `save`, `list_all` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:960-1044] |
| `SqlAlchemyNotifiedReleasedHoldRepository` | class | `(session: AsyncSession)` | `record`, `exists` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1047-1062] |
| `SqlAlchemyProcessedEventRepository` | class | `(session: AsyncSession)` | `exists`, `record` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1065-1086] |
| `SqlAlchemyShadowTrialLogRepository` | class | `(session: AsyncSession)` | `create`, `list_for_user`, `count_by_mode` | [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1106-1144] |
| `SqlAlchemyBrainUnitOfWork` | class | `(session_factory: async_sessionmaker[AsyncSession])` | Async context manager exposing 13 repo properties, `commit()`, `rollback()` | [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:39-172] |
| `FakeScriptureAdapter` | class | `(*, default_result: ScriptureEnrichment \| None = None, fail_with: Exception \| None = None)` | Records `enrich_remedies` calls; returns configured result or raises `fail_with` | [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:10-56] |
| `LlmScriptureAdapter` | class | `(llm_client: LlmClient)` | Calls `LlmClient.generate` for `scripture_remedy_enrichment`; returns `ScriptureEnrichment \| None` | [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:24-91] |

Private module helpers in repositories.py map ORM rows to domain entities: `_to_user` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:52-52], `_to_state` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:80-80], `_to_turn` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:110-110], `_to_memory` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:126-126], `_to_birth_profile` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:136-136], `_to_compacted_summary` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:167-167], `_to_chat_message` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:178-178], `_to_crisis_job` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:196-196], `_to_delayed_job` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:212-212], `_to_outbox` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:226-226], and `_to_shadow_trial_log` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1089-1089].

## 4. Data and state
| Table | PK | Key constraints / indexes / defaults | Source |
|---|---|---|---|
| `user_accounts` | `user_id` (`String(40)`) | Unique `uq_user_accounts_channel_user` on `("channel", "channel_user_id")`; partial index `ix_user_accounts_abuse_paused` where `abuse_paused = TRUE`; defaults `consent_status='pending'`, `language='hinglish'`, `reply_mode='voice'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:33-101] |
| `birth_profiles` | `profile_id` (`String(40)`) | FK `user_accounts.user_id` (`CASCADE`); indexes `ix_birth_profiles_user_confirm`, `ix_birth_profiles_kundli_id`; defaults `relationship='self'`, `time_accuracy='Exact'`, `timezone='Asia/Kolkata'`, `confirmation_status='collecting'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:105-160] |
| `conversation_states` | `user_id` (`String(40)`) | FK `user_accounts.user_id` (`CASCADE`); defaults `active_flow='legacy'`, `stage='onboarding'`, `probing_state_json='{}'::jsonb` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:164-232] |
| `turn_queue_items` | `turn_id` (`String(40)`) | FK `user_accounts.user_id` (`CASCADE`); partial index `ix_turn_queue_items_active_status` where `status IN ('queued', 'processing')`; index `ix_turn_queue_items_user_created`; default `status='queued'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:236-271] |
| `user_long_term_memories` | `user_id` (`String(40)`) | FK `user_accounts.user_id` (`CASCADE`); `facts_json` `JSONB` default `'[]'::jsonb` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:275-289] |
| `chat_messages` | `id` (`String(48)`) | FK `user_accounts.user_id` (`CASCADE`); indexes `ix_chat_messages_user_created` (`created_at DESC`), `ix_chat_messages_gateway_msg_id`, `ix_chat_messages_user_compacted`; default `original_modality='text'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:293-324] |
| `compacted_summaries` | `id` (`String(48)`) | FK `user_accounts.user_id` (`CASCADE`); `compacted_through_message_id` (`String(48)`), `token_estimate` default `0` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:328-345] |
| `shadow_trial_logs` | `id` (`String(40)`) | FK `user_accounts.user_id` (`CASCADE`); `shadow_actions_json`/`guardrail_flags_json` `JSONB` default `'[]'::jsonb`; `cost_usd_micros` `BigInteger` default `0` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:349-376] |
| `crisis_checkin_jobs` | `job_id` (`String(40)`) | FK `user_accounts.user_id` (`CASCADE`); partial index `ix_crisis_checkin_jobs_due` where `status IN ('pending', 'processing')`; default `status='pending'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:380-414] |
| `delayed_flow_jobs` | `job_id` (`String(48)`) | FK `user_accounts.user_id` (`CASCADE`); partial index `ix_delayed_flow_jobs_due` where `status IN ('pending', 'processing')`; `payload_json` default `'{}'::jsonb`; default `status='pending'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:418-450] |
| `processed_events` | `event_id` (`String(40)`) | `event_type` (`String(64)`), `processed_at` default `func.now()` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:454-460] |
| `hold_settlement_outbox` | `id` (`String(40)`) | Unique `uq_hold_settlement_outbox_idem` on `idempotency_key`; partial index `ix_hold_settlement_outbox_pending` where `status = 'pending'`; default `status='pending'` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:464-495] |
| `notified_released_holds` | `hold_id` (`String(40)`) | `notified_at` default `func.now()` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:499-504] |
| `service_config` | `key` (`String(128)`) | `value_json` (`JSONB`), `updated_at` default `func.now()`, `updated_by` (`String(128)`) | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:508-515] |

- `_SCRIPTURE_SCHEMA` requires `remedies` and `scripture_notes` arrays of strings [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:14-21].
- `FakeScriptureAdapter` initializes `self.calls` as an empty list and falls back to a default `ScriptureEnrichment` containing `"Light a diya on Thursday morning"` and `"Brihat Parashara Hora Shastra"` when `default_result` is `None` [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:19-31].

## 5. Key flows
### Claiming next due turn (`SqlAlchemyTurnQueueRepository.claim_next_due`)
1. Executes raw SQL joining `turn_queue_items t` and `conversation_states cs` on `cs.user_id = t.user_id` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:595-599].
2. Selects a row that is either `processing` with an expired/null `locked_until`, or `queued` with no active unexpired `cs.active_turn_id` and no unexpired `processing` row for the same user, ordered by `t.created_at ASC` with `FOR UPDATE OF cs, t SKIP LOCKED LIMIT 1` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:600-623].
3. Returns `None` if no `turn_id` was selected or fetched [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:628-633].
4. Sets `status` to `TurnStatus.PROCESSING.value`, increments `attempts`, sets `locked_until` to `now + timedelta(seconds=lease_seconds)`, flushes, and returns `_to_turn(row)` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:635-641].

### Enqueueing hold settlement outbox (`SqlAlchemyHoldSettlementOutboxRepository.enqueue`)
1. Runs `pg_insert(HoldSettlementOutboxModel)` with `on_conflict_do_nothing(index_elements=["idempotency_key"])` and flushes [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:969-987].
2. Queries and returns the existing or newly inserted row matching `idempotency_key` via `_to_outbox(row)` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:988-992].

### Scripture remedy enrichment (`LlmScriptureAdapter.enrich_remedies`)
1. Formats `constraints` (default `"none"`), builds `instructions` requesting JSON with `remedies` and `scripture_notes` in `language`, and puts `topic` and `chart_summary` in `inputs` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:40-51].
2. Awaits `self._llm_client.generate(...)` with `task_type="scripture_remedy_enrichment"`, `expected_output_format="structured_json"`, and `output_schema=_SCRIPTURE_SCHEMA` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:53-61].
3. On any `Exception`, logs `scripture_enrichment_failed` with `error_type=type(exc).__name__` and returns `None` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:62-69].
4. Reads `response.get("result_json")`, falling back to `response.get("structured_output")`; returns `None` if neither is a `dict` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:71-75].
5. Converts truthy list items from `remedies` and `scripture_notes` to tuples of strings (empty tuple if not a `list`) and returns `ScriptureEnrichment` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:77-91].

## 6. Dependencies
- Internal: repositories.py imports ORM models from `conversation_brain.adapters.db.models`, entities from `conversation_brain.domain.entities`, and status enums from `conversation_brain.domain.state_machine` [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:13-49].
- Internal: uow.py imports the 13 repository implementations from `conversation_brain.adapters.db.repositories` and repository protocols from `conversation_brain.ports.repositories` [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:7-36].
- Internal: fake_scripture_adapter.py imports `ScriptureEnrichment` from `conversation_brain.ports.providers` [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:7-7].
- Internal: llm_scripture_adapter.py imports `get_logger` from `shared.logging`, `LlmClient` from `conversation_brain.ports.clients`, and `ScriptureEnrichment` from `conversation_brain.ports.providers` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:7-10].
- External: `sqlalchemy` (`DeclarativeBase`, column types, query builders, `pg_insert`, `AsyncSession`, `async_sessionmaker`, `CursorResult`) is used across models.py, repositories.py, and uow.py [services/conversation-brain/src/conversation_brain/adapters/db/models.py:8-25] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:8-11] [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:5-5].
- Internal callers (outside this shard): services/conversation-brain/alembic/env.py imports `Base` from `conversation_brain.adapters.db.models` [services/conversation-brain/alembic/env.py:10-10]; bootstrap.py imports `SqlAlchemyBrainUnitOfWork` and `LlmScriptureAdapter` [services/conversation-brain/src/conversation_brain/bootstrap.py:27-29].

## 7. Configuration
NOT_IN_CODE: no environment variables or settings objects are read in this shard. searched: `grep.py "environ|getenv|settings|ENV" --path services/conversation-brain/src/conversation_brain/adapters/db` and `--path services/conversation-brain/src/conversation_brain/adapters/providers` (0 matches).

## 8. Errors and edge cases handled
- `SqlAlchemyBrainUnitOfWork._require`, `commit`, and `rollback` raise `RuntimeError` when accessed without an active session [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:59-62] [services/conversation-brain/src/conversation_brain/adapters/db/uow.py:164-172].
- `SqlAlchemyChatMessageRepository.mark_compacted` returns `0` immediately when `message_ids` is empty [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:753-755].
- `SqlAlchemyShadowTrialLogRepository.create` returns the input `entry` directly without re-mapping the ORM model row [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1110-1127].
- `LlmScriptureAdapter.enrich_remedies` catches `Exception`, logs a warning without the exception message, and returns `None` [services/conversation-brain/src/conversation_brain/adapters/providers/llm_scripture_adapter.py:62-69].
- `SqlAlchemyHoldSettlementOutboxRepository.claim_due_items` sets `locked_until` on claimed rows without changing `status` from `OutboxStatus.PENDING.value` (unlike crisis/delayed job claims which transition to `CrisisJobStatus.PROCESSING.value` / `DelayedJobStatus.PROCESSING.value`) [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:1004-1020] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:835-840] [services/conversation-brain/src/conversation_brain/adapters/db/repositories.py:921-925].
- `FakeScriptureAdapter.enrich_remedies` raises `self.fail_with` when set, after recording the call in `self.calls` [services/conversation-brain/src/conversation_brain/adapters/providers/fake_scripture_adapter.py:44-55].

## 9. Tests
- `test_3_2b_14_http_astrology_llm_and_scripture_adapter_contract` exercises `LlmScriptureAdapter` (both normal response and error returning `None`) [services/conversation-brain/tests/contract/test_reading_clients_3_2b_contract.py:196-196] [services/conversation-brain/tests/contract/test_reading_clients_3_2b_contract.py:480-480].
- test_postgres_schema_crisis_queue_and_workers_integration.py defines `test_3_1a_15_alembic_schema_constraints_indexes_and_config_seed` [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:94-94], `test_3_1a_16_postgres_crisis_bypass_atomicity_and_dedup` [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:168-168], `test_3_1a_17_postgres_concurrent_per_user_turn_serialization` [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:320-320], and `test_3_1a_18_postgres_crisis_checkin_and_outbox_workers` [services/conversation-brain/tests/integration/test_postgres_schema_crisis_queue_and_workers_integration.py:428-428].
- `FakeScriptureAdapter` is imported by contract and integration tests including test_3_2c_fix1_contract.py [services/conversation-brain/tests/contract/test_3_2c_fix1_contract.py:27-28], test_3_2c_fix2_contract.py [services/conversation-brain/tests/contract/test_3_2c_fix2_contract.py:20-21], test_3_2c_fix1_integration.py [services/conversation-brain/tests/integration/test_3_2c_fix1_integration.py:32-33], and test_3_2c_fix2_integration.py [services/conversation-brain/tests/integration/test_3_2c_fix2_integration.py:29-30].

## 10. Unknowns and gaps
- NOT_IN_CODE: `ServiceConfigModel` (`service_config` table) has no repository class in `repositories.py` and no property on `SqlAlchemyBrainUnitOfWork`. searched: `grep.py "ServiceConfigModel" --path services/conversation-brain` (1 match in `models.py:507`) and `grep.py "service_config" --path services/conversation-brain/src` (2 matches: `models.py:508` and docstring in `domain/birth_rules.py:192`).
- UNKNOWN: Runtime PostgreSQL schema migration state and seed values for `service_config` (defined outside this shard in Alembic migrations).
- UNKNOWN: External `LlmClient.generate` implementation semantics (retries, timeouts, exact response keys beyond `result_json` / `structured_output`).
- UNKNOWN: SQLAlchemy `AsyncSession` / `async_sessionmaker` configuration (`expire_on_commit`, pooling, isolation level), which is wired outside this shard.
