---
name: prd-consistency-check
description: Verifies that a set of requirements-style microservice PRDs (Product Requirement Documents) are consistent with each other - matching ownership claims, requests and signals between services, status vocabularies, business rules and numeric limits, user journeys across services, terminology, and build order - and keeps a running list of open issues with proposed amendments. Use whenever the user is splitting a large system into microservices, writes or edits a service PRD, asks to "check", "verify", "audit", "cross-check" or "validate" PRDs against each other, asks whether PRDs conflict, overlap, have gaps or are in order, or asks which service to write or build next. Use it even if they only say "I just wrote the PRD for X" or "are my specs still aligned?". Compares PRDs to PRDs only, never to existing code.
---

Read `.agents/rules/team.md` and `.agents/skills/prd-consistency-check/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
