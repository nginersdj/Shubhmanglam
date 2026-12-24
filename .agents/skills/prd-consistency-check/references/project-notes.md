# Project notes (optional, project-specific)

These themes come from the author's current PRD set (a conversational astrology consultation product split into services such as messaging gateway, voice and speech, LLM, conversation/persona brain, and orders/payments/credits). Use them as extra things to trace when this project's PRDs are being checked. Ignore this file for other projects.

- **Channel neutrality**: the same experience across WhatsApp, the mobile app and future channels; the channel tag is for routing only.
- **Fallback ownership**: speech and LLM services return statuses and leave the user-facing fallback to the caller (text instead of voice, apology, retry later).
- **Safety / no-charge turns**: crisis, abuse and hard refusals must not cost credits and must not show payment prompts; every service on that path must honour it, and the hold-release signal must exist on the right side.
- **Credits lifecycle**: check entitlement, hold, commit, release, refund, and who signals each.
- **Language and persona**: Hindi / Hinglish / English / Devanagari and the Pandit-ji persona appear in several PRDs; wording, pace, pronunciation and locking rules must not contradict.
- **Media references**: audio, chart image and payment screenshots; trace who creates, stores, sends and receives each, and whether every hop supports the type.
- **Timers**: stuck-message thresholds, provider retry windows, credit auto-release, care check-ins, paywall cadence and approval-link validity; check them as chains.
- **Human takeover, opt-out, pause and block states**: how they interact across services.
- **Service names**: the brain service may be called "Brain", "Conversation" or "Dialogue"; orders may be called "Orders & Payments", "Payments", or "Billing". Normalise in the alias table.
