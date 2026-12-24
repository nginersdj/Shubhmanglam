# Data Ownership Contract (v1.0)

*Rule (`D-001`, `D-003`): Every data entity has **exactly one** owning service and lives exclusively in that service's logical PostgreSQL database. Other services may only store opaque foreign IDs (prefixed UUIDv7 strings, `D-008`) and read/mutate via that owner's `/v1/` REST API.*

| Entity | Owning Service | Logical DB | Foreign IDs Referenced | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `BlocklistEntry` | `messaging-gateway` | `db_gateway` | — | Uniform across channels (`REQ-MSG-011`) |
| `AllowlistEntry` | `messaging-gateway` | `db_gateway` | — | Includes `is_tester` flag (`REQ-MSG-012`) |
| `ChannelSessionState` | `messaging-gateway` | `db_gateway` | — | 24h window (`last_inbound_at`) & 15m active session (`last_activity_at`) |
| `InboundDedupRecord` | `messaging-gateway` | `db_gateway` | — | Provider inbound message ID dedup (`REQ-MSG-019`) |
| `BurstBuffer` / `BurstItem` | `messaging-gateway` | `db_gateway` | `med_*` (voice) | Persisted for restart-safe settling (`D-015`) |
| `OutboundMessageRecord` | `messaging-gateway` | `db_gateway` | `med_*`, `trn_*` | Delivery lifecycle (`Accepted`/`Delivered`/`Read`/`Failed`/`Uncertain`) |
| `NoticeCooldown` | `messaging-gateway` | `db_gateway` | — | 5m rate-limit cooldown per user (`REQ-MSG-015`) |
| `CallbackOutbox` | `messaging-gateway` | `db_gateway` | `evt_*`, `trn_*` | Durable retry queue for Brain callbacks (`user.turn.received`, `message.delivery.updated`) |
| `PersonaProfile` | `voice-speech` | `db_voice` | — | Pandit-ji default 0.85×, pronunciation dict, pauses (`REQ-VOICE-020`) |
| `SttTranscriptCache` | `voice-speech` | `db_voice` | `med_*` | Deduplicates STT by `audio_media_id` (`REQ-VOICE-011`) |
| `VoiceUsageLog` / `DailyVoiceCounter` | `voice-speech` | `db_voice` | `trn_*` | 120k TTS chars/day (30% paid reserve), 1,000 STT min/day (`00:00 IST`) |
| `VoiceProviderHealth` | `voice-speech` | `db_voice` | — | STT/TTS provider order & bypass state |
| `LlmProviderKey` | `llm` | `db_llm` | — | Fernet-encrypted external API keys (`D-007`, `REQ-LLM-025`) |
| `LlmProviderCircuit` | `llm` | `db_llm` | — | 3 consecutive failures → 60s cooldown (`REQ-LLM-015`) |
| `LlmTaskProfile` | `llm` | `db_llm` | — | 11 v1 task types, separate Live/Offline backup chains |
| `LlmBudgetPolicy` / `LlmBudgetCounter` | `llm` | `db_llm` | — | Daily/monthly spend & call caps (global, mode, `source_tag`) |
| `LlmResponseCache` | `llm` | `db_llm` | — | 24h TTL cache (`D-004` Postgres `KeyValueStore`) |
| `LlmUsageLog` | `llm` | `db_llm` | `trc_*` | PII-safe metadata/cost only; zero raw prompt/output (`F-023`) |
| `UserAccount` | `conversation-brain` | `db_brain` | — | Canonical `usr_*`, channel mapping, consent, opt-out, abuse strikes, prefs |
| `BirthProfile` | `conversation-brain` | `db_brain` | `knd_*`, `med_*` | Self & family profiles, read-back count, confirmation state |
| `ConversationState` | `conversation-brain` | `db_brain` | `hld_*`, `trn_*` | Active flow, probing workflow state (`D-014`), scratchpad, paywall counters |
| `TurnQueueItem` | `conversation-brain` | `db_brain` | `trn_*` | Per-user serialized turn queue (`D-013`, `D-015`) |
| `UserLongTermMemory` | `conversation-brain` | `db_brain` | — | ~14 life facts, core worry, mood (`REQ-CONV-014`) |
| `ChatMessage` / `CompactedSummary` | `conversation-brain` | `db_brain` | `trn_*`, `msg_*`, `med_*` | Sliding window + 60% context compaction (`REQ-CONV-014`) |
| `ShadowTrialLog` | `conversation-brain` | `db_brain` | `trn_*` | Live vs Shadow comparison & guardrail flags (`REQ-CONV-005`) |
| `CrisisCheckInJob` | `conversation-brain` | `db_brain` | `trn_*` | Persisted 30m self-harm care check-in (`D-015`) |
| `DelayedFlowJob` | `conversation-brain` | `db_brain` | `usr_*` | Persisted `90s` post-payment settle & `120s` paid probe timeout jobs |
| `ProcessedEvent` | `conversation-brain` | `db_brain` | `evt_*` | Inbound callback deduplication (`payment.confirmed`, `credits.released`, `delivery.updated`) |
| `HoldSettlementOutbox` | `conversation-brain` | `db_brain` | `hld_*`, `trn_*` | Durable retry queue for `commit`/`release` calls to `orders-payments` |
| `NotifiedReleasedHold` | `conversation-brain` | `db_brain` | `hld_*` | Suppresses duplicate user apology when `caller_release` was handled in-turn |
| `KundliSnapshot` | `astrology-kundli` | `db_astrology` | `med_*` (chart image) | Immutable `knd_*` keyed by normalized birth fingerprint; zero PII (`REQ-ASTRO-002`) |
| `DailyTransitCache` | `astrology-kundli` | `db_astrology` | — | Global once-per-day slow-planet transits (`REQ-ASTRO-019`) |
| `IndianGazetteer` | `astrology-kundli` | `db_astrology` | — | Bundled read-only Indian cities/districts JSON (`REQ-ASTRO-005`) |
| `ApiQuotaCounter` | `astrology-kundli` | `db_astrology` | — | Daily/monthly Prokerala quota tracking (`REQ-ASTRO-029`) |
| `CatalogItem` | `orders-payments` | `db_orders` | — | Credit packs & billable actions (`REQ-PAY-004`) |
| `DiscountRule` | `orders-payments` | `db_orders` | — | Time-based & user-focused selective stacking (`REQ-PAY-012`) |
| `UserWallet` / `CreditGrant` / `UnlockedProfile` | `orders-payments` | `db_orders` | `usr_*` | Universal balance, lazy welcome grant, edit & per-profile unlock authority |
| `CreditLedgerEntry` | `orders-payments` | `db_orders` | `usr_*`, `hld_*`, `ord_*` | Immutable append-only ledger; anonymized on manual deletion (`F-023`) |
| `CreditHold` | `orders-payments` | `db_orders` | `usr_*`, `trn_*` | Single active hold/user, `last_heartbeat_at`, 10m orphan auto-release |
| `PaymentOrder` | `orders-payments` | `db_orders` | `usr_*` | Real-money credit pack purchase orders (Razorpay / Manual UPI) |
| `ManualPaymentClaim` | `orders-payments` | `db_orders` | `usr_*`, `ord_*` | Unique UTR across non-rejected claims, 72h approval token & expiry |
| `ServiceOrder` | `orders-payments` | `db_orders` | `usr_*`, `hld_*` | Credit-spent service orders (`Held → Preparing → Delivered/Released/Reversed`) |
| `IdempotencyRecord` / `CallbackOutbox` / `WebhookJob` | `orders-payments` | `db_orders` | `evt_*` | At-most-once mutations, Razorpay webhook dedup/retry, durable Brain callback retries |
| `MediaRecord` | `media-storage` | `db_media` | — | Opaque `med_*`, category, size, format, `expires_at`, storage key; zero PII |
| `TempAccessLink` | `media-storage` | `db_media` | `med_*` | 0..1 active internal link per `med_*` (5m base, +3m sliding) (`REQ-MEDIA-007`) |
| `IdempotencyRecord` / `CleanupRun` | `media-storage` | `db_media` | `med_*` | At-most-once store/delete mutations & daily `02:00 IST` TTL cleanup runs |
| `ServiceConfig` | **Each of the 7 services** | Own DB | — | Runtime key/value config seeded from defaults (`D-009`) |
