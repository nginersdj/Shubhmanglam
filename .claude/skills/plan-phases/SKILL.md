---
name: plan-phases
description: Turns docs/tech/BUILD.md and the specs into a checked dependency graph of phases and small tasks under docs/build. Use for "plan the phases", "make the DAG", "order of implementation", "what can run in parallel", or when new requirements or verification fixes change the plan.
---

Read `.agents/rules/team.md` and `.agents/skills/plan-phases/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
