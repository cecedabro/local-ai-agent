"""terminal-passkey: add, list and remove passkeys. The only way to make a setup code."""

from __future__ import annotations

import sys
import time

from .config import db_path
from .store import Store

USAGE = "usage: terminal-passkey add | list | remove <number> | logout-all"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    db = Store(db_path())
    keys = db.passkeys()
    if args == ["add"]:
        print(f"Setup code (one use, 10 minutes): {db.new_code()}")
        print("Open the app on the new device and tap 'Set up this device'.")
    elif args == ["list"]:
        for n, (_, name, login, created, used) in enumerate(keys, 1):
            last = time.strftime("%Y-%m-%d %H:%M", time.localtime(used)) if used else "never"
            print(f"{n}. {name}  ({login})  added {time.strftime('%Y-%m-%d', time.localtime(created))}, last used {last}")
        if not keys:
            print("no passkeys yet")
    elif len(args) == 2 and args[0] == "remove" and args[1].isdigit() and 1 <= int(args[1]) <= len(keys):
        db.remove_passkey(keys[int(args[1]) - 1][0])
        print("removed; its open sessions close within 15 seconds")
    elif args == ["logout-all"]:
        db.end_all()
        print("signed out everywhere; open sessions close within 15 seconds")
    else:
        print(USAGE, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
