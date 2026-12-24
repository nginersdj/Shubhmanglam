---
name: tech-prd
description: Generate build-ready technical PRDs, one per microservice, plus cross-service contracts and a build order, from product PRDs and the approved baseline. Use whenever the user asks for technical PRDs, service specs, API or database design docs, or to update them after a change.
---
# Technical PRDs

Requires `docs/tech/00-baseline.md`, `01-code-architecture.md`, `02-orchestration.md`, `DECISIONS.md`, `inventory.md`. If missing, run `tech-baseline` first.

## 1. Contracts first
Write these before any service doc, so parallel agents share one truth:
- `docs/tech/contracts/ownership.md`: each data entity has exactly one owning service
- `docs/tech/contracts/api/<service>.yaml`: OpenAPI (or the format the baseline chose)
- `docs/tech/contracts/events.md`: name, producer, consumers, payload schema, delivery guarantee
- `docs/tech/contracts/flows.md`: each cross-service flow as a Mermaid sequence diagram, including failure paths

## 2. Service docs
Run the `service-architect` role (`.agents/agents/service-architect.md`) once per service, in parallel if your tool can. Give it the service name and its requirement IDs.
Output: `docs/tech/services/<service>.md`, following `references/service-template.md`.

## 3. Resolve questions
Agents can't ask the user and must not decide. Collect their open questions, remove duplicates, ask the user, record answers in `DECISIONS.md`, then rerun only the affected agents. Contract changes are made here, never by a service agent.

## 4. Build plan
Write `docs/tech/BUILD.md`: services in dependency order, split into tasks small enough for one session, each with its docs to read, acceptance tests and a done checkbox.
Add to the project `AGENTS.md` (keep existing content):
> Before coding, read docs/tech/00-baseline.md, 01-code-architecture.md, 02-orchestration.md, the service doc and its contracts. Follow docs/tech/BUILD.md. If something is undecided, ask; do not choose.

Then run `tech-audit`.

## Updates
Find docs citing the changed requirement or decision ID and regenerate only those.
