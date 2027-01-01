#!/usr/bin/env python3
"""Human-check gate for Claude Code and Antigravity.

A task with `human` cases that has been built blocks other tasks until the user approves it.

Run in your own terminal:
    python3 .claude/human_gate.py install          switch the gate on (once)
    python3 .claude/human_gate.py approve TASK     after your checks pass
    python3 .claude/human_gate.py status           what is waiting for you
With no argument it is the PreToolUse hook.
"""
import datetime
import glob
import json
import os
import re
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
APPROVALS = "docs/build/human-approvals.json"
STATE = "docs/build/state.json"
PROTECTED = (APPROVALS, ".claude/human_gate.py", ".claude/settings.json",
             ".claude/settings.local.json", ".claude/hooks/", ".agents/hooks.json")
BUILT = {"testing", "quality", "awaiting_commit", "done"}
IDLE = {"todo", "done", "blocked", "stale"}
HUMAN_ROW = re.compile(r"^\|.*\|\s*[`*]*human[`*]*(\s*\([^|]*\))?\s*\|", re.I | re.M)
FORBIDDEN = re.compile(r"human-approvals|human_gate\.py\W+(approve|install)")


def read_json(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, data):
    with open(os.path.join(ROOT, path), "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")


def has_human_checks(task):
    for path in glob.glob(os.path.join(ROOT, "docs/build/phases/*", glob.escape(task), "cases.md")):
        with open(path, encoding="utf-8") as handle:
            if HUMAN_ROW.search(handle.read()):
                return True
    return False


def pending():
    """Built tasks with human checks that the user has not approved."""
    approved = read_json(APPROVALS)
    return [task for task, info in read_json(STATE)["tasks"].items()
            if info["status"] in BUILT and task not in approved and has_human_checks(task)]


def check_write(path):
    """Return a reason to deny writing this file, or None."""
    full = os.path.realpath(os.path.join(ROOT, path))
    rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
    if rel.startswith("../"):
        return None
    if rel.startswith(PROTECTED):
        return f"{rel} belongs to the user's approval gate. Ask the user to change it."
    if rel == STATE:  # always writable, so a wrong status can be put back
        return None
    waiting = pending()
    if not waiting:
        return None
    ask = (f"Waiting for the user's human checks on {', '.join(waiting)}. Show the steps and stop. "
           f"Only the user can approve, by running: python3 .claude/human_gate.py approve <task>")
    task_dir = re.match(r"docs/build/phases/[^/]+/([^/]+)/", rel)
    if task_dir and task_dir.group(1) not in waiting:
        return ask
    if re.match(r"docs/build/phases/[^/]+/verify\.md$", rel):
        return ask
    others = [t for t, i in read_json(STATE)["tasks"].items()
              if i["status"] not in IDLE and t not in waiting]
    if others or len(waiting) > 1:
        return f"{ask}. Also put back any other task started in {STATE}: {', '.join(others) or 'none'}."
    return None


def hook():
    antigravity = False
    try:
        payload = json.load(sys.stdin)
        antigravity = "toolCall" in payload
        if antigravity:
            name, args = payload["toolCall"]["name"], payload["toolCall"].get("args", {})
        else:
            name, args = payload["tool_name"], payload["tool_input"]
        if name in ("run_command", "Bash"):
            command = args.get("CommandLine") or args["command"]
            reason = ("Only the user may approve or change the human-check gate."
                      if FORBIDDEN.search(command) else None)
        else:
            reason = check_write(args.get("Path") or args.get("file_path") or args["notebook_path"])
    except Exception as error:  # fail closed
        reason = f"Human gate error, blocking to be safe: {error!r}"
    if antigravity:
        print(json.dumps({"decision": "deny", "reason": reason} if reason else {}))
    elif reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}))


def require_terminal():
    if not sys.stdin.isatty():
        sys.exit("Run this yourself in a normal terminal.")


def install():
    require_terminal()
    if not os.path.exists(os.path.join(ROOT, APPROVALS)):
        done = {t: "done before the gate" for t, i in read_json(STATE)["tasks"].items()
                if i["status"] == "done"}
        write_json(APPROVALS, done)

    claude = read_json(".claude/settings.json")
    entries = claude["hooks"]["PreToolUse"]
    if "human_gate" not in json.dumps(entries):
        entries.append({"matcher": "Bash|Write|Edit|NotebookEdit", "hooks": [{
            "type": "command", "timeout": 10,
            "command": 'python3 "$CLAUDE_PROJECT_DIR/.claude/human_gate.py" || '
                       "{ echo 'Human gate could not run. Tell the user.' >&2; exit 2; }"}]})
        write_json(".claude/settings.json", claude)

    agy = read_json(".agents/hooks.json")
    if "human-gate" not in agy:
        command = ('d="$PWD"; while [ "$d" != / ] && [ ! -f "$d/.claude/human_gate.py" ]; '
                   'do d=$(dirname "$d"); done; python3 "$d/.claude/human_gate.py" || '
                   'echo \'{"decision":"deny","reason":"Human gate could not run. Tell the user."}\'')
        agy["human-gate"] = {"PreToolUse": [{
            "matcher": "run_command|write_file|edit_file",
            "hooks": [{"type": "command", "command": command, "timeout": 10}]}]}
        write_json(".agents/hooks.json", agy)
    print("Gate is on. Restart Claude Code and Antigravity sessions.")
    status()


def approve(task):
    require_terminal()
    info = read_json(STATE)["tasks"].get(task)
    if not info or info["status"] not in ("awaiting_commit", "done"):
        sys.exit(f"{task} is not ready for approval (status: {info and info['status']}).")
    if input(f"Did your human checks for {task} pass? Type the task id to approve: ").strip() != task:
        sys.exit("Not approved.")
    approved = read_json(APPROVALS)
    approved[task] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    write_json(APPROVALS, approved)
    print(f"Approved {task}. Tell the agent to continue.")


def status():
    if not os.path.exists(os.path.join(ROOT, APPROVALS)):
        print("The gate is not installed yet: python3 .claude/human_gate.py install")
        return
    waiting = pending()
    print("Waiting for your checks: " + (", ".join(waiting) if waiting else "nothing"))


def main(argv):
    if not argv:
        hook()
    elif argv == ["install"]:
        install()
    elif argv == ["status"]:
        status()
    elif len(argv) == 2 and argv[0] == "approve":
        approve(argv[1])
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
