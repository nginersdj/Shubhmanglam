# Cross-Service Events & Signals Contract (v1.0)

*In v1, internal signals are delivered via **synchronous REST callbacks** backed by the producer's durable Postgres outbox/worker (`D-006`, `D-015`). Every signal carries the transport-neutral envelope (`D-008`) so any signal can be routed over a message broker later with zero schema changes.*

---

## Common Signal Envelope (`D-008`)

```json
{
  "schema_version": "1.0",
  "event_id": "evt_019...",
  "event_type": "<event_name>",
  "occurred_at": "2026-12-24T10:00:00Z",
  "trace_id": "trc_019...",
  "turn_id": "trn_019...",
  "payload": {}
}
```

---

## Signal Catalog

### 1. `user.turn.received`
- **Producer:** `messaging-gateway` (`worker/` after burst settling + parallel STT per `D-013`)
- **Consumer:** `conversation-brain` (`POST /v1/turns`)
- **Delivery Guarantee:** At-least-once (Gateway retries on 5xx/timeout with exponential backoff; Brain deduplicates by `turn_id`).
- **Payload Schema:**
  ```json
  {
    "turn_id": "trn_019...",
    "channel": "whatsapp",
    "channel_user_id": "919876543210",
    "is_burst_combined": true,
    "received_at": "2026-12-24T10:00:00Z",
    "items": [
      {
        "item_index": 0,
        "original_modality": "voice",
        "text": "Meri shaadi kab hogi pandit ji",
        "detected_language": "hinglish",
        "audio_media_id": "med_019...",
        "audio_duration_sec": 6.4,
        "interactive_reply": null,
        "arrived_at": "2026-12-24T09:59:42Z"
      }
    ]
  }
  ```
- **Interactive Item Mapping (`D-025`, `D-065`):** When `original_modality == "interactive"`, `text` is derived deterministically (`button_reply` → `title`, `list_reply` → `title`, `flow_response` → `body` or JSON string of `response_json`) and `interactive_reply` carries the canonical `conversation-brain.yaml` typed object:
  - `{"reply_type": "button_reply", "id": "<btn_id>", "title": "<btn_title>"}`
  - `{"reply_type": "list_reply", "id": "<row_id>", "title": "<row_title>", "description": "<optional>"}`
  - `{"reply_type": "flow_response", "flow_token": "<optional>", "response_json": { ... }}`

### 2. `message.delivery.updated`
- **Producer:** `messaging-gateway` (triggered by WhatsApp delivery status webhook)
- **Consumer:** `conversation-brain` (`POST /v1/callbacks/delivery-status`)
- **Delivery Guarantee:** At-least-once (deduplicated by `event_id` and monotonic status order `Accepted → Delivered → Read`).
- **Payload Schema:**
  ```json
  {
    "message_id": "msg_019...",
    "turn_id": "trn_019...",
    "channel": "whatsapp",
    "channel_user_id": "919876543210",
    "status": "Delivered",
    "failure_reason": null,
    "updated_at": "2026-12-24T10:01:05Z"
  }
  ```

### 3. `payment.confirmed`
- **Producer:** `orders-payments` (`worker/` after atomic credit grant from Razorpay webhook or Manual UPI approval)
- **Consumer:** `conversation-brain` **ONLY** (`POST /v1/callbacks/payment-confirmed`, `REQ-PAY-019`)
- **Delivery Guarantee:** At-least-once via Postgres outbox with exponential backoff; Brain deduplicates by `event_id` and calls `messaging-gateway` `Check Reachability` before messaging user (`REQ-CONV-021`).
- **Payload Schema:** (`verification_source` is strictly `"automatic_gateway"` for Razorpay webhooks or `"manual_admin"` for operator/signed-link manual UPI approvals, matching `conversation-brain.yaml`.)
  ```json
  {
    "order_id": "ord_019...",
    "user_id": "usr_019...",
    "pack_id": "pack_3_questions",
    "credits_granted": 3,
    "new_available_balance": 3,
    "verification_source": "automatic_gateway",
    "amount": { "amount_minor": 9900, "currency": "INR" }
  }
  ```

### 4. `credits.released`
- **Producer:** `orders-payments` (`worker/` on `caller_release`, `timeout_auto_release`, or `admin_refund`)
- **Consumer:** `conversation-brain` **ONLY** (`POST /v1/callbacks/credits-released`, `REQ-PAY-023`)
- **Delivery Guarantee:** At-least-once via Postgres outbox; Brain deduplicates by `event_id`, skips duplicate user notice if `caller_release` was already handled in-turn, and checks reachability before messaging user.
- **Payload Schema:** (`hold_id` is `nullable` so `admin_refund` callbacks for `DIRECT_SPEND` or `PaymentOrder` refunds work cleanly per `D-020`; `release_reason` is strictly `caller_release | timeout_auto_release | admin_refund`, with any free-form caller reason carried in `note`.)
  ```json
  {
    "hold_id": "hld_019...",
    "user_id": "usr_019...",
    "credits_released": 1,
    "new_available_balance": 3,
    "release_reason": "timeout_auto_release",
    "note": null
  }
  ```

### 5. `operator.resume` (Admin-Ready Hook)
- **Producer:** Future Admin Service / Ops CLI (`X-Admin-Api-Key` + `X-Operator-Id`)
- **Consumer:** `conversation-brain` (`POST /v1/admin/users/{user_id}/resume`)
- **Delivery Guarantee:** Idempotent sync REST call clearing `abuse_paused` flag (`F-028`).

### 6. `ops.alert.emitted` (Pluggable Alert Sink, `D-009`)
- **Producer:** All 7 services via `libs/shared/alerts.py`
- **Consumer:** `StdoutJsonAlertSink` (always on in v1) + optional `WebhookAlertSink` (when `ALERT_WEBHOOK_URL` is configured).
- **Delivery Guarantee:** Best-effort fire-and-forget for webhook; always logged synchronously to `stdout`.
- **Payload Schema:**
  ```json
  {
    "service": "orders-payments",
    "severity": "critical",
    "category": "duplicate_utr_cross_user",
    "message": "UTR submitted by another user",
    "context": { "user_id": "usr_019...", "order_id": "ord_019..." }
  }
  ```
