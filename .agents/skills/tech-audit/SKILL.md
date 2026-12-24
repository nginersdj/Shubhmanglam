---
name: tech-audit
description: Check technical PRDs for gaps and contradictions and judge whether an AI could build from them without guessing. Use after generating or editing technical PRDs, before starting to code, or when the user asks if the specs are complete or ready.
---
# Tech audit

Run the `spec-auditor` role (`.agents/agents/spec-auditor.md`) as a subagent or in a new session, so it has a fresh view. Show its findings, worst first.
Fix clear documentation errors. Anything that needs a choice goes to the user and into `DECISIONS.md`.
Rerun until there are no blockers, then mark passing service docs READY.
