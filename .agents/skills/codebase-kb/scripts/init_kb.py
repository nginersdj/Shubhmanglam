#!/usr/bin/env python3
"""Create <repo>/.codebase-kb/: copy the tools in, install the Antigravity subagents, write the README, run scan.py.

    python3 init_kb.py REPO_PATH [--budget 3500]

Safe to run again: PRDs, config.json and the glossary are kept; tools and agents are refreshed.
"""
import argparse, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent

def install_agents(repo):
    dst = repo / ".agents" / "agents"
    dst.mkdir(parents=True, exist_ok=True)
    for f in sorted((SKILL / "agents").glob("kb-*.md")):
        shutil.copy2(f, dst / f.name)
    print(f"installed kb-* subagents -> {dst}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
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
    preset = SKILL / "assets" / "project-config.json"
    if preset.is_file() and not (kb / "config.json").exists():
        shutil.copy2(preset, kb / "config.json")
    (kb / ".gitignore").write_text("index/\ntools/__pycache__/\n")
    install_agents(repo)
    print(f"initialised {kb}  (tools copied to {kb/'tools'})")
    r = subprocess.run([sys.executable, str(kb / "tools" / "scan.py"), "--repo", str(repo), "--budget", str(a.budget)])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
