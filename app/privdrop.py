"""POSIX non-root privilege detection and safe privilege dropping utilities."""

from __future__ import annotations

import os
from typing import Iterable


def get_process_identity() -> dict[str, object]:
    """Return current OS process UID/user info and whether running with root privileges."""
    if os.name == "nt" or not hasattr(os, "geteuid"):
        return {
            "is_root": False,
            "uid": None,
            "username": os.environ.get("USERNAME", "windows"),
            "platform": os.name,
        }
    uid = os.geteuid()
    username = str(uid)
    try:
        import pwd

        username = pwd.getpwuid(uid).pw_name
    except Exception:
        pass
    return {
        "is_root": uid == 0,
        "uid": uid,
        "username": username,
        "platform": "posix",
    }


def _chown_tree(path: str, uid: int, gid: int) -> None:
    if not path or not os.path.exists(path):
        return
    try:
        os.chown(path, uid, gid)
    except OSError:
        return
    if os.path.isdir(path):
        for root, dirs, files in os.walk(path):
            for name in dirs:
                try:
                    os.chown(os.path.join(root, name), uid, gid)
                except OSError:
                    pass
            for name in files:
                try:
                    os.chown(os.path.join(root, name), uid, gid)
                except OSError:
                    pass


def drop_root_privileges(
    target_user: str | None = None, writable_paths: Iterable[str] = ()
) -> dict[str, object]:
    """
    If running as POSIX root (UID 0), switch process UID/GID to an unprivileged account.

    - If `target_user` is provided (via `--user` or env), resolves that user and fails fast if missing.
    - Otherwise checks whether dedicated `rainyclouds` or `pterolite` user exists and switches if paths remain reachable.
    """
    info = get_process_identity()
    if not info["is_root"]:
        return info

    try:
        import pwd
    except ImportError:
        return info

    requested = (target_user or "").strip()
    pw_entry = None
    if requested:
        try:
            pw_entry = pwd.getpwnam(requested)
        except KeyError as exc:
            raise SystemExit(
                f"Configured non-root user '{requested}' does not exist. "
                f"Run scripts/harden_nonroot.sh or create user '{requested}' first."
            ) from exc
    else:
        for candidate in ("rainyclouds", "pterolite"):
            try:
                pw_entry = pwd.getpwnam(candidate)
                break
            except KeyError:
                continue

    if pw_entry is None:
        return info

    uid, gid = pw_entry.pw_uid, pw_entry.pw_gid
    if uid == 0:
        return info

    # Ensure writable runtime directories/files remain accessible after dropping root
    for p in writable_paths:
        abs_p = os.path.abspath(p)
        parent = abs_p if os.path.isdir(abs_p) else os.path.dirname(abs_p)
        if parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)
        _chown_tree(abs_p if os.path.exists(abs_p) else parent, uid, gid)

    try:
        os.initgroups(pw_entry.pw_name, gid)
    except Exception:
        pass
    os.setgid(gid)
    os.setuid(uid)
    os.environ["HOME"] = pw_entry.pw_dir
    os.environ["USER"] = pw_entry.pw_name
    return get_process_identity()
