---
name: kb-verifier
description: "Independent, adversarial reviewer of a knowledge-base PRD. Re-reads the cited code and judges whether each claim is actually entailed by it, finds omissions, and stamps the doc verified only when it holds. Use after kb-mapper or kb-synthesizer writes a doc, before trusting it."
---

Read `.agents/agents/kb-verifier.md` and follow its instructions (the text below its frontmatter).

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool. `send_message` means your final reply.
