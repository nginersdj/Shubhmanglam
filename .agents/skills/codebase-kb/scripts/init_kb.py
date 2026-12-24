#!/usr/bin/env python3
"""Create <repo>/.codebase-kb/ and make it self-contained: copies the tools in, optionally installs the
subagents for Claude Code and/or Antigravity CLI, writes the KB README. Then runs scan.py.

    python3 init_kb.py REPO_PATH [--install-agents [claude|antigravity|both]] [--budget 3500]
                                 [--no-tool-restrictions]

--install-agents with no value auto-detects: Antigravity if the repo has .agents/ or ~/.gemini exists,
Claude Code if the repo has .claude/ or ~/.claude exists; if neither is detected it installs both
(the files are small and each tool ignores the other's folder).

The agent prompts in agents/*.md are written once, in Claude Code format. For Antigravity they are converted at
install time (frontmatter only; the prompt body is copied unchanged): tools are mapped to Antigravity's names,
`subagent: true` / `mainAgent: false` are added, and `model` is dropped.
"""
import argparse, json, re, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent

# Claude Code tool -> Antigravity CLI tool (mapping from Antigravity's "Migrate from Claude Code" guide).
TOOL_MAP = {
    "Read": "read_file", "Glob": "read_file", "Grep": "read_file",
    "Edit": "edit_file", "MultiEdit": "edit_file",
    "Write": "write_file",
    "Bash": "run_command",
}
# Subagents need this to report back to the agent that invoked them.
ALWAYS_TOOLS = ["send_message"]


def split_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ValueError("agent file has no YAML frontmatter")
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, m.group(2)


def to_antigravity(text, restrict_tools=True):
    """Convert one Claude Code subagent file to Antigravity's custom-subagent format."""
    fm, body = split_frontmatter(text)
    out = ["---", f"name: {fm['name']}", f"description: {json.dumps(fm['description'])}"]  # JSON string = safe YAML
    if restrict_tools:
        tools = []
        for t in (x.strip() for x in fm.get("tools", "").split(",") if x.strip()):
            mapped = TOOL_MAP.get(t)
            if mapped is None:
                raise ValueError(f"no Antigravity mapping for tool {t!r} (unknown names can hang a subagent)")
            if mapped not in tools:
                tools.append(mapped)
        tools += [t for t in ALWAYS_TOOLS if t not in tools]
        out.append("tools:")
        out += [f"  - {t}" for t in tools]
    out += ["subagent: true", "mainAgent: false", "---", ""]
    return "\n".join(out) + body


def detect_platforms(repo):
    found = []
    if (repo / ".agents").is_dir() or (Path.home() / ".gemini").is_dir():
        found.append("antigravity")
    if (repo / ".claude").is_dir() or (Path.home() / ".claude").is_dir():
        found.append("claude")
    return found or ["claude", "antigravity"]


def install_agents(repo, platforms, restrict_tools):
    sources = sorted((SKILL / "agents").glob("kb-*.md"))
    if "claude" in platforms:
        dst = repo / ".claude" / "agents"
        dst.mkdir(parents=True, exist_ok=True)
        for f in sources:
            shutil.copy2(f, dst / f.name)
        print(f"installed agents (Claude Code)      -> {dst}")
    if "antigravity" in platforms:
        dst = repo / ".agents" / "agents"
        dst.mkdir(parents=True, exist_ok=True)
        for f in sources:
            (dst / f.name).write_text(to_antigravity(f.read_text(), restrict_tools))
        print(f"installed agents (Antigravity CLI)  -> {dst}")
        print("  if /agents in agy doesn't list kb-mapper, kb-verifier, kb-synthesizer, kb-retriever, restart agy")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--install-agents", nargs="?", const="auto", default=None,
                    choices=["auto", "claude", "antigravity", "both"],
                    help="install the kb-* subagents; optionally name the target tool (default: auto-detect)")
    ap.add_argument("--no-tool-restrictions", action="store_true",
                    help="Antigravity: omit the `tools:` list so the default toolset applies "
                         "(use if a subagent hangs because a tool name isn't recognised)")
    ap.add_argument("--budget", type=int, default=3500)
    a = ap.parse_args()
    repo = Path(a.repo).resolve()
    if not repo.is_dir():
        print("not a directory:", repo)
        return 1
    kb = repo / ".codebase-kb"
    (kb / "tools").mkdir(parents=True, exist_ok=True)
    for sub in ("modules", "cross-cutting", "index"):
        (kb / sub).mkdir(exist_ok=True)
    for f in HERE.glob("*.py"):
        if f.name != "init_kb.py":
            shutil.copy2(f, kb / "tools" / f.name)
    shutil.copy2(SKILL / "references" / "prd-template.md", kb / "PRD-TEMPLATE.md")
    shutil.copy2(SKILL / "assets" / "kb-readme.md", kb / "README.md")
    if a.install_agents:
        choice = a.install_agents
        platforms = {"auto": detect_platforms(repo), "both": ["claude", "antigravity"]}.get(choice, [choice])
        install_agents(repo, platforms, restrict_tools=not a.no_tool_restrictions)
    print(f"initialised {kb}  (tools copied to {kb/'tools'})")
    r = subprocess.run([sys.executable, str(kb / "tools" / "scan.py"), "--repo", str(repo), "--budget", str(a.budget)])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
