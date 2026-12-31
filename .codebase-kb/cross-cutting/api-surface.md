---
doc: cross-cutting/api-surface
title: Cross-Cutting HTTP API Surface
kind: cross-cutting
covers:
  - services/*/src/*/api/*.py
verified: true
---

# Cross-Cutting HTTP API Surface

## 1. Purpose
This document enumerates every FastAPI route decorator across the seven microservices (82 total HTTP endpoints), grouped by service, along with its handler name and source location. [services/conversation-brain/src/conversation_brain/api/router.py:73-74]

## 2. Routes by service

### `astrology-kundli` (port `8005`, 10 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/astrology-kundli/src/astrology_kundli/api/health_router.py:17-18] |
| GET | /readyz | `readyz` | [services/astrology-kundli/src/astrology_kundli/api/health_router.py:23-24] |
| POST | /v1/locations/resolve | `resolve_location` | [services/astrology-kundli/src/astrology_kundli/api/router.py:86-90] |
| POST | /v1/kundlis | `create_or_get_kundli` | [services/astrology-kundli/src/astrology_kundli/api/router.py:131-135] |
| GET | /v1/kundlis/{kundli_id} | `get_kundli` | [services/astrology-kundli/src/astrology_kundli/api/router.py:177-181] |
| GET | /v1/kundlis/{kundli_id}/transits | `get_transits` | [services/astrology-kundli/src/astrology_kundli/api/router.py:216-220] |
| POST | /v1/kundlis/{kundli_id}/chart-image | `generate_chart_image` | [services/astrology-kundli/src/astrology_kundli/api/router.py:312-316] |
| GET | /v1/admin/config | `get_admin_config` | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:47-51] |
| PATCH | /v1/admin/config | `patch_admin_config` | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:67-71] |
| GET | /v1/admin/metrics | `get_admin_metrics` | [services/astrology-kundli/src/astrology_kundli/api/admin_router.py:98-102] |

### `conversation-brain` (port `8004`, 12 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/conversation-brain/src/conversation_brain/api/health_router.py:13-14] |
| GET | /readyz | `readyz` | [services/conversation-brain/src/conversation_brain/api/health_router.py:18-19] |
| POST | /v1/turns | `receive_turn` | [services/conversation-brain/src/conversation_brain/api/router.py:73-74] |
| POST | /v1/callbacks/delivery-status | `callback_delivery_status` | [services/conversation-brain/src/conversation_brain/api/router.py:132-136] |
| POST | /v1/callbacks/payment-confirmed | `callback_payment_confirmed` | [services/conversation-brain/src/conversation_brain/api/router.py:175-179] |
| POST | /v1/callbacks/credits-released | `callback_credits_released` | [services/conversation-brain/src/conversation_brain/api/router.py:220-224] |
| POST | /v1/admin/users/{user_id}/resume | `resume_user` | [services/conversation-brain/src/conversation_brain/api/admin_router.py:29-33] |
| PATCH | /v1/admin/users/{user_id}/routing | `update_user_routing` | [services/conversation-brain/src/conversation_brain/api/admin_router.py:59-63] |
| DELETE | /v1/admin/users/{user_id} | `delete_user` | [services/conversation-brain/src/conversation_brain/api/admin_router.py:94-98] |
| GET | /v1/admin/config | `get_config` | [services/conversation-brain/src/conversation_brain/api/admin_router.py:123-127] |
| PATCH | /v1/admin/config | `patch_config` | [services/conversation-brain/src/conversation_brain/api/admin_router.py:144-148] |
| GET | /v1/admin/metrics | `get_metrics` | [services/conversation-brain/src/conversation_brain/api/admin_router.py:170-174] |

### `llm` (port `8003`, 7 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/llm/src/llm_service/api/health_router.py:13-14] |
| GET | /readyz | `readyz` | [services/llm/src/llm_service/api/health_router.py:19-20] |
| POST | /v1/generate | `generate` | [services/llm/src/llm_service/api/router.py:26-27] |
| GET | /v1/admin/config | `get_admin_config` | [services/llm/src/llm_service/api/admin_router.py:46-47] |
| PATCH | /v1/admin/config | `patch_admin_config` | [services/llm/src/llm_service/api/admin_router.py:65-66] |
| PUT | /v1/admin/provider-keys | `upsert_provider_key` | [services/llm/src/llm_service/api/admin_router.py:108-112] |
| GET | /v1/admin/metrics | `get_admin_metrics` | [services/llm/src/llm_service/api/admin_router.py:143-144] |

### `media-storage` (port `8007`, 11 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/media-storage/src/media_storage/api/health_router.py:13-14] |
| GET | /readyz | `readyz` | [services/media-storage/src/media_storage/api/health_router.py:19-20] |
| POST | /v1/media | `store_media` | [services/media-storage/src/media_storage/api/router.py:215-216] |
| GET | /v1/media/{media_id} | `get_media_info` | [services/media-storage/src/media_storage/api/router.py:249-250] |
| DELETE | /v1/media/{media_id} | `delete_media` | [services/media-storage/src/media_storage/api/router.py:289-290] |
| POST | /v1/media/batch-delete | `batch_delete_media` | [services/media-storage/src/media_storage/api/router.py:319-320] |
| POST | /v1/media/{media_id}/temp-link | `issue_temp_link` | [services/media-storage/src/media_storage/api/router.py:346-347] |
| GET | /v1/internal/download/{token} | `download_media` | [services/media-storage/src/media_storage/api/router.py:383-384] |
| GET | /v1/admin/config | `get_admin_config` | [services/media-storage/src/media_storage/api/admin_router.py:27-28] |
| PATCH | /v1/admin/config | `patch_admin_config` | [services/media-storage/src/media_storage/api/admin_router.py:47-48] |
| GET | /v1/admin/metrics | `get_admin_metrics` | [services/media-storage/src/media_storage/api/admin_router.py:81-82] |

### `messaging-gateway` (port `8001`, 12 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/messaging-gateway/src/messaging_gateway/api/health_router.py:11-12] |
| GET | /readyz | `readyz` | [services/messaging-gateway/src/messaging_gateway/api/health_router.py:17-18] |
| GET | /v1/webhooks/{channel} | `verify_channel_webhook` | [services/messaging-gateway/src/messaging_gateway/api/router.py:27-28] |
| POST | /v1/webhooks/{channel} | `receive_channel_webhook` | [services/messaging-gateway/src/messaging_gateway/api/router.py:38-39] |
| POST | /v1/messages | `send_message` | [services/messaging-gateway/src/messaging_gateway/api/router.py:64-65] |
| POST | /v1/activity/typing | `show_typing` | [services/messaging-gateway/src/messaging_gateway/api/router.py:93-94] |
| GET | /v1/users/{channel}/{channel_user_id}/reachability | `check_reachability` | [services/messaging-gateway/src/messaging_gateway/api/router.py:112-116] |
| GET | /v1/admin/metrics | `get_metrics` | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:22-23] |
| GET | /v1/admin/config | `get_config` | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:36-37] |
| PATCH | /v1/admin/config | `patch_config` | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:50-51] |
| POST | /v1/admin/blocklist | `manage_blocklist` | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:66-67] |
| POST | /v1/admin/allowlist | `manage_allowlist` | [services/messaging-gateway/src/messaging_gateway/api/admin_router.py:88-89] |

### `orders-payments` (port `8006`, 21 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/orders-payments/src/orders_payments/api/health_router.py:13-14] |
| GET | /readyz | `readyz` | [services/orders-payments/src/orders_payments/api/health_router.py:18-19] |
| POST | /v1/entitlements/check | `check_entitlement` | [services/orders-payments/src/orders_payments/api/router.py:57-61] |
| POST | /v1/holds | `reserve_hold` | [services/orders-payments/src/orders_payments/api/router.py:99-103] |
| POST | /v1/holds/{hold_id}/heartbeat | `heartbeat_hold` | [services/orders-payments/src/orders_payments/api/router.py:144-148] |
| POST | /v1/holds/{hold_id}/commit | `commit_hold` | [services/orders-payments/src/orders_payments/api/router.py:180-184] |
| POST | /v1/holds/{hold_id}/release | `release_hold` | [services/orders-payments/src/orders_payments/api/router.py:221-225] |
| POST | /v1/credits/spend | `direct_spend_credits` | [services/orders-payments/src/orders_payments/api/router.py:264-268] |
| GET | /v1/catalog/offers | `get_catalog_offers` | [services/orders-payments/src/orders_payments/api/router.py:304-308] |
| GET | /v1/users/{user_id}/balance-history | `get_balance_history` | [services/orders-payments/src/orders_payments/api/router.py:375-379] |
| POST | /v1/payments/start | `start_payment` | [services/orders-payments/src/orders_payments/api/router.py:432-436] |
| POST | /v1/manual-claims | `submit_manual_claim` | [services/orders-payments/src/orders_payments/api/router.py:488-492] |
| POST | /v1/webhooks/razorpay | `ingest_razorpay_webhook` | [services/orders-payments/src/orders_payments/api/webhook_router.py:23-27] |
| POST | /v1/admin/manual-claims/{claim_id}/approve | `approve_manual_claim` | [services/orders-payments/src/orders_payments/api/admin_router.py:48-52] |
| POST | /v1/admin/manual-claims/{claim_id}/reject | `reject_manual_claim` | [services/orders-payments/src/orders_payments/api/admin_router.py:96-100] |
| POST | /v1/admin/orders/{order_id}/refund | `refund_payment_order` | [services/orders-payments/src/orders_payments/api/admin_router.py:142-146] |
| POST | /v1/admin/service-orders/{service_order_id}/reverse | `reverse_service_order` | [services/orders-payments/src/orders_payments/api/admin_router.py:181-185] |
| POST | /v1/admin/credits/adjust | `adjust_credits` | [services/orders-payments/src/orders_payments/api/admin_router.py:220-224] |
| GET | /v1/admin/config | `get_admin_config` | [services/orders-payments/src/orders_payments/api/admin_router.py:259-263] |
| PATCH | /v1/admin/config | `patch_admin_config` | [services/orders-payments/src/orders_payments/api/admin_router.py:280-284] |
| GET | /v1/admin/metrics | `get_admin_metrics` | [services/orders-payments/src/orders_payments/api/admin_router.py:305-309] |

### `voice-speech` (port `8002`, 9 routes)
| Method | Path | Handler | Source |
| :--- | :--- | :--- | :--- |
| GET | /healthz | `healthz` | [services/voice-speech/src/voice_speech/api/health_router.py:11-12] |
| GET | /readyz | `readyz` | [services/voice-speech/src/voice_speech/api/health_router.py:17-18] |
| POST | /v1/stt | `transcribe_voice` | [services/voice-speech/src/voice_speech/api/router.py:25-26] |
| POST | /v1/tts | `generate_voice` | [services/voice-speech/src/voice_speech/api/router.py:59-60] |
| GET | /v1/admin/config | `get_admin_config` | [services/voice-speech/src/voice_speech/api/admin_router.py:42-43] |
| PATCH | /v1/admin/config | `patch_admin_config` | [services/voice-speech/src/voice_speech/api/admin_router.py:60-61] |
| GET | /v1/admin/personas | `list_admin_personas` | [services/voice-speech/src/voice_speech/api/admin_router.py:80-81] |
| PUT | /v1/admin/personas | `upsert_admin_persona` | [services/voice-speech/src/voice_speech/api/admin_router.py:98-99] |
| GET | /v1/admin/metrics | `get_admin_metrics` | [services/voice-speech/src/voice_speech/api/admin_router.py:130-131] |

## 3. Completeness checks
- Completeness grep: python3 .codebase-kb/tools/grep.py "@.*router\.(get|post|put|patch|delete)" --path services (82 matches in 22 files). [services/astrology-kundli/src/astrology_kundli/api/router.py:86-90]
- Auth requirements for internal, admin, and webhook routes are documented in [auth.md](auth.md). [libs/shared/src/shared/auth.py:14-96]
- Note: messaging-gateway webhook routes use the parameterized path `/webhooks/{channel}` under `prefix="/v1"`, making the full mounted path `/v1/webhooks/{channel}` (dispatched via `adapter_registry.get(channel)`). [services/messaging-gateway/src/messaging_gateway/api/router.py:24-45]
