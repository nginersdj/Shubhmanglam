# Antigravity CLI (`agy`) support

Read this when running the skill in Antigravity CLI, or when changing how the agents are installed. Facts below come
from Antigravity's own docs (checked Dec 2026); re-check them if something stops working, since the product is changing fast.

## Where things go

| Piece | Claude Code | Antigravity CLI |
|---|---|---|
| This skill | `.claude/skills/codebase-kb/` | `.agents/skills/codebase-kb/` (repo) or `~/.gemini/config/skills/codebase-kb/` or `~/.agents/skills/codebase-kb/` (global) |
| Subagents | `.claude/agents/kb-*.md` | `.agents/agents/kb-*.md` (repo) or `~/.gemini/config/agents/` (global) |
| Always-on instructions | `CLAUDE.md` | `AGENTS.md` or `GEMINI.md` (no frontmatter needed), or `.agents/rules/*.md` with `trigger: always_on` |

`SKILL.md` + `scripts/` + `references/` use the open Agent Skills format, so the skill folder needs no changes for
Antigravity. Only the subagents need conversion, which `scripts/init_kb.py --install-agents antigravity` does.
After adding or editing skills in a running session, `/skills reload` picks them up.

## Subagent conversion (done by `init_kb.py`)

The prompt body is copied unchanged. Frontmatter becomes:

| Claude Code | Antigravity |
|---|---|
| `tools: Read, Bash, Write, Edit` | `tools:` list of `read_file`, `run_command`, `write_file`, `edit_file`, plus `send_message` (lets the subagent reply to its parent) |
| `model: inherit` | dropped (Antigravity's default is `inherit`) |
| (none) | `subagent: true`, `mainAgent: false` |

Antigravity warns that an unmapped or misspelled name in `tools` can make a subagent hang. The installer therefore
fails loudly on any tool it has no mapping for, and `--no-tool-restrictions` omits the `tools:` list entirely (the
default toolset then applies). Reach for that flag first if a subagent hangs at startup.

## Behaviour differences that matter for the BUILD/ASK workflows

- Subagents get a clean context (no parent conversation) and run asynchronously; the parent receives a result message.
- Subagents inherit the parent's permissions and sandbox. Shell approvals bubble up to the user; `Alt+J` in the CLI
  jumps to the subagent that is waiting for approval.
- `.agents/`, `.agent/` and `.gemini/` are in the scanner's ignore list so installed skills and agents are not indexed as repo code.
- Limits that apply here: per-read ceiling 800 lines / 45 KiB for skill files, rule files 24 KB, skill descriptions
  count toward a shared token budget every turn (this skill's description is kept well under the 1,024-char guidance).

## Sources

- Skills: https://antigravity.google/docs/skills/
- Custom subagents: https://antigravity.google/docs/subagents/
- Rules (`AGENTS.md`, `.agents/rules/`): https://antigravity.google/docs/rules/
- Claude Code to Antigravity migration (tool mapping): https://antigravity.google/docs/migration/claude-code/
