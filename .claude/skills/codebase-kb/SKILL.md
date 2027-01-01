---
name: codebase-kb
description: >-
  Builds a citation-backed knowledge base of this repository once, keeps it current, and answers questions from it
  so source files are not loaded wholesale. Use this skill whenever the user asks to index, document, map or
  understand the codebase, to build or refresh the knowledge base, or asks how something works, where something is
  defined or used, how services call each other, why something happens, or what a change would break - even if they
  never say "knowledge base", and whenever a .codebase-kb/ folder exists. Do not use it to write or fix code.
---

Read `.agents/rules/team.md` and `.agents/skills/codebase-kb/SKILL.md`, then follow that skill. Its relative paths start at its own folder.

Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, `run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool.
