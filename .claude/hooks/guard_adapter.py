#!/usr/bin/env python3
"""Claude Code PreToolUse adapter for the team guard in .agents/scripts/guard.py."""
import json
import os
import sys

sys.dont_write_bytecode = True
ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, ".agents", "scripts"))
PROTECTED = (".claude/settings.json", ".claude/hooks/")


def main():
    try:
        import guard

        payload = json.load(sys.stdin)
        tool, args = payload["tool_name"], payload["tool_input"]
        if tool == "Bash":
            call = {"name": "run_command", "args": {"CommandLine": args["command"]}}
        else:
            path = args.get("file_path") or args["notebook_path"]
            # Leave files outside the project (memory, scratchpad) to Claude Code.
            if not os.path.realpath(os.path.join(ROOT, path)).startswith(ROOT + os.sep):
                return
            if guard.relative(path).startswith(PROTECTED):
                decision, reason = "deny", f"{path} is protected. Ask the user to change it."
                return emit(decision, reason)
            call = {"name": "edit_file", "args": {"Path": path}}
        decision, reason = guard.decide({"toolCall": call})
    except Exception as error:  # fail closed
        decision, reason = "deny", f"Guard error, blocking to be safe: {error!r}"
    if decision:
        emit(decision, reason)


def emit(decision, reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask" if decision == "force_ask" else decision,
        "permissionDecisionReason": reason,
    }}))


if __name__ == "__main__":
    main()
