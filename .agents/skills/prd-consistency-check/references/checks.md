# Cross-PRD check catalogue (requirement level)

Use as a checklist during step 4. Skip checks that do not apply and add judgment where PRDs differ. Everything concerns what the requirements say, never how they are built.

## 0. Internal consistency (inside one PRD)
- Counts and lists agree with their own tables (e.g. "all N steps" vs rows listed; "5 providers" vs providers named).
- A number or default stated in more than one section (body, configurable controls, edge cases, acceptance criteria) is the same everywhere.
- Every capability marked "Included (v1)" appears in requirements and acceptance criteria; every acceptance criterion traces to a requirement.
- Out-of-scope items are not silently required elsewhere in the same PRD.
- The PRD's stated principles are not broken by its own requirements.

## 1. Ownership claims (check both directions)
- Each capability and business concept has one owning service. Flag any claimed by two PRDs.
- For every row in an "Out of scope / Owned by X" table: does X's PRD claim it? If X's PRD exists and does not, or excludes it, that is a conflict or gap. If X is unwritten, log a pending expectation.
- Reverse: for every capability a PRD claims, do other PRDs' "Owned by" tables point to the same service?
- Overlap and orphans: duplicated jobs, or jobs mentioned in several PRDs that nobody owns.
- Lumped services: "A / B" or "A & B" naming that treats two services as one in some PRDs and separately in others.

## 2. Handshakes (requests and signals between services)
Build a matrix: for each exchange, one row per sender-receiver pair.
- Everything A says it sends or requests from B appears in B's "what enters" list (and the reverse for signals B sends to A). Flag one-sided entries.
- Same name and same meaning on both sides (e.g. a signal called differently, or carrying different information).
- Who initiates, who confirms, who retries; no step with two initiators or none.
- Information that A assumes it receives is actually listed as returned by B.

## 3. Shared vocabulary, statuses and references
- Status names reused across PRDs (e.g. budget, disabled, failed, timed-out) mean the same and lead to compatible caller actions. Flag near-duplicates with different meanings.
- Every status a service can return has a defined caller response in the PRD of each caller that uses it.
- Reference types (media references, order references, profile references) are created, passed and consumed consistently; check who owns storage and who may read.
- Enumerations and labels shared between PRDs (task types, plan names, languages, modes: text/voice/both) have identical value sets.

## 4. Business rules and numbers
- Register every numeric rule: limits, timers, caps, cadences, retry windows, defaults. Compare any that concern the same thing.
- **Timeout chains**: along each journey, check that timers are compatible. A caller's wait must not be shorter than a callee's retry window unless intended; a hold, check-in or notice timer must make sense relative to the work it covers; total time a user waits must be plausible. Flag any chain where two timers contradict or one makes the other unreachable.
- **Limit chains**: size/length limits at each hop (message size, transcript length, script length, caption length) agree so no hop accepts what the next must reject without a stated handling.
- Rules that depend on each other (for example free allowances vs. bonus grants vs. edit allowances) do not contradict.
- Lifecycle states of a concept are the same set and meaning wherever they appear.

## 5. Journey tracing across hops
Pick the main journeys (for example first contact and consent, a media message in and a reply out, payment and unlock, a failed-work refund, a safety-critical turn, human takeover, a preference or language switch). For each step:
- Which service performs it, and does that service's PRD support the *specific input* (type, size, format) the journey sends it? Trace every hop, including intermediaries.
- Is each hand-off listed on both sides?
- Failure and exception paths: who detects, who decides the fallback, who tells the user, who is alerted.
- Anything the journey needs that no service owns.

## 6. Principle leakage
- Take each principle a PRD states about itself (neutral, unaware of meaning, no pricing logic, no business rules, never holds keys). Search other PRDs for requirements that demand the opposite from that service, or that assume it already does something it excludes.
- Check that a PRD's behaviour does not depend on knowing something its collaborators say they never expose (channel, provider, price, balance).

## 7. Cross-cutting policies
- **Safety and no-charge turns**: every service on the path honours "no charge, no payment prompt, no hold" for crisis, abuse and refusals, and the release/refund signal exists on the right side.
- **Alerts and escalation**: who raises, who receives, cooldowns compatible.
- **Language and persona**: language set, locking rules, persona identity, pace and pronunciation do not contradict between the PRDs that mention them.
- **Privacy, consent and age rules**: stated once, owned once, not contradicted.
- **Opt-out, block and pause states**: how they interact across services (a blocked or opted-out user, a paused service, a closed window).

## 8. Configuration ownership
- Each configurable item is owned by exactly one service's controls. Flag the same setting configurable in two PRDs, or a PRD that expects Admin to configure something no PRD lists.
- Defaults repeated in different PRDs are the same.

## 9. Dependency picture and order
- Build the dependency picture from sections 1-2 (mark inferred links as inferred and confirm them).
- Flag cycles (synchronous needs are Blockers; asynchronous or signal-only loops are Major unless justified).
- Suggest an order: foundations first (storage, identity, config), then dependents. List unwritten PRDs and what they must provide, from the pending table.
- Flag an approved PRD that relies on a draft or unwritten one.

## 10. Ambiguity worth flagging
Only vagueness that blocks a cross-check, such as "uses the service" with no statement of what is asked, or a boundary described by two PRDs with different words and no clear overlap or gap.
