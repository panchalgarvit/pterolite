"""Authentication, session management, API keys, and RBAC helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from http.cookies import SimpleCookie
from typing import Any

from app.db import Database, row_to_dict, utc_now

SESSION_COOKIE_NAME = "pterolite_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 days


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_session(db: Database, user_id: int) -> str:
    """Create a new opaque session token and persist its SHA-256 hash."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = _sha256(raw_token)
    now = utc_now()
    with db.write() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        conn.execute(
            """
            INSERT INTO sessions (token_hash, user_id, expires_at, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (token_hash, user_id, now + SESSION_TTL_SECONDS, now),
        )
    return raw_token


def revoke_session(db: Database, raw_token: str) -> None:
    if not raw_token:
        return
    with db.write() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_sha256(raw_token),))


def create_api_key(db: Database, user_id: int, name: str, role_scope: str) -> tuple[dict[str, Any], str]:
    """Generate a Pterodactyl-style API key (`ptlc_` or `ptla_`) and store its hash."""
    prefix_tag = "ptla_" if role_scope == "admin" else "ptlc_"
    raw_key = f"{prefix_tag}{secrets.token_urlsafe(32)}"
    key_prefix = raw_key[:12]
    key_hash = _sha256(raw_key)
    now = utc_now()
    with db.write() as conn:
        cur = conn.execute(
            """
            INSERT INTO api_keys (user_id, name, key_prefix, key_hash, role_scope, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, name, key_prefix, key_hash, role_scope, now),
        )
        row = conn.execute("SELECT * FROM api_keys WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row), raw_key


def extract_session_token(headers: Any) -> str | None:
    cookie_header = headers.get("Cookie")
    if cookie_header:
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
            if SESSION_COOKIE_NAME in cookie:
                return cookie[SESSION_COOKIE_NAME].value
        except Exception:
            pass
    return None


def authenticate_request(db: Database, headers: Any) -> dict[str, Any] | None:
    """Resolve authenticated user from Bearer token, API key, or session cookie."""
    auth_header = headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token.startswith("ptlc_") or token.startswith("ptla_"):
            return _authenticate_api_key(db, token)
        user = _authenticate_session_token(db, token)
        if user:
            return user

    raw_cookie_token = extract_session_token(headers)
    if raw_cookie_token:
        return _authenticate_session_token(db, raw_cookie_token)
    return None


def _authenticate_session_token(db: Database, raw_token: str) -> dict[str, Any] | None:
    now = utc_now()
    with db.read() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.email, u.role, u.suspended, u.created_at, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ?
            """,
            (_sha256(raw_token), now),
        ).fetchone()
    if not row or row["suspended"]:
        return None
    user = dict(row)
    user["auth_type"] = "session"
    user["token_scope"] = user["role"]
    return user


def _authenticate_api_key(db: Database, raw_key: str) -> dict[str, Any] | None:
    key_hash = _sha256(raw_key)
    with db.read() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.email, u.role, u.suspended, u.created_at,
                   k.id AS api_key_id, k.role_scope
            FROM api_keys k
            JOIN users u ON u.id = k.user_id
            WHERE k.key_hash = ?
            """,
            (key_hash,),
        ).fetchone()
    if not row or row["suspended"]:
        return None
    # Prevent privilege escalation if a user was demoted from admin to client
    if row["role_scope"] == "admin" and row["role"] != "admin":
        return None
    with db.write() as conn:
        conn.execute(
            "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
            (utc_now(), row["api_key_id"]),
        )
    user = dict(row)
    user["auth_type"] = "api_key"
    user["token_scope"] = row["role_scope"]
    return user


def authenticate_node(db: Database, headers: Any) -> dict[str, Any] | None:
    """Authenticate a linked node daemon via `X-Node-Id` + `Authorization: Bearer <token_secret>`."""
    token_id = headers.get("X-Node-Id", "").strip()
    auth_header = headers.get("Authorization", "")
    if not token_id or not auth_header.startswith("Bearer "):
        return None
    secret = auth_header[7:].strip()
    with db.read() as conn:
        node = row_to_dict(
            conn.execute("SELECT * FROM nodes WHERE token_id = ?", (token_id,)).fetchone()
        )
    if not node:
        return None
    if not hmac.compare_digest(node["token_secret"], secret):
        return None
    return node


def get_server_access(
    db: Database, user: dict[str, Any], server_id_or_uuid: str | int
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return `(server_dict, permissions)` if user may access this server, else `(None, [])`."""
    with db.read() as conn:
        if isinstance(server_id_or_uuid, int) or str(server_id_or_uuid).isdigit():
            srv = row_to_dict(
                conn.execute(
                    """
                    SELECT s.*, n.name AS node_name, n.fqdn AS node_fqdn, n.scheme AS node_scheme,
                           n.daemon_port AS node_daemon_port, n.status AS node_status,
                           n.token_id AS node_token_id, n.token_secret AS node_token_secret,
                           e.name AS egg_name, e.stop_command AS egg_stop_command, e.env_schema_json,
                           u.username AS owner_username, u.email AS owner_email
                    FROM servers s
                    JOIN nodes n ON n.id = s.node_id
                    JOIN eggs e ON e.id = s.egg_id
                    JOIN users u ON u.id = s.owner_id
                    WHERE s.id = ?
                    """,
                    (int(server_id_or_uuid),),
                ).fetchone()
            )
        else:
            srv = row_to_dict(
                conn.execute(
                    """
                    SELECT s.*, n.name AS node_name, n.fqdn AS node_fqdn, n.scheme AS node_scheme,
                           n.daemon_port AS node_daemon_port, n.status AS node_status,
                           n.token_id AS node_token_id, n.token_secret AS node_token_secret,
                           e.name AS egg_name, e.stop_command AS egg_stop_command, e.env_schema_json,
                           u.username AS owner_username, u.email AS owner_email
                    FROM servers s
                    JOIN nodes n ON n.id = s.node_id
                    JOIN eggs e ON e.id = s.egg_id
                    JOIN users u ON u.id = s.owner_id
                    WHERE s.uuid = ?
                    """,
                    (str(server_id_or_uuid),),
                ).fetchone()
            )
        if not srv:
            return None, []

        if user["role"] == "admin" and user.get("token_scope", "admin") == "admin":
            return srv, ["console", "power", "files", "startup", "domains", "subusers", "admin"]

        if srv["owner_id"] == user["id"]:
            return srv, ["console", "power", "files", "startup", "domains", "subusers"]

        sub = conn.execute(
            "SELECT permissions_json FROM server_subusers WHERE server_id = ? AND user_id = ?",
            (srv["id"], user["id"]),
        ).fetchone()
        if sub:
            try:
                perms = json.loads(sub["permissions_json"])
            except Exception:
                perms = []
            return srv, perms

    return None, []
