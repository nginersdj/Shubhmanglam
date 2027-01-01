---
name: spec-audit
description: Build-readiness audit of the tech specs in docs/tech before any code is written. Finds gaps, contradictions and places a coding agent would have to guess, and asks the user to decide them. Use for "audit the specs", "find gaps in the tech PRDs", "is this ready to build", or before planning phases.
---

Read `.agents/rules/team.md` and `.agents/skills/spec-audit/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
