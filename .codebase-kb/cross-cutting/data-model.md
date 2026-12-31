---
doc: cross-cutting/data-model
title: Cross-Cutting Data Model
kind: cross-cutting
covers:
  - infra/postgres/init-dbs.sql
  - services/*/src/*/adapters/db/models.py
  - libs/shared/src/shared/kv_store.py
  - libs/shared/src/shared/config_store.py
verified: true
---

# Cross-Cutting Data Model

## 1. Purpose
PostgreSQL initialization provisions seven isolated logical databases—one per microservice—and grep for `__tablename__` locates 62 SQLAlchemy table declarations across the seven models.py files. [infra/postgres/init-dbs.sql:1-8] [services/astrology-kundli/src/astrology_kundli/adapters/db/models.py:34-34]

## 2. Logical databases
| Database | Owning service | Port in Compose | Table count | Cite |
| :--- | :--- | :--- | :--- | :--- |
| `db_gateway` | messaging-gateway | `8001` | 10 | [docker-compose.yml:280-284] |
| `db_voice` | voice-speech | `8002` | 7 | [docker-compose.yml:163-165] |
| `db_llm` | llm | `8003` | 7 | [docker-compose.yml:60-62] |
| `db_brain` | conversation-brain | `8004` | 15 | [docker-compose.yml:205-207] |
| `db_astrology` | astrology-kundli | `8005` | 4 | [docker-compose.yml:127-129] |
| `db_orders` | orders-payments | `8006` | 14 | [docker-compose.yml:93-95] |
| `db_media` | media-storage | `8007` | 5 | [docker-compose.yml:29-31] |

## 3. Shared utility table schemas (`libs/shared`)
| Table default | Columns | Source |
| :--- | :--- | :--- |
| `"kv_store"` | `key` (`Text`, PK), `value_json` (`JSONB`), `expires_at` (`DateTime(timezone=True)`), `updated_at` (`DateTime(timezone=True)`) | [libs/shared/src/shared/kv_store.py:132-142] |
| `"service_config"` | `key` (`Text`, PK), `value_json` (`JSONB`), `updated_at` (`DateTime(timezone=True)`), `updated_by` (`Text`) | [libs/shared/src/shared/config_store.py:63-78] |

## 4. Tables by service (62 total)

### `astrology-kundli` (`db_astrology`, 4 tables)
| Table | Source |
| :--- | :--- |
| `kundli_snapshots` | [services/astrology-kundli/src/astrology_kundli/adapters/db/models.py:34-34] |
| `daily_transit_cache` | [services/astrology-kundli/src/astrology_kundli/adapters/db/models.py:94-94] |
| `api_quota_counters` | [services/astrology-kundli/src/astrology_kundli/adapters/db/models.py:110-110] |
| `service_config` | [services/astrology-kundli/src/astrology_kundli/adapters/db/models.py:138-138] |

### `conversation-brain` (`db_brain`, 15 tables)
| Table | Source |
| :--- | :--- |
| `user_accounts` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:33-33] |
| `birth_profiles` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:105-105] |
| `conversation_states` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:164-164] |
| `turn_queue_items` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:236-236] |
| `user_long_term_memories` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:275-275] |
| `chat_messages` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:293-293] |
| `compacted_summaries` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:328-328] |
| `shadow_trial_logs` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:349-349] |
| `crisis_checkin_jobs` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:380-380] |
| `delayed_flow_jobs` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:418-418] |
| `processed_events` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:454-454] |
| `hold_settlement_outbox` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:464-464] |
| `notified_released_holds` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:499-499] |
| `outbound_notifications` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:508-508] |
| `service_config` | [services/conversation-brain/src/conversation_brain/adapters/db/models.py:554-554] |

### `llm` (`db_llm`, 7 tables)
| Table | Source |
| :--- | :--- |
| `llm_provider_keys` | [services/llm/src/llm_service/adapters/db/models.py:31-31] |
| `llm_task_profiles` | [services/llm/src/llm_service/adapters/db/models.py:51-51] |
| `llm_budget_policies` | [services/llm/src/llm_service/adapters/db/models.py:85-85] |
| `llm_budget_counters` | [services/llm/src/llm_service/adapters/db/models.py:119-119] |
| `llm_usage_logs` | [services/llm/src/llm_service/adapters/db/models.py:150-150] |
| `kv_store` | [services/llm/src/llm_service/adapters/db/models.py:203-203] |
| `service_config` | [services/llm/src/llm_service/adapters/db/models.py:225-225] |

### `media-storage` (`db_media`, 5 tables)
| Table | Source |
| :--- | :--- |
| `media_records` | [services/media-storage/src/media_storage/adapters/db/models.py:32-32] |
| `temp_access_links` | [services/media-storage/src/media_storage/adapters/db/models.py:75-75] |
| `idempotency_records` | [services/media-storage/src/media_storage/adapters/db/models.py:102-102] |
| `cleanup_runs` | [services/media-storage/src/media_storage/adapters/db/models.py:117-117] |
| `service_config` | [services/media-storage/src/media_storage/adapters/db/models.py:151-151] |

### `messaging-gateway` (`db_gateway`, 10 tables)
| Table | Source |
| :--- | :--- |
| `service_config` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:29-29] |
| `blocklist_entries` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:42-42] |
| `allowlist_entries` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:56-56] |
| `channel_session_states` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:76-76] |
| `inbound_dedup_records` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:95-95] |
| `burst_buffers` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:106-106] |
| `burst_items` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:159-159] |
| `outbound_messages` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:198-198] |
| `notice_cooldowns` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:240-240] |
| `callback_outbox` | [services/messaging-gateway/src/messaging_gateway/adapters/db/models.py:251-251] |

### `orders-payments` (`db_orders`, 14 tables)
| Table | Source |
| :--- | :--- |
| `catalog_items` | [services/orders-payments/src/orders_payments/adapters/db/models.py:30-30] |
| `discount_rules` | [services/orders-payments/src/orders_payments/adapters/db/models.py:76-76] |
| `user_wallets` | [services/orders-payments/src/orders_payments/adapters/db/models.py:132-132] |
| `service_orders` | [services/orders-payments/src/orders_payments/adapters/db/models.py:173-173] |
| `unlocked_profiles` | [services/orders-payments/src/orders_payments/adapters/db/models.py:212-212] |
| `credit_grants` | [services/orders-payments/src/orders_payments/adapters/db/models.py:227-227] |
| `credit_holds` | [services/orders-payments/src/orders_payments/adapters/db/models.py:262-262] |
| `payment_orders` | [services/orders-payments/src/orders_payments/adapters/db/models.py:314-314] |
| `manual_payment_claims` | [services/orders-payments/src/orders_payments/adapters/db/models.py:384-384] |
| `credit_ledger_entries` | [services/orders-payments/src/orders_payments/adapters/db/models.py:432-432] |
| `idempotency_records` | [services/orders-payments/src/orders_payments/adapters/db/models.py:460-460] |
| `webhook_jobs` | [services/orders-payments/src/orders_payments/adapters/db/models.py:476-476] |
| `callback_outbox` | [services/orders-payments/src/orders_payments/adapters/db/models.py:501-501] |
| `service_config` | [services/orders-payments/src/orders_payments/adapters/db/models.py:526-526] |

### `voice-speech` (`db_voice`, 7 tables)
| Table | Source |
| :--- | :--- |
| `persona_profiles` | [services/voice-speech/src/voice_speech/adapters/db/models.py:34-34] |
| `stt_transcript_cache` | [services/voice-speech/src/voice_speech/adapters/db/models.py:84-84] |
| `stt_dedup_leases` | [services/voice-speech/src/voice_speech/adapters/db/models.py:106-106] |
| `daily_voice_counters` | [services/voice-speech/src/voice_speech/adapters/db/models.py:121-121] |
| `voice_usage_logs` | [services/voice-speech/src/voice_speech/adapters/db/models.py:171-171] |
| `voice_provider_health` | [services/voice-speech/src/voice_speech/adapters/db/models.py:215-215] |
| `service_config` | [services/voice-speech/src/voice_speech/adapters/db/models.py:237-237] |

## 5. Completeness checks
- Completeness grep: python3 .codebase-kb/tools/grep.py `__tablename__` --path services (62 matches across 7 files). [services/astrology-kundli/src/astrology_kundli/adapters/db/models.py:34-34]
