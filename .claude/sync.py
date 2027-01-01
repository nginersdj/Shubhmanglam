#!/usr/bin/env python3
"""Generate Claude Code skills and agents from .agents/, the single source of truth.

Run after adding or renaming anything under .agents/skills or .agents/agents:
    python3 .claude/sync.py
"""
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
MAPPING = (
    "Antigravity tool names map to yours: `read_file`=Read, `write_file`=Write, `edit_file`=Edit, "
    "`run_command`=Bash, `grep_search`/`find_by_name`=search, invoking a subagent=Agent tool."
)
# Extra settings by agent; anything not listed inherits the session model.
MODELS = {"test-runner": "sonnet"}


def frontmatter(path):
    """Return the name and description entries verbatim, including folded lines."""
    with open(path, encoding="utf-8") as handle:
        block = re.match(r"---\n(.*?)\n---\n", handle.read(), re.S).group(1)
    keep, wanted = [], False
    for line in block.split("\n"):
        if not line.startswith((" ", "\t")):
            wanted = line.startswith(("name:", "description:"))
        if wanted:
            keep.append(line)
    return "\n".join(keep)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main():
    skills = sorted(glob.glob(os.path.join(ROOT, ".agents/skills/*/SKILL.md")))
    for source in skills:
        name = os.path.basename(os.path.dirname(source))
        rel = os.path.relpath(source, ROOT)
        write(os.path.join(ROOT, ".claude/skills", name, "SKILL.md"),
              f"---\n{frontmatter(source)}\n---\n\n"
              f"Read `.agents/rules/team.md` and `{rel}`, then follow that skill. "
              f"Its relative paths start at its own folder.\n\n{MAPPING}\n")

    agents = sorted(glob.glob(os.path.join(ROOT, ".agents/agents/*.md")))
    for source in agents:
        name = os.path.basename(source)[:-3]
        rel = os.path.relpath(source, ROOT)
        model = f"\nmodel: {MODELS[name]}" if name in MODELS else ""
        write(os.path.join(ROOT, ".claude/agents", name + ".md"),
              f"---\n{frontmatter(source)}{model}\n---\n\n"
              f"Read `{rel}` and follow its instructions (the text below its frontmatter).\n\n"
              f"{MAPPING} `send_message` means your final reply.\n")
    print(f"{len(skills)} skills, {len(agents)} agents")


if __name__ == "__main__":
    main()
