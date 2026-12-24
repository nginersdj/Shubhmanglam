# PRD layout and where cross-service claims live

Read this before extracting profiles. It describes a common PRD layout so you can map content quickly and find the sections that carry claims about other services. If the PRDs deviate, adapt: the goal is to find the same kinds of claims wherever they are written.

## Typical layout
Header (Version, Status, Scope) then, in this rough order:
1. **Overview & Vision**, often ending with guiding principles (e.g. channel-neutral, provider-agnostic, "unaware of business meaning", single source of truth). These are promises other PRDs must not break.
2. **Scope & Capabilities** table with a status per capability (Included / Out of scope / Future). Positive ownership claims live here.
3. **Common Interface**: what enters the service (requests, signals) and what leaves it. Main source for handshakes. Written in business terms ("Payment Confirmed Signal", "Check Entitlement"), not API specs.
4. **Functional Requirements**: detailed rules, many with numeric defaults.
5. **Status vocabulary** table (Status / Meaning / Expected caller action).
6. **Explicitly Out of Scope & Service Boundaries**: "Excluded capability / Owned by X" rows. These are negative ownership claims and also assertions about other services. Verify each row against X's PRD.
7. **Configurable Controls** (product/admin) with defaults.
8. **Edge Cases** (scenario / expected experience) and **Acceptance Criteria**.
Some PRDs add flow diagrams, coverage tables or behaviour matrices. Treat diagrams and tables as claims too.

## Where each kind of claim lives
| Claim type | Look in |
|---|---|
| "Service X owns Y" | Scope table; Out-of-scope tables of other PRDs; "What stays outside" columns |
| "A sends B a request or signal" | A's outbound / orchestration lists and B's "what enters" list |
| Status meanings and what callers do | Status vocabulary tables, edge cases |
| Numbers (timeouts, limits, caps, cadence) | Functional requirements, configurable controls, edge cases, acceptance criteria |
| Principles | Overview & Vision; acceptance criteria |

## Naming conventions to normalise
- The same service appears under several names (full name, short name, role name, and sometimes two services lumped together as "A & B" or "A / B"). Build an alias table in the report's services list; flag a name that maps to no known service, and any lumping that differs between PRDs.
- Filename prefixes (`01-`, `02-`, ...) are labels only. Do not infer a planned service list or build order from them.

## Recurring themes worth tracing in most multi-service PRD sets
- **Neutrality principles** (channel-neutral, vendor-neutral): each PRD that restates one must not introduce behaviour elsewhere that breaks it.
- **Unawareness principles** ("unaware of business meaning", "strictly operational"): compare against what other PRDs *require* of that service.
- **Fallback ownership**: services that return a status and leave the user-facing fallback to the caller. Check each caller specifies a response for each status it can receive.
- **Safety and no-charge paths**: any rule that something must never be charged, blocked or prompted must hold at every service on the path.
- **Lifecycle of shared resources** (balances, holds, reservations, sessions): who creates, changes, releases, and signals each step.
- **Shared references** (files, media, orders, profiles): who creates, stores, sends and receives each, and what each hop supports.
- **Timers and limits that chain along a journey** (retry windows, stuck thresholds, holds, cooldowns): see the numbers register and the timeout-chain check.
- **Escalation and alerts**: who raises, who consumes, who resumes.
- **References to an existing system** ("matches today's behaviour", "all N existing steps"): treat as completeness claims and check counts against the PRD's own tables.
