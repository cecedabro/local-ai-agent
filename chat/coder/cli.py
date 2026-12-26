"""Dewdrop's admin commands (SPEC §18.4), run in the pod:

    kubectl --context homelab -n dewdrop exec deploy/dewdrop -- python -m coder.cli invite-create --rights chat

Invites and users are managed here, not on the public site. Links are printed once; only their hash is stored.
Human-owned (security code).
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from . import gate, images
from .config import Settings
from .db import DB
from .vault import VaultError

RIGHTS = ("chat", "evidence", "uncensored", "browser", "images", "admin")


def _db(settings: Settings) -> DB:
    db = DB(settings.DATA_DIR, settings.VAULT_KEY, settings.IMAGES_DIR)
    db.init_schema()
    return db


def _when(iso: str | None) -> str:
    if not iso:
        return "-"
    return datetime.fromisoformat(iso).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _state(row: dict, used_key: str) -> str:
    if row.get(used_key):
        return f"used ({row[used_key]})" if used_key == "used_by" else "used"
    if datetime.fromisoformat(row["expires"]) < datetime.now(timezone.utc):
        return "expired"
    return "open"


def _table(rows: list[list[str]], head: list[str]) -> None:
    rows = [head] + rows
    widths = [max(len(str(r[i])) for r in rows) for i in range(len(head))]
    for r in rows:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip())


def cmd_invite_create(a, s: Settings) -> int:
    rights = sorted({r.strip() for r in a.rights.split(",") if r.strip()})
    bad = [r for r in rights if r not in RIGHTS]
    if not rights or bad:
        print(f"rights must be a comma-separated list of {', '.join(RIGHTS)}", file=sys.stderr)
        return 2
    inv = _db(s).create_invite(rights, a.note or None)
    print(f"Invite {inv['id']} ({', '.join(rights)}), valid until {_when(inv['expires'])} UTC, works once:")
    print(f"{s.ORIGIN.rstrip('/')}/invite#{inv['token']}")
    return 0


def cmd_invite_list(a, s: Settings) -> int:
    _table([[i["id"], _state(i, "used_by"), i["rights"], _when(i["created"]), _when(i["expires"]), i["note"] or ""]
            for i in _db(s).list_invites()], ["id", "state", "rights", "created", "expires", "note"])
    return 0


def cmd_invite_revoke(a, s: Settings) -> int:
    _db(s).delete_invite(a.id)
    print(f"Invite {a.id} revoked.")
    return 0


def cmd_user_list(a, s: Settings) -> int:
    db = _db(s)
    devices: dict[str, int] = {}
    for d in db.list_devices():
        devices[d["username"]] = devices.get(d["username"], 0) + 1
    _table([[u["username"], ",".join(u["rights"]), _when(u["created"]), _when(u["last_login"]),
             devices.get(u["username"], 0)] for u in db.list_users()],
           ["user", "rights", "created", "last login", "devices"])
    return 0


def cmd_user_rights(a, s: Settings) -> int:
    db = _db(s)
    user = db.get_user(a.username)
    if user is None:
        print(f"No user {a.username!r}.", file=sys.stderr)
        return 1
    split = lambda v: {r.strip() for r in v.split(",") if r.strip()}      # noqa: E731
    add, remove = split(a.add), split(a.remove)
    if (add | remove) - set(RIGHTS):
        print(f"rights must be a comma-separated list of {', '.join(RIGHTS)}", file=sys.stderr)
        return 2
    rights = sorted((set(user["rights"]) | add) - remove)
    if not rights:
        print("A user needs at least one right.", file=sys.stderr)
        return 2
    if add or remove:
        db.set_user_rights(a.username, rights)
    print(f"{a.username}: {', '.join(rights)}")
    return 0


def cmd_user_delete(a, s: Settings) -> int:
    db = _db(s)
    if db.get_user(a.username) is None:
        print(f"No user {a.username!r}.", file=sys.stderr)
        return 1
    if not a.yes:
        print(f"This deletes {a.username!r} with all their chats, files and devices, for good. "
              "Run again with --yes to do it.", file=sys.stderr)
        return 2
    images.forget(s, db, a.username)
    db.delete_user(a.username)
    print(f"User {a.username} deleted.")
    return 0


def cmd_device_list(a, s: Settings) -> int:
    _table([[d["id"], d["username"], d["label"] or "?", d["how"], _when(d["created"]), _when(d["last_seen"])]
            for d in _db(s).list_devices(a.username)], ["id", "user", "device", "via", "added", "last seen"])
    return 0


def cmd_device_revoke(a, s: Settings) -> int:
    if _db(s).revoke_device(a.id):
        print(f"Device {a.id} revoked; it sees the private page from now on and its sign-in has ended.")
        return 0
    print(f"No active device {a.id}.", file=sys.stderr)
    return 1


def cmd_device_link(a, s: Settings) -> int:
    db = _db(s)
    if db.get_user(a.username) is None:
        print(f"No user {a.username!r}. New people get an invite (invite-create).", file=sys.stderr)
        return 1
    raw = gate.new_token()
    link = db.create_device_link(a.username, gate.token_hash(raw), a.hours)
    print(f"Device link {link['id']} for {a.username}, valid until {_when(link['expires'])} UTC, works once. "
          "After opening it they sign in as usual:")
    print(f"{s.ORIGIN.rstrip('/')}/#{raw}")
    return 0


def cmd_link_list(a, s: Settings) -> int:
    _table([[k["id"], k["username"], _state(k, "used"), _when(k["created"]), _when(k["expires"])]
            for k in _db(s).list_device_links()], ["id", "user", "state", "created", "expires"])
    return 0


def cmd_link_revoke(a, s: Settings) -> int:
    if _db(s).revoke_device_link(a.id):
        print(f"Device link {a.id} revoked.")
        return 0
    print(f"No open device link {a.id}.", file=sys.stderr)
    return 1


def _vault_table(db: DB) -> None:
    _table([[t, n["encrypted"], n["readable"]] for t, n in db.vault_status().items()], ["table", "encrypted", "readable"])


def cmd_vault_status(a, s: Settings) -> int:
    print("New text is encrypted." if s.VAULT_KEY else "Encryption is off (no VAULT_KEY).")
    db = _db(s)
    print(f"{sum(db.lock_info(u['username'])['on'] for u in db.list_users())} account(s) locked with a passkey.")
    _vault_table(db)
    return 0


def cmd_vault_convert(a, s: Settings) -> int:
    encrypt = a.cmd == "vault-encrypt"
    if not a.yes:
        print("This encrypts every chat, file and setting that is still readable. Make a backup first and keep VAULT_KEY safe: "
              "without it everything is lost." if encrypt else
              "This makes every chat, file and setting readable in the database again.", "Run again with --yes to do it.",
              file=sys.stderr)
        return 2
    db = _db(s)
    print(f"{db.vault_convert(encrypt)} values {'encrypted' if encrypt else 'decrypted'}.")
    _vault_table(db)
    if not encrypt:
        print("Now remove VAULT_KEY and restart Dewdrop: until then it can't open or save chats.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m coder.cli", description="Dewdrop admin (SPEC §18.4)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("invite-create", help="a single-use invite link for a new person (7 days)")
    c.add_argument("--rights", default="chat", help="comma-separated: chat, evidence (Clear Source), uncensored, browser, admin")
    c.add_argument("--note", default="", help="who it is for (shown in invite-list)")
    c.set_defaults(fn=cmd_invite_create)
    sub.add_parser("invite-list").set_defaults(fn=cmd_invite_list)
    c = sub.add_parser("invite-revoke")
    c.add_argument("id", type=int)
    c.set_defaults(fn=cmd_invite_revoke)
    sub.add_parser("user-list").set_defaults(fn=cmd_user_list)
    c = sub.add_parser("user-rights", help="show or change what a user may use")
    c.add_argument("username")
    c.add_argument("--add", default="", help="comma-separated rights")
    c.add_argument("--remove", default="", help="comma-separated rights")
    c.set_defaults(fn=cmd_user_rights)
    c = sub.add_parser("user-delete", help="delete a user and everything of theirs")
    c.add_argument("username")
    c.add_argument("--yes", action="store_true")
    c.set_defaults(fn=cmd_user_delete)
    c = sub.add_parser("device-list")
    c.add_argument("username", nargs="?")
    c.set_defaults(fn=cmd_device_list)
    c = sub.add_parser("device-revoke")
    c.add_argument("id", type=int)
    c.set_defaults(fn=cmd_device_revoke)
    c = sub.add_parser("device-link", help="a single-use link that lets an existing user in on a new device")
    c.add_argument("username")
    c.add_argument("--hours", type=int, default=gate.LINK_HOURS)
    c.set_defaults(fn=cmd_device_link)
    sub.add_parser("link-list", help="device links").set_defaults(fn=cmd_link_list)
    c = sub.add_parser("link-revoke")
    c.add_argument("id", type=int)
    c.set_defaults(fn=cmd_link_revoke)
    sub.add_parser("vault-status", help="how much is encrypted (counts only)").set_defaults(fn=cmd_vault_status)
    for name, text in (("vault-encrypt", "encrypt what is still readable"), ("vault-decrypt", "undo: make everything readable again")):
        c = sub.add_parser(name, help=text)
        c.add_argument("--yes", action="store_true")
        c.set_defaults(fn=cmd_vault_convert)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return int(a.fn(a, Settings()))
    except VaultError as e:
        print(f"Encryption: {e}.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
