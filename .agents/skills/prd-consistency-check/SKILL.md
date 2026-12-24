---
name: prd-consistency-check
description: Verifies that a set of requirements-style microservice PRDs (Product Requirement Documents) are consistent with each other - matching ownership claims, requests and signals between services, status vocabularies, business rules and numeric limits, user journeys across services, terminology, and build order - and keeps a running list of open issues with proposed amendments. Use whenever the user is splitting a large system into microservices, writes or edits a service PRD, asks to "check", "verify", "audit", "cross-check" or "validate" PRDs against each other, asks whether PRDs conflict, overlap, have gaps or are in order, or asks which service to write or build next. Use it even if they only say "I just wrote the PRD for X" or "are my specs still aligned?". Compares PRDs to PRDs only, never to existing code.
---

# PRD Consistency Check

The author is decomposing a large codebase into microservices and writing one PRD per service, one at a time. Each PRD is written in isolation, so requirements drift apart quietly: two services claim the same job, one PRD relies on something another never promises, the same number is stated two ways, a hand-off between services is described differently on each side. These are cheap to fix while only documents exist. Your job is to catch them early, discuss them with the user, and keep a durable record.

## Scope

- Compare PRDs against each other only. There is no master plan to check against: the PRDs themselves are the source of truth, and the user may change a design at any time. Never read or compare against the existing code.
- Work at the requirement level. These PRDs describe *what* each service does and *what it exchanges with other services* (named requests, signals, statuses, reference types, limits), not how it is built. Check those exchanges. Never raise "no endpoint / schema / protocol defined" as an issue; that belongs to later design work.
- Write the report in the PRDs' own vocabulary, so the author recognises every sentence.
- PRDs usually say "Finalized". A fix therefore means a proposed amendment to a specific PRD, not a silent edit.

Before starting, read `references/prd-layout.md`: it describes a common PRD layout, which sections carry cross-service claims, and recurring themes worth tracing. If `references/project-notes.md` exists, read it too; it holds project-specific themes (optional).

This skill is tool-agnostic. It needs only the ability to read the PRD files. If you can write files, keep the report as `PRD_CONSISTENCY.md` in the PRD folder; if you cannot, output the report in your reply and ask the user to save it.

## Modes

- **Incremental** (a new or changed PRD is named): check that PRD against all others.
- **Full audit** (user asks to audit everything, or no report exists yet): check every PRD against every other.

## Workflow

### 1. Locate the PRDs and the report
Find the PRD folder (look for `prd/`, `prds/`, `docs/`, `specs/`, or ask). Look there for `PRD_CONSISTENCY.md`. If present, read it first: it contains the service list, service map, registers and issue history, so you start from known state and never re-raise resolved issues. If absent, create it from `assets/report-template.md`.

### 2. List the services from the PRDs themselves
Build the service list only from what the PRDs say: every service that has a PRD, plus every service that PRDs *mention* but that has no PRD yet (from "Owned By" tables, "Where It Belongs" columns, "What Stays Outside" columns and capability lists). Do not rely on filename numbers or any external plan. Normalise names: PRDs refer to the same service in several ways (full name, short name, role name); keep an alias table and flag any name that matches no known service, or one service described under different boundaries in different PRDs.

### 3. Extract a profile from each PRD
Fill the report's Service Map and registers from the PRD (using the layout in `references/prd-layout.md`). Capture: purpose; capabilities and concepts owned; what it claims *other* services own (out-of-scope tables); requests it accepts and signals it receives; signals and requests it sends to others; its status vocabulary; reference types it uses; numbers and limits with defaults; configurable controls; principles it states about itself; PRD version and status. Write "not stated" when silent; never guess.

### 4. Run the checks
Work through `references/checks.md`. Categories: internal consistency, ownership claims (both directions), handshakes between services, shared vocabulary and statuses, business rules and numbers (including timeout chains), journey tracing across hops, principle leakage, cross-cutting policies (safety, no-charge, language, persona, privacy), configuration ownership, and build order.

### 5. Classify each finding
- **Conflict**: two PRDs say incompatible things.
- **Gap, one-sided**: the other PRD exists and is silent or does not mirror the statement.
- **Gap, pending**: the counterpart PRD is not written yet. Log in "Referenced but not yet specified" with the expectation; it is not an error.
- **Overlap / Orphan / Journey break / Terminology / Ordering / Ambiguity**: as named.
Add whether it is **internal** (inside one PRD) or **cross-PRD**.

### 6. Discuss before settling
Do not silently resolve findings or edit PRDs. In the conversation with the user:
1. Open with a short verdict (counts by severity and type).
2. Walk through findings highest severity first, a few at a time. For each: what each PRD says (file and section), why it matters, 1-2 resolution options, and your recommendation. Default recommendation: the PRD of the service that *owns* the subject is authoritative; say so and let the user decide.
3. Ask the user where it is a genuine product or boundary choice.
4. Keep it proportionate: discuss blockers and majors, list the rest.

### 7. Update the report
Add issues, set statuses (Open, Resolved, Accepted, Deferred) with decision and date, refresh the service list, Service Map, registers and suggested order. For each issue record **Amendment needed in** (which PRD, what change). Issue IDs are stable (`ISS-001`, ...) and never reused; move closed issues to the Resolved section. Edit PRDs themselves only when the user asks.

## Context economy
PRDs are long. In incremental mode, read the changed PRD fully and the report, then open other PRDs only at the sections found by searching for the changed service's name and aliases (and for the concepts it touches). In full audit, build all profiles first, then compare from the profiles and open source text only to confirm a finding.

## Severity
- **Blocker**: PRDs cannot both be satisfied (ownership conflict, contradictory rules, journey impossible as written, dependency cycle).
- **Major**: will cause rework or a broken journey (unmirrored signal, mismatched status meaning, numbers that cannot work together, orphaned responsibility).
- **Minor**: naming drift, small ambiguity, missing cross-reference, count mismatches.

## Output rules
- Cite evidence: file and section for every claim. Never assert a conflict you cannot point to.
- Separate "the PRDs conflict" from "a PRD is silent" from "the PRD isn't written yet"; each needs a different follow-up.
- Do not turn missing technical detail into an issue.
- End each run with: counts by severity, what changed since the last run, and the next recommended action (often which PRD to write or amend next).
