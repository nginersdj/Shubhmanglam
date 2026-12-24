#!/usr/bin/env python3
"""Antigravity PreToolUse guard.

Blocks git history changes (commit and push belong to the user), and writes to
the guard itself or to locked (approved) tests. Antigravity workspace hooks fail
open, so every path through this script prints a decision and exits 0.
"""
import json
import os
import re
import shlex
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
LOCK_FILE = os.path.join(ROOT, "docs", "build", "test-lock.json")
PROTECTED = (".agents/hooks.json", ".agents/scripts/", ".git/", "docs/build/test-lock.json")

BLOCKED_GIT = {
    "commit", "commit-tree", "push", "pull", "merge", "rebase", "tag",
    "cherry-pick", "revert", "am", "update-ref", "filter-branch",
}
OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}


def tokens_of(command):
    lexer = shlex.shlex(command.replace("`", " "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def git_violation(command, depth=0):
    """Return a short description of the blocked action, or None."""
    try:
        tokens = tokens_of(command)
    except ValueError:
        return "unparseable command that mentions git" if "git" in command else None

    for i, token in enumerate(tokens):
        # `bash -c "git commit"` arrives as one quoted token, so look inside it.
        if depth < 3 and re.search(r"\s", token) and "git" in token:
            found = git_violation(token, depth + 1)
            if found:
                return found
        name = os.path.basename(token)
        rest = tokens[i + 1:]
        if name == "gh" and rest[:1] == ["pr"] and rest[1:2] in (["create"], ["merge"]):
            return "gh pr " + rest[1]
        if name != "git":
            continue
        j = 0
        while j < len(rest) and rest[j].startswith("-"):
            if rest[j] in OPTIONS_WITH_VALUE:
                if j + 1 < len(rest) and rest[j + 1].startswith("alias."):
                    return "git alias"
                j += 2
            else:
                j += 1
        if j >= len(rest):
            continue
        sub, args = rest[j], rest[j + 1:]
        if sub in BLOCKED_GIT:
            return "git " + sub
        if sub == "reset" and "--hard" in args:
            return "git reset --hard"
        if sub == "config" and any(a.startswith("alias.") for a in args):
            return "git alias"
    return None


def relative(path):
    if not os.path.isabs(path):
        path = os.path.join(ROOT, path)
    return os.path.relpath(os.path.realpath(path), ROOT).replace(os.sep, "/")


def locked_tests():
    if not os.path.exists(LOCK_FILE):
        return set()
    with open(LOCK_FILE, encoding="utf-8") as handle:
        return set(json.load(handle))


def decide(payload):
    call = payload["toolCall"]
    name, args = call["name"], call.get("args", {})

    if name == "run_command":
        command = args["CommandLine"]
        found = git_violation(command)
        if found:
            return "deny", f"'{found}' is reserved for the user. Suggest a commit message instead and stop."
        if re.search(r"tests_lock\.py\s+unlock", command):
            return "force_ask", "Unlocking approved tests needs the user's approval."
        return None, None

    if name in ("write_file", "edit_file"):
        path = relative(args["Path"])
        if any(path == p or (p.endswith("/") and path.startswith(p)) for p in PROTECTED):
            return "deny", f"{path} is protected. Ask the user to change it."
        if path in locked_tests():
            return "deny", (f"{path} is an approved test. Fix the code, or if the test is wrong, "
                            "explain why to the user and go back to test-design.")
    return None, None


def main():
    try:
        decision, reason = decide(json.load(sys.stdin))
    except Exception as error:  # fail closed
        decision, reason = "deny", f"Guard error, blocking to be safe: {error!r}"
    print(json.dumps({"decision": decision, "reason": reason} if decision else {}))


if __name__ == "__main__":
    main()
