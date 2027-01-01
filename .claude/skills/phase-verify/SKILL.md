---
name: phase-verify
description: Verifies a completed phase against the specs and all earlier phases (integration, regression, requirement coverage, decisions) and proposes DAG fixes. Use when all tasks in a phase are done, or for "verify the phase" and "check everything built so far".
---

Read `.agents/rules/team.md` and `.agents/skills/phase-verify/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
