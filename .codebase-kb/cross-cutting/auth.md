---
doc: cross-cutting/auth
title: Cross-Cutting Authentication and Security
kind: cross-cutting
covers:
  - libs/shared/src/shared/auth.py
  - libs/shared/src/shared/http_client.py
verified: true
---

# Cross-Cutting Authentication and Security

## 1. Purpose
Shared authentication in `libs/shared/src/shared/auth.py` implements service-to-service API keys, operator-attributed admin API keys, and HMAC-SHA256 webhook signature checks. [libs/shared/src/shared/auth.py:1-96]

## 2. Mechanisms
| Mechanism | Function | Env var / secret | Required headers | Failure response | Source |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Internal service auth | `verify_internal_api_key` | `INTERNAL_API_KEY` (via `os.environ.get`) | `X-Internal-Api-Key`, `X-Caller-Service` | `401` (`"UNAUTHORIZED"`) on missing/empty/wrong key; `403` (`"FORBIDDEN"`) on blank caller header | [libs/shared/src/shared/auth.py:49-82] |
| Admin operator auth | `verify_admin_api_key` | `ADMIN_API_KEY` (via `os.environ.get`) | `X-Admin-Api-Key`, `X-Operator-Id` | `401` (`"UNAUTHORIZED"`) on missing/empty/wrong key; `403` (`"FORBIDDEN"`) on blank operator header | [libs/shared/src/shared/auth.py:49-67] [libs/shared/src/shared/auth.py:85-96] |
| WhatsApp webhook HMAC | `verify_whatsapp_signature` | `secret` parameter | `X-Hub-Signature-256` (`sha256=<hex>`) | returns `False` | [libs/shared/src/shared/auth.py:22-30] |
| Razorpay webhook HMAC | `verify_razorpay_signature` | `secret` parameter | `X-Razorpay-Signature` (`<hex>`) | returns `False` | [libs/shared/src/shared/auth.py:33-38] |

## 3. Constant-time comparison and fail-closed behaviour
- `_constant_time_equals` uses `hmac.compare_digest` over UTF-8 encoded bytes. [libs/shared/src/shared/auth.py:18-19]
- `_verify_api_key_and_header` fails closed with HTTP `401` when `expected_key` is empty in `os.environ`. [libs/shared/src/shared/auth.py:49-60]
- `SharedHttpClient._build_headers` populates `X-Caller-Service`, `X-Internal-Api-Key`, and propagates `X-Trace-Id`, `X-Turn-Id`, and `X-Idempotency-Key` on outbound internal requests. [libs/shared/src/shared/http_client.py:39-60]

## 4. Completeness checks
- UNKNOWN: completeness grep for auth dependencies across all service routers was not run in this doc; individual router auth dependencies are documented in each service's entry shard.
- Note: llm stores provider API keys encrypted with `llm_key_encryption_key`, and orders-payments signs approval tokens with `approval_token_secret`; those service-specific schemes are documented in their respective module PRDs (llm-adapters and orders-payments-domain). [services/llm/src/llm_service/settings.py:20-20] [services/orders-payments/src/orders_payments/settings.py:22-22]
