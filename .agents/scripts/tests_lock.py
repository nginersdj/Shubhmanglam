#!/usr/bin/env python3
"""Lock approved test files by content hash.

    tests_lock.py lock FILE...     after the user approves and the tests are written
    tests_lock.py check            exit 1 if a locked test was changed or removed
    tests_lock.py unlock FILE...   only with the user's approval

`check` also catches edits made through the terminal, which the hook cannot see.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
LOCK_FILE = os.path.join(ROOT, "docs", "build", "test-lock.json")


def digest(path):
    with open(os.path.join(ROOT, path), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def load():
    if not os.path.exists(LOCK_FILE):
        return {}
    with open(LOCK_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def save(lock):
    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    with open(LOCK_FILE, "w", encoding="utf-8") as handle:
        json.dump(lock, handle, indent=2, sort_keys=True)


def main(argv):
    if not argv or argv[0] not in ("lock", "check", "unlock"):
        print(__doc__)
        return 2
    command, lock = argv[0], load()
    files = [os.path.relpath(os.path.realpath(f), ROOT).replace(os.sep, "/") for f in argv[1:]]

    if command == "check":
        bad = [f"{'missing' if not os.path.exists(os.path.join(ROOT, p)) else 'changed'}: {p}"
               for p, h in lock.items()
               if not os.path.exists(os.path.join(ROOT, p)) or digest(p) != h]
        print("\n".join(bad) if bad else f"OK: {len(lock)} locked test file(s) unchanged")
        return 1 if bad else 0

    for path in files:
        if command == "lock":
            lock[path] = digest(path)
        else:
            lock.pop(path, None)
    save(lock)
    print(f"{command}ed {len(files)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
