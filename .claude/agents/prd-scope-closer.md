---
name: prd-scope-closer
description: "Read-only auditor that inspects a fixed set of product PRDs to find every unwritten-service reference, ambiguous/lumped owner, orphaned trigger or alert, and legacy/migration hygiene gap so the PRD set can be made 100% self-sufficient. Used by prd-finalizer."
---

Read `.agents/agents/prd-scope-closer.md` and follow its instructions (the text below its frontmatter).

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool. `send_message` means your final reply.
