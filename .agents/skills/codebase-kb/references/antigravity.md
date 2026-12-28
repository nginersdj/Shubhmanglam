# Antigravity notes

Read this when a build fails to start, stalls, or an agent is not found.

## Permissions (the usual cause)
A workflow cannot ask the user anything: a command that would need approval is denied. Before the first build the
user must allow the knowledge-base tools, either by choosing "always allow" when `python3 .codebase-kb/tools/...`
first prompts, or with this rule under `permissions.allow` in `~/.gemini/antigravity-cli/settings.json`:
`command(python3 .codebase-kb/tools)`. Starting the workflow itself also asks for approval once, so start a build
from an interactive session, not `agy -p`.
Agents report denied commands as failures; if every shard fails, check this first. Do not suggest
`--dangerously-skip-permissions`: it approves every command, not only these.

## Agents
`.agents/agents/kb-*.md` are subagent-only, so `agy agents` does not list them (it lists main agents).
`kb-retriever` also has `mainAgent: true`, so the user can ask it directly: `agy --agent kb-retriever`.
`kb-updater` and `kb-verifier` are main agents too, because the push hook starts them with `agy --agent ... -p`, passing
its permission with `--settings` for that run only. If `push.log` shows denied commands or a login error, run `agy` once
interactively.
If an agent is not found after `init_kb.py`, restart `agy`. The masters are in this skill's `agents/`;
edit those and re-run `init_kb.py`, or the next run overwrites the change.

## Project guard
`.agents/hooks.json` runs `.agents/scripts/guard.py` before commands and writes. It blocks git history changes,
which the build never needs.
