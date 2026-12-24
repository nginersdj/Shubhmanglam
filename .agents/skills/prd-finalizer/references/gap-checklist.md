# PRD Self-Sufficiency & Tech-Readiness Gap Checklist

Use this checklist as the ground truth for auditing a fixed set of product PRDs
before `tech-baseline` -> `tech-prd` -> `tech-audit`.

---

## Part A — Self-Sufficiency & Scope Closure (`prd-scope-closer`)

1. **Unwritten Service References**
   - Every service name mentioned anywhere (headers, Overview, Scope, Interface,
     Out-of-Scope tables, Edge Cases, Acceptance Criteria) that does NOT have a
     PRD file in the folder.
   - For each unwritten service, list every PRD + section that depends on it and
     every capability/input/output/alert it is assumed to provide.
   - Flag as **BLOCKER** if any v1 flow cannot run without it; **MAJOR** if only
     operational/admin/secondary; **MINOR** if mentioned only as Future Scope.

2. **Ambiguous / Lumped Ownership**
   - Any data entity, state, or responsibility assigned to two services with `/`
     or `&` (e.g., "Identity & Chat History", "Brain / Chat History",
     "Messaging Gateway & Media Services").
   - Every entity (user identity, phone/channel ID mapping, conversation state,
     human takeover flag, language lock, birth profiles, Kundli/Media IDs,
     runtime settings, secrets/keys) must have **one** owning PRD.

3. **Orphaned Triggers, Signals & Alerts**
   - Inbound signals with no existing sender (e.g., "Operator Resume Signal",
     "New user created -> grant welcome credits").
   - Outbound alerts/metrics with no existing receiver or delivery channel
     (e.g., "alert operations", "surfaced for review", "manual claim alert").

4. **Legacy / Migration & Document Hygiene**
   - References to an existing/legacy system ("same experience as today",
     "Cloudflare built-in AI excluded", "R2 later", "all N existing steps")
     without stating whether v1 is greenfield or a migration.
   - Channel scaffolds or half-scoped features (e.g., "Mobile App (Scaffold)")
     whose v1 requirement is unclear.
   - PRDs still marked `Draft` or carrying `Provisional dependency on unwritten
     PRDs` headers.

---

## Part B — Tech-PRD-Kit Readiness (`prd-tech-readiness-auditor`)

5. **End-to-End Time-Budget Arithmetic**
   - Trace every multi-hop flow and sum worst-case durations:
     `burst quiet window + STT + probe/user wait + LLM (timeout × backups × retries) + TTS retry window + outbound delivery`.
   - Flag as **BLOCKER** whenever a callee's or chain's worst-case sum exceeds
     an enclosing deadline (e.g., 10-min credit hold auto-release, 6-min stuck
     voice notice, 24-hour messaging window) with no explicit budget cap or
     cancellation rule.

6. **Money, Partial Failure & Uncertain Outcomes**
   - Partial delivery of multi-part outputs (e.g., part 1 of a split voice
     reading delivered, part 2 fails): commit, release, or partial?
   - Uncertain delivery outcome (`Uncertain` status): if the caller neither
     commits nor releases, what happens when the hold auto-releases? Can a user
     get a delivered reading free or be charged twice?
   - Idempotency & concurrency: duplicate webhooks, two simultaneous messages
     from the same user, double-clicks on payment/claim, concurrent edits.

7. **Missing Cross-Service Interfaces & Signals**
   - Any behavior where Service A must know something that no interface gives it
     (e.g., Gateway letting "active sessions" through during Global Pause;
     Gateway knowing a voice turn was "processed" before firing a 6-min stuck
     notice).
   - Unspecified invocation mode where a service supports both sync and async
     (e.g., Voice & Speech sync vs async callback — which does Brain use?).

8. **Capacity, Quotas & Numeric Sanity**
   - Cross-check daily/monthly caps against per-interaction usage (e.g., daily
     TTS character cap vs average paid reading length -> how many readings/day?).
   - Check every "configurable" control for a concrete default value, valid
     bounds/constraints (e.g., stuck-voice threshold > TTS retry window), and
     a single owning service.

9. **Status Coverage, State Exits & Edge Cases**
   - Every status code a callee can return must have an explicit caller action.
   - Every conversational or order state must have an exit path (no dead ends
     when a window closes, service is paused, or user is blocked mid-flow).
   - Events arriving after a window closes (e.g., late Payment Confirmed or
     Credits Released outside the 24-hour WhatsApp window).

10. **Personal Data, Retention & Testable Acceptance Criteria**
    - What PII is stored, in which service, for how long, and how deletion/consent
      is handled (flag for user's legal review; never give legal advice).
    - Acceptance criteria that use vague words ("works correctly", "fast",
      "gracefully") without concrete observable behavior.
