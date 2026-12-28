#!/usr/bin/env python3
"""Install (or remove) the git pre-push hook that updates the knowledge base in the background.

    python3 install_hook.py REPO_PATH [--uninstall]
"""
import argparse, subprocess, sys
from pathlib import Path

MARK = "# codebase-kb hook"
HOOK = f"""#!/bin/sh
{MARK}: updates the knowledge base after a push. Never blocks the push. Skip once with KB_ON_PUSH=0.
top=$(git rev-parse --show-toplevel) || exit 0
[ -f "$top/.codebase-kb/tools/on_push.py" ] || exit 0
python3 "$top/.codebase-kb/tools/on_push.py" --hook --repo "$top" || true
exit 0
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()
    r = subprocess.run(["git", "-C", a.repo, "rev-parse", "--git-path", "hooks/pre-push"], capture_output=True, text=True)
    if r.returncode:
        print("not a git repository:", a.repo)
        return 1
    path = Path(a.repo).resolve() / r.stdout.strip()
    ours = path.is_file() and MARK in path.read_text(errors="replace")
    if path.exists() and not ours:
        print(f"{path} already exists and is not ours: left unchanged. Add the on_push.py call to it by hand.")
        return 1
    if a.uninstall:
        if ours:
            path.unlink()
        print("pre-push hook removed")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HOOK)
    path.chmod(0o755)
    print(f"installed {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
