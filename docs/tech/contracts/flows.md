# Cross-Service Flows & Failure Paths (v1.0)

*Authoritative sequence diagrams for all critical cross-service journeys (`D-013`, `D-014`, `D-015`).*

---

## 1. Inbound Voice Burst → Gateway STT → Pre-Queue Crisis Bypass (`D-013`)

```mermaid
sequenceDiagram
    participant WA as WhatsApp
    participant GW as messaging-gateway
    participant MS as media-storage
    participant VS as voice-speech
    participant BR as conversation-brain

    WA->>GW: Webhook (voice note + text burst)
    GW->>GW: Verify HMAC, dedup, check Blocklist/Allowlist/Pause; persist BurstItem (media_fetch_status=pending) & ACK 200 (<500ms)
    GW->>MS: Worker (1s poll): POST /v1/media (source_url, category=user_voice_notes)
    alt Store Media fails (30s timeout / storage error)
        MS-->>GW: Source Download Failed / Storage Unavailable
        GW->>GW: Mark entire BurstBuffer status=failed (never forward partial burst, D-024)
        GW->>WA: Rate-limited (5m) "Please try again or type" + Ops Alert
    else Store Media succeeds
        MS-->>GW: Success (med_xxx)
        GW->>GW: Persist BurstBuffer (settle 6-34s, cap 60s/5 items)
        GW->>VS: Parallel POST /v1/stt (audio_media_id=med_xxx)
        alt STT fails or Needs Clarification (<=180s)
            VS-->>GW: Needs Clarification / Provider Failed
            GW->>WA: Rate-limited (5m) "Couldn't hear clearly, please try again"
        else STT succeeds
            VS-->>GW: Success (transcript, detected_language)
            GW->>BR: POST /v1/turns (text + original_modality=voice + med_xxx)
            BR->>BR: Pure deterministic Crisis/Self-Harm check (0 LLM, 0 Voice)
            alt Crisis / Self-Harm detected
                BR->>GW: POST /v1/messages (Tele-MANAS 14416 text, bypasses queue)
                BR->>BR: Emit Urgent Alert + schedule 30m check-in in db_brain
            else Normal turn
                BR->>BR: Acquire per-user lock OR enqueue Turn 2 (send 1 wait notice if Turn 1 is paid)
            end
        end
    end
```

---

## 2. Birth Collection → Bundled Gazetteer → Kundli & Chart Image (`REQ-ASTRO-005`, `REQ-ASTRO-022`)

```mermaid
sequenceDiagram
    participant BR as conversation-brain
    participant AS as astrology-kundli
    participant PK as Prokerala (External)
    participant MS as media-storage

    BR->>AS: POST /v1/locations/resolve (query="Jaipur")
    AS-->>BR: Success (city, state, lat, lon, Asia/Kolkata) OR candidates list
    BR->>AS: POST /v1/kundlis (birth_date, birth_time, time_accuracy, latitude, longitude, timezone)
    AS->>AS: Check normalized birth fingerprint cache
    alt Cache Miss
        AS->>PK: Fetch Lagna + 9 grahas (15s timeout)
        alt Prokerala timeout / error / cap reached
            AS->>AS: Auto-fallback to pyswisseph (Lahiri) + Ops Alert
        end
        AS->>AS: Compute D1, D9, Vimshottari Dasha, 24 Yogas; persist immutable knd_xxx
    end
    AS-->>BR: Success (knd_xxx, chart_data, boundary_caution)
    BR->>AS: POST /v1/kundlis/{knd_xxx}/chart-image
    AS->>AS: Render 1080x1350 parchment PNG via Pillow
    AS->>MS: POST /v1/media (direct upload, category=chart_images, No Expiry)
    alt Media Storage fails
        MS-->>AS: Storage Unavailable
        AS-->>BR: Image Storage Failed (+ Ops Alert; knd_xxx unaffected)
    else Media Storage succeeds
        MS-->>AS: Success (med_chart)
        AS->>AS: Link med_chart to knd_xxx
        AS-->>BR: Success (knd_xxx, med_chart)
    end
```

---

## 3. Probing → Precautionary Notice → Credit Hold → Reading → Commit/Release (`D-014`)

```mermaid
sequenceDiagram
    participant U as User
    participant GW as messaging-gateway
    participant BR as conversation-brain
    participant OP as orders-payments
    participant AS as astrology-kundli
    participant LLM as llm
    participant VS as voice-speech

    Note over BR: Probing runs in durable db_brain state (waits 10s-24h+, 0 credits held)
    U->>GW: Replies to probe / asks new astrology topic
    GW->>BR: POST /v1/turns
    alt In-context follow-up (already fetched chart context)
        BR->>LLM: POST /v1/generate (task=chat)
        BR->>GW: POST /v1/messages (0 credits deducted)
    else Fresh astrology reading required
        BR->>OP: POST /v1/entitlements/check (user_id, action)
        alt eligible == false (HTTP 200 Success, shortfall_credits > 0)
            OP-->>BR: Success (eligible=false, shortfall_credits=N)
            BR->>OP: POST /v1/payments/start (user_id, pack_id)
            BR->>GW: Send Pandit ji paywall + clickable Razorpay/UPI link
        else Eligible
            opt New paid astrology genre (not initial welcome overview)
                BR->>GW: Precautionary notice ("This will deduct N credits — proceed?")
                U->>GW: Confirms
                GW->>BR: POST /v1/turns
            end
            BR->>OP: POST /v1/holds (idempotency_key=trn_xxx)
            loop Every 60s (max 15m ceiling)
                BR->>OP: POST /v1/holds/{hld_xxx}/heartbeat
            end
            BR->>AS: GET /v1/kundlis/{knd_xxx} + GET /v1/kundlis/{knd_xxx}/transits
            BR->>LLM: POST /v1/generate (paid_reading + SAAR)
            alt LLM fails after backups
                BR->>OP: POST /v1/holds/{hld_xxx}/release (caller_release)
                BR->>GW: Send warm Pandit ji apology
            else LLM succeeds
                BR->>VS: POST /v1/tts per self-contained part (<=4000 chars, <=180s)
                Note over BR: On TTS failure/timeout, fallback that part to written text
                BR->>GW: POST /v1/messages (Part 1)
                alt Accepted or Uncertain
                    BR->>OP: POST /v1/holds/{hld_xxx}/commit (idempotency_key)
                    Note over BR: Uncertain emits Ops Alert. Send Part 2+ & SAAR best-effort.
                else Failed or Window Closed
                    BR->>OP: POST /v1/holds/{hld_xxx}/release (caller_release)
                end
            end
        end
    end
```

---

## 4. Payment Verification (Razorpay & Manual UPI) → Reachability-Gated Reply

```mermaid
sequenceDiagram
    participant U as User
    participant GW as messaging-gateway
    participant BR as conversation-brain
    participant OP as orders-payments
    participant RP as Razorpay / Operator

    alt Automatic Razorpay
        RP->>OP: POST /v1/webhooks/razorpay (HMAC verified)
        OP->>OP: Idempotent check → atomic credit grant + ledger write
    else Manual UPI
        U->>GW: Submits UTR
        GW->>BR: POST /v1/turns
        BR->>OP: POST /v1/manual-claims (user_id, utr)
        alt Cross-user duplicate UTR
            OP-->>BR: Duplicate Claim / UTR (+ Ops Alert)
        else Unique UTR
            OP->>OP: Order -> Pending Verification + 72h approval link + Ops Alert
            RP->>OP: POST /v1/admin/manual-claims/{clm_id}/approve
            OP->>OP: Atomic credit grant + ledger write
        end
    end
    OP->>BR: POST /v1/callbacks/payment-confirmed (outbox retry)
    BR->>GW: GET /v1/users/{channel}/{channel_user_id}/reachability
    alt Window Closed or Opted Out
        BR->>BR: Drop notice silently (next user message sees updated balance)
    else Reachable
        BR->>GW: Send Pandit ji payment confirmation + wait 90s for question
    end
```
