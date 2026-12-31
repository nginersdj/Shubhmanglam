---
doc: cross-cutting/config-env
title: Cross-Cutting Configuration and Environment Variables
kind: cross-cutting
covers:
  - .env.example
  - docker-compose.yml
  - libs/shared/src/shared/auth.py
  - libs/shared/src/shared/alerts.py
  - services/*/src/*/settings.py
  - services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py
verified: true
---

# Cross-Cutting Configuration and Environment Variables

## 1. Purpose
Each microservice loads environment variables via a Pydantic `BaseSettings` subclass with `extra="ignore"`. [services/messaging-gateway/src/messaging_gateway/settings.py:8-11]
INTERNAL_API_KEY, ADMIN_API_KEY, and `ALERT_WEBHOOK_URL` are also read directly from `os.environ` by `libs/shared`. [libs/shared/src/shared/auth.py:49-49] [libs/shared/src/shared/alerts.py:106-106]

## 2. Shared / platform environment variables
| Variable | Default (`.env.example` / code) | Where read | Source |
| :--- | :--- | :--- | :--- |
| `POSTGRES_USER` | `postgres` | Compose Postgres and DB URLs | [docker-compose.yml:6-6] |
| `POSTGRES_PASSWORD` | `postgres` | Compose Postgres and DB URLs | [docker-compose.yml:7-7] |
| `POSTGRES_DB` | `postgres` | Compose Postgres | [docker-compose.yml:8-8] |
| `POSTGRES_HOST` | `localhost` | .env.example / test fixtures | [.env.example:9-9] |
| `POSTGRES_PORT` | `5433` | Compose Postgres port mapping | [docker-compose.yml:10-10] |
| `INTERNAL_API_KEY` | `""` (change-me-internal-api-key in .env.example) | `verify_internal_api_key` via env | [libs/shared/src/shared/auth.py:71-82] |
| `ADMIN_API_KEY` | `""` (change-me-admin-api-key in .env.example) | `verify_admin_api_key` via env | [libs/shared/src/shared/auth.py:85-96] |
| `ALERT_WEBHOOK_URL` | `""` | `build_alert_sink` via `os.environ` | [libs/shared/src/shared/alerts.py:105-113] |
| `LOG_LEVEL` | `INFO` | Compose env / service settings | [docker-compose.yml:39-39] |

## 3. Service-specific `BaseSettings` variables

### `messaging-gateway` (`GatewaySettings` & `WhatsAppSettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_gateway"` | [services/messaging-gateway/src/messaging_gateway/settings.py:13-15] |
| `internal_api_key` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:16-16] |
| `admin_api_key` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:17-17] |
| `default_channel` | `""` (`whatsapp` in .env.example / Compose) | [services/messaging-gateway/src/messaging_gateway/settings.py:18-18] [.env.example:25-25] |
| `media_storage_url` | `"http://media-storage:8007"` | [services/messaging-gateway/src/messaging_gateway/settings.py:19-19] |
| `voice_speech_url` | `"http://voice-speech:8002"` | [services/messaging-gateway/src/messaging_gateway/settings.py:20-20] |
| `conversation_brain_url` | `"http://conversation-brain:8004"` | [services/messaging-gateway/src/messaging_gateway/settings.py:21-21] |
| `alert_webhook_url` | `""` | [services/messaging-gateway/src/messaging_gateway/settings.py:22-22] |
| `log_level` | `"INFO"` | [services/messaging-gateway/src/messaging_gateway/settings.py:23-23] |
| `GATEWAY_WHATSAPP__` `mode` | `"real"` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-16] |
| `GATEWAY_WHATSAPP__` `verify_token` | `""` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-17] |
| `GATEWAY_WHATSAPP__` `app_secret` | `""` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-18] |
| `GATEWAY_WHATSAPP__` `phone_number_id` | `""` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-19] |
| `GATEWAY_WHATSAPP__` `access_token` | `""` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-20] |
| `GATEWAY_WHATSAPP__` `api_base_url` | `"https://graph.facebook.com"` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-21] |
| `GATEWAY_WHATSAPP__` `api_version` | `"v21.0"` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-22] |
| `GATEWAY_WHATSAPP__` `timeout_sec` | `9.0` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-23] |
| `GATEWAY_WHATSAPP__` `fake_media_base_url` | `None` | [services/messaging-gateway/src/messaging_gateway/adapters/providers/whatsapp/settings.py:12-24] |

### `voice-speech` (`VoiceSpeechSettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `service_name` | `"voice-speech"` | [services/voice-speech/src/voice_speech/settings.py:15-15] |
| `port` | `8002` | [services/voice-speech/src/voice_speech/settings.py:16-16] |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_voice"` | [services/voice-speech/src/voice_speech/settings.py:17-17] |
| `media_storage_base_url` | `"http://media-storage:8007"` | [services/voice-speech/src/voice_speech/settings.py:20-20] |
| `llm_base_url` | `"http://llm:8003"` | [services/voice-speech/src/voice_speech/settings.py:21-21] |
| `navana_mode` | `"real"` (`Literal["real", "fake"]`) | [services/voice-speech/src/voice_speech/settings.py:23-23] |
| `navana_base_url` | `"https://tts.navana.ai"` | [services/voice-speech/src/voice_speech/settings.py:24-24] |
| `navana_stt_base_url` | `"https://stt.navana.ai"` | [services/voice-speech/src/voice_speech/settings.py:25-25] |
| `navana_tts_base_url` | `"https://tts.navana.ai"` | [services/voice-speech/src/voice_speech/settings.py:26-26] |
| `navana_stt_model` | `"hi-banking-v2-8khz"` | [services/voice-speech/src/voice_speech/settings.py:27-27] |
| `navana_api_key` | `""` | [services/voice-speech/src/voice_speech/settings.py:28-28] |
| `bolna_mode` | `"real"` (`Literal["real", "fake"]`) | [services/voice-speech/src/voice_speech/settings.py:29-29] |
| `bolna_base_url` | `"https://api.bolna.ai"` | [services/voice-speech/src/voice_speech/settings.py:30-30] |
| `bolna_api_key` | `""` | [services/voice-speech/src/voice_speech/settings.py:31-31] |
| `local_voice_mode` | `"fake"` (`Literal["real", "fake"]`) | [services/voice-speech/src/voice_speech/settings.py:32-32] |
| `local_voice_base_url` | `""` | [services/voice-speech/src/voice_speech/settings.py:33-33] |

### `llm` (`LlmSettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_llm"` | [services/llm/src/llm_service/settings.py:17-17] |
| `llm_key_encryption_key` | `""` | [services/llm/src/llm_service/settings.py:20-20] |
| `anthropic_api_key` | `""` | [services/llm/src/llm_service/settings.py:21-21] |
| `openai_api_key` | `""` | [services/llm/src/llm_service/settings.py:22-22] |
| `gemini_api_key` | `""` | [services/llm/src/llm_service/settings.py:23-23] |
| `groq_api_key` | `""` | [services/llm/src/llm_service/settings.py:24-24] |
| `cerebras_api_key` | `""` | [services/llm/src/llm_service/settings.py:25-25] |
| `llm_provider_mode` | `"real"` | [services/llm/src/llm_service/settings.py:26-26] |
| `port` | `8003` | [services/llm/src/llm_service/settings.py:29-29] |

### `conversation-brain` (`BrainSettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_brain"` | [services/conversation-brain/src/conversation_brain/settings.py:63-63] |
| `messaging_gateway_url` | `"http://messaging-gateway:8001"` | [services/conversation-brain/src/conversation_brain/settings.py:66-66] |
| `voice_speech_url` | `"http://voice-speech:8002"` | [services/conversation-brain/src/conversation_brain/settings.py:67-67] |
| `llm_service_url` | `"http://llm:8003"` | [services/conversation-brain/src/conversation_brain/settings.py:68-68] |
| `astrology_kundli_url` | `"http://astrology-kundli:8005"` | [services/conversation-brain/src/conversation_brain/settings.py:69-69] |
| `orders_payments_url` | `"http://orders-payments:8006"` | [services/conversation-brain/src/conversation_brain/settings.py:70-70] |
| `media_storage_url` | `"http://media-storage:8007"` | [services/conversation-brain/src/conversation_brain/settings.py:71-71] |
| `enable_workers` | `False` (`"false"` in API Compose, `"true"` in worker Compose) | [services/conversation-brain/src/conversation_brain/settings.py:74-74] [docker-compose.yml:216-216] [docker-compose.yml:261-261] |
| `strict_stage_transitions` | `False` | [services/conversation-brain/src/conversation_brain/settings.py:75-75] |
| `turn_worker_concurrency` | `20` | [services/conversation-brain/src/conversation_brain/settings.py:76-76] |
| `reading_concurrency` | `5` | [services/conversation-brain/src/conversation_brain/settings.py:77-77] |
| `db_pool_size` | `20` (`${API_DB_POOL_SIZE:-5}` in API Compose) | [services/conversation-brain/src/conversation_brain/settings.py:78-78] [docker-compose.yml:217-217] |
| `db_max_overflow` | `10` (`${API_DB_MAX_OVERFLOW:-5}` in API Compose) | [services/conversation-brain/src/conversation_brain/settings.py:79-79] [docker-compose.yml:218-218] |
| `worker_shutdown_drain_sec` | `30` | [services/conversation-brain/src/conversation_brain/settings.py:80-80] |

### `astrology-kundli` (`AstrologySettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_astrology"` | [services/astrology-kundli/src/astrology_kundli/settings.py:35-37] |
| `media_storage_base_url` | `"http://media-storage:8007"` | [services/astrology-kundli/src/astrology_kundli/settings.py:40-40] |
| `prokerala_mode` | `"real"` | [services/astrology-kundli/src/astrology_kundli/settings.py:41-41] |
| `prokerala_client_id` | `""` | [services/astrology-kundli/src/astrology_kundli/settings.py:42-42] |
| `prokerala_client_secret` | `""` | [services/astrology-kundli/src/astrology_kundli/settings.py:43-43] |
| `prokerala_base_url` | `"https://api.prokerala.com"` | [services/astrology-kundli/src/astrology_kundli/settings.py:44-44] |
| `swisseph_ephe_path` | `"services/astrology-kundli/data/ephe"` | [services/astrology-kundli/src/astrology_kundli/settings.py:45-45] |
| `gazetteer_path` | `"services/astrology-kundli/data/indian_gazetteer.json"` | [services/astrology-kundli/src/astrology_kundli/settings.py:46-46] |
| `fonts_dir` | `"services/astrology-kundli/data/fonts"` | [services/astrology-kundli/src/astrology_kundli/settings.py:47-47] |

### `orders-payments` (`OrdersSettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_orders"` | [services/orders-payments/src/orders_payments/settings.py:11-13] |
| `port` | `8006` | [services/orders-payments/src/orders_payments/settings.py:14-14] |
| `conversation_brain_base_url` | `"http://conversation-brain:8004"` | [services/orders-payments/src/orders_payments/settings.py:17-17] |
| `razorpay_mode` | `"real"` | [services/orders-payments/src/orders_payments/settings.py:18-18] |
| `razorpay_key_id` | `""` | [services/orders-payments/src/orders_payments/settings.py:19-19] |
| `razorpay_key_secret` | `""` | [services/orders-payments/src/orders_payments/settings.py:20-20] |
| `razorpay_webhook_secret` | `""` | [services/orders-payments/src/orders_payments/settings.py:21-21] |
| `approval_token_secret` | `""` | [services/orders-payments/src/orders_payments/settings.py:22-22] |
| `anonymization_salt` | `""` | [services/orders-payments/src/orders_payments/settings.py:23-23] |
| `public_admin_base_url` | `"http://localhost:8006"` | [services/orders-payments/src/orders_payments/settings.py:24-24] |

### `media-storage` (`MediaStorageSettings`)
| Field / Env var | Default | Source |
| :--- | :--- | :--- |
| `database_url` | `"postgresql+asyncpg://postgres:postgres@localhost:5433/db_media"` | [services/media-storage/src/media_storage/settings.py:13-13] |
| `media_storage_backend` | `"local_volume"` | [services/media-storage/src/media_storage/settings.py:14-14] |
| `media_storage_root` | `"/data/media"` | [services/media-storage/src/media_storage/settings.py:15-15] |
| `media_internal_base_url` | `"http://media-storage:8007"` | [services/media-storage/src/media_storage/settings.py:16-16] |
| `media_allow_private_source_urls` | `False` | [services/media-storage/src/media_storage/settings.py:17-17] |

## 4. Notable defaults & drift
- .env.example sets `NAVANA_MODE=fake` and `BOLNA_MODE=fake` while `VoiceSpeechSettings` and docker-compose.yml default both to `"real"`. [.env.example:49-54] [services/voice-speech/src/voice_speech/settings.py:23-29] [docker-compose.yml:170-175]
- .env.example defines `VOICE_PROVIDER_MODE=real` and `STORAGE_MODE=real`, which do not appear in any BaseSettings class or docker-compose.yml service block. [.env.example:27-31]
- media-storage has `MEDIA_INTERNAL_BASE_URL` while callers mix `MEDIA_STORAGE_URL` (messaging-gateway, conversation-brain) and `MEDIA_STORAGE_BASE_URL` (astrology-kundli, voice-speech). [docker-compose.yml:34-34] [docker-compose.yml:132-132] [docker-compose.yml:210-210]

## 5. Completeness checks
- Completeness greps executed: BaseSettings/SettingsConfigDict in services (21 matches in 7 files), os.environ/os.getenv/getenv in services (237 matches in 53 files, largely tests and alembic/env.py), libs (10 matches in 4 files), and tools (18 matches in 3 files); source citations cover every BaseSettings field and libs/shared env lookup. [libs/shared/src/shared/auth.py:49-49]
