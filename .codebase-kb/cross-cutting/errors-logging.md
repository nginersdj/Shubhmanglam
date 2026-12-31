---
doc: cross-cutting/errors-logging
title: Cross-Cutting Errors, Logging, and Alerts
kind: cross-cutting
covers:
  - libs/shared/src/shared/errors.py
  - libs/shared/src/shared/envelope.py
  - libs/shared/src/shared/logging.py
  - libs/shared/src/shared/alerts.py
verified: true
---

# Cross-Cutting Errors, Logging, and Alerts

## 1. Purpose
Shared utilities in `libs/shared` standardize HTTP error envelopes (ApiResponse / ErrorDetail), FastAPI exception handlers, structured JSON logging (`structlog`), trace/turn contextvars propagation, and alert emission (`StdoutJsonAlertSink` and optional `WebhookAlertSink`). [libs/shared/src/shared/errors.py:157-162] [libs/shared/src/shared/logging.py:42-59] [libs/shared/src/shared/alerts.py:98-113]

## 2. Error envelope and exception handlers
| Component | Behaviour | Source |
| :--- | :--- | :--- |
| `ErrorDetail` | Error payload with `code`, `message`, optional `details` (`extra="ignore"`) | [libs/shared/src/shared/envelope.py:11-18] |
| `ApiResponse` | Generic envelope with `schema_version`, `status`, `data`, `error`, `trace_id` (`extra="ignore"`) | [libs/shared/src/shared/envelope.py:21-30] |
| `DomainError` | Base exception storing `http_status`, `domain_status`, `message`, `details`, `code` | [libs/shared/src/shared/errors.py:18-35] |
| `_resolve_trace_id` | Reads `X-Trace-Id` header, else `get_trace_id()` contextvar, else generates a `trc_` ID via `generate_id` | [libs/shared/src/shared/errors.py:37-45] |
| `make_validation_error_handler` | Strips `"input"` from each validation error dict and returns HTTP 422 envelope | [libs/shared/src/shared/errors.py:92-128] |
| `_handle_unhandled_error` | Logs `unhandled_exception` with `path`, `trace_id`, and `exc_info`, returning HTTP `500` with `code` `"INTERNAL_ERROR"` | [libs/shared/src/shared/errors.py:134-154] |
| `register_exception_handlers` | Registers handlers for `DomainError`, `StarletteHTTPException`, `RequestValidationError`, and `Exception` | [libs/shared/src/shared/errors.py:157-162] |

## 3. Structured logging and context propagation
- `configure_logging` configures `structlog` with UTC ISO timestamps, log level, `_inject_context`, `format_exc_info`, and `JSONRenderer`, filtering at `logging.INFO`. [libs/shared/src/shared/logging.py:42-59]
- Module-level `_service_name` defaults to `"unknown"`, and context is held in three `ContextVar` slots: `shared_trace_id`, `shared_turn_id`, and `shared_extra_log_context`. [libs/shared/src/shared/logging.py:14-20]
- `bind_log_context` binds `trace_id`, `turn_id`, and extra fields in contextvars and resets tokens in `finally`. [libs/shared/src/shared/logging.py:68-97]
- `SharedHttpClient._build_headers` propagates `X-Trace-Id` and `X-Turn-Id` from contextvars when unset on outbound requests. [libs/shared/src/shared/http_client.py:39-60]

## 4. Operational alerting
- `AlertPayload` carries `service`, `severity`, `category`, `message`, and `context`. [libs/shared/src/shared/alerts.py:17-26]
- `build_alert_sink` always includes `StdoutJsonAlertSink` and adds `WebhookAlertSink` inside `CompositeAlertSink` only when `ALERT_WEBHOOK_URL` (or explicit `webhook_url`) is non-empty. [libs/shared/src/shared/alerts.py:98-113]
- `WebhookAlertSink.emit` POSTs JSON with default `timeout_seconds` `5.0`, catches `httpx.HTTPError`, and logs `alert_webhook_delivery_failed` without re-raising. [libs/shared/src/shared/alerts.py:54-84]

## 5. Completeness checks
- Six of seven services declare log_level on their BaseSettings class (voice-speech omits it), and `configure_logging` currently filters at `logging.INFO` without taking a log level parameter. [libs/shared/src/shared/logging.py:42-59]
