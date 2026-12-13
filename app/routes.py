"""REST API router for PteroLite (Client, Admin, and Node Link endpoints)."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import uuid
from typing import Any

from app.auth import (
    ALL_SERVER_PERMISSIONS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    authenticate_node,
    authenticate_request,
    build_totp_uri,
    create_api_key,
    create_session,
    extract_session_token,
    generate_totp_secret,
    get_server_access,
    revoke_session,
    verify_totp,
)
from app.db import (
    SUBDOMAIN_LABEL_RE,
    Database,
    allocate_unique_subdomain,
    hash_password,
    log_activity,
    row_to_dict,
    utc_now,
    verify_password,
)
from app.dns_utils import (
    delete_cloudflare_srv,
    generate_domain_configs,
    is_valid_domain,
    resolve_srv_target,
    sync_cloudflare_srv,
    verify_domain_dns,
)
from app.modrinth import (
    detect_server_mc_profile,
    list_mc_versions,
    resolve_compatible_version,
    resolve_server_jar_url,
    search_compatible_projects,
)
from app.node_client import ConsoleHub, NodeClientError, call_node, node_base_url
from app.privdrop import get_process_identity


class ApiResponse:
    """Structured HTTP response returned by route handlers."""

    def __init__(
        self,
        status: int = 200,
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self.body = body if body is not None else {}
        self.headers = headers or {}


def ok(data: dict[str, Any] | None = None, status: int = 200, headers: dict[str, str] | None = None) -> ApiResponse:
    payload = {"ok": True}
    if data:
        payload.update(data)
    return ApiResponse(status=status, body=payload, headers=headers)


def err(message: str, status: int = 400) -> ApiResponse:
    return ApiResponse(status=status, body={"ok": False, "error": message})


def _sanitize_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "role": row["role"],
        "suspended": bool(row["suspended"]),
        "totp_enabled": bool(row.get("totp_enabled", 0)),
        "created_at": row["created_at"],
    }


def _get_panel_settings(db: Database) -> dict[str, str]:
    with db.read() as conn:
        rows = conn.execute("SELECT key, value FROM panel_settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def _sanitize_node(row: dict[str, Any], include_secret: bool = False) -> dict[str, Any]:
    try:
        telemetry = json.loads(row.get("telemetry_json") or "{}")
    except Exception:
        telemetry = {}
    data = {
        "id": row["id"],
        "uuid": row["uuid"],
        "name": row["name"],
        "description": row["description"],
        "fqdn": row["fqdn"],
        "scheme": row["scheme"],
        "daemon_port": row["daemon_port"],
        "memory_mb": row["memory_mb"],
        "disk_mb": row["disk_mb"],
        "cpu_cores": row["cpu_cores"],
        "token_id": row["token_id"],
        "status": row["status"],
        "last_seen_at": row["last_seen_at"],
        "telemetry": telemetry,
        "maintenance_mode": bool(row["maintenance_mode"]),
        "created_at": row["created_at"],
    }
    if include_secret:
        data["token_secret"] = row["token_secret"]
    return data


def _resolve_server_env(srv: dict[str, Any], primary_alloc: dict[str, Any] | None) -> dict[str, str]:
    try:
        env = {str(k): str(v) for k, v in json.loads(srv.get("env_json") or "{}").items()}
    except Exception:
        env = {}
    env["SERVER_MEMORY"] = str(srv["memory_mb"])
    env["SERVER_UUID"] = str(srv["uuid"])
    if primary_alloc:
        env["SERVER_IP"] = str(primary_alloc["ip"])
        env["SERVER_PORT"] = str(primary_alloc["port"])
    else:
        env.setdefault("SERVER_IP", "127.0.0.1")
        env.setdefault("SERVER_PORT", "8080")
    return env


def _render_startup_command(template: str, env: dict[str, str]) -> str:
    def _repl(match: re.Match[str]) -> str:
        key = match.group(1)
        return str(env.get(key, ""))

    return re.sub(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", _repl, template).strip()


def _server_public_hostname(
    srv: dict[str, Any], settings: dict[str, str], domains: list[dict[str, Any]] | None = None
) -> str:
    pub_domain = (settings.get("public_domain") or "").strip().lower().rstrip(".")
    sub = (srv.get("subdomain") or "").strip().lower()
    if pub_domain and sub:
        return f"{sub}.{pub_domain}"
    if domains:
        return domains[0]["domain_name"]
    if pub_domain and srv.get("id"):
        return f"srv-{srv['id']}.{pub_domain}"
    return str(srv.get("node_fqdn") or "localhost")


def _sync_server_dns(db: Database, server_id: int) -> dict[str, Any]:
    """Sync allocation alias and Cloudflare `_minecraft._tcp` SRV record for a server."""
    settings = _get_panel_settings(db)
    with db.read() as conn:
        srv = row_to_dict(
            conn.execute(
                """
                SELECT s.*, n.fqdn AS node_fqdn
                FROM servers s
                JOIN nodes n ON n.id = s.node_id
                WHERE s.id = ?
                """,
                (server_id,),
            ).fetchone()
        )
        alloc = row_to_dict(
            conn.execute(
                "SELECT id, port FROM allocations WHERE server_id = ? ORDER BY id ASC LIMIT 1",
                (server_id,),
            ).fetchone()
        )
    if not srv:
        return {"configured": False, "synced": False, "detail": "Server not found"}

    sub = (srv.get("subdomain") or "").strip().lower()
    pub_domain = (settings.get("public_domain") or "").strip().lower().rstrip(".")
    if alloc and sub and pub_domain:
        with db.write() as conn:
            conn.execute(
                "UPDATE allocations SET alias = ? WHERE id = ?",
                (f"{sub}.{pub_domain}", alloc["id"]),
            )

    ext_port = int(srv.get("external_port") or 0)
    port = ext_port if 1 <= ext_port <= 65535 else (int(alloc["port"]) if alloc else None)
    cf_res = sync_cloudflare_srv(
        settings,
        sub,
        port,
        existing_record_id=srv.get("cf_srv_record_id") or "",
        node_fqdn=srv.get("node_fqdn") or "",
    )
    if cf_res.get("synced") and cf_res.get("record_id"):
        with db.write() as conn:
            conn.execute(
                "UPDATE servers SET cf_srv_record_id = ? WHERE id = ?",
                (cf_res["record_id"], server_id),
            )
    return cf_res


def _fetch_server_bundle(
    db: Database, srv: dict[str, Any], permissions: list[str], is_admin: bool = False
) -> dict[str, Any]:
    settings = _get_panel_settings(db)
    with db.read() as conn:
        allocs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, node_id, ip, port, alias, notes FROM allocations WHERE server_id = ? ORDER BY id ASC",
                (srv["id"],),
            ).fetchall()
        ]
        domains = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM domains WHERE server_id = ? ORDER BY created_at DESC",
                (srv["id"],),
            ).fetchall()
        ]

    pub_domain = (settings.get("public_domain") or "").strip().lower().rstrip(".")
    mask_ip = settings.get("mask_node_ip", "1") == "1"
    public_host = _server_public_hostname(srv, settings, domains)
    custom_addr = str(srv.get("custom_address") or "").strip()
    port = allocs[0]["port"] if allocs else None
    cf_configured = bool((settings.get("cf_api_token") or "").strip() and (settings.get("cf_zone_id") or "").strip())
    srv_active = bool(srv.get("cf_srv_record_id")) or (cf_configured and bool(srv.get("subdomain")) and bool(pub_domain))

    if custom_addr:
        display_address = custom_addr
    elif public_host:
        if srv_active or port in (None, 25565):
            display_address = public_host
        else:
            display_address = f"{public_host}:{port}"
    else:
        display_address = f"{srv.get('node_fqdn')}:{port}" if port else str(srv.get("node_fqdn") or "")

    direct_address = custom_addr or (f"{public_host}:{port}" if (public_host and port) else display_address)
    masked_host = custom_addr or public_host

    if mask_ip and not is_admin:
        for a in allocs:
            a["ip"] = masked_host
        visible_node_fqdn = masked_host
    else:
        visible_node_fqdn = srv.get("node_fqdn")

    primary_alloc = allocs[0] if allocs else None
    env_map = _resolve_server_env(srv, primary_alloc)
    try:
        stats = json.loads(srv.get("stats_json") or "{}")
    except Exception:
        stats = {}
    try:
        egg_schema = json.loads(srv.get("env_schema_json") or "[]")
    except Exception:
        egg_schema = []

    enriched_domains = []
    config_target = public_host if (mask_ip and not is_admin) else str(srv.get("node_fqdn") or public_host)
    raw_fqdn = str(srv.get("node_fqdn") or "")
    for d in domains:
        d_copy = dict(d)
        d_copy["verified"] = bool(d["verified"])
        d_copy["ssl_enabled"] = bool(d["ssl_enabled"])
        if mask_ip and not is_admin and raw_fqdn and raw_fqdn in str(d_copy.get("dns_detail") or ""):
            d_copy["dns_detail"] = str(d_copy["dns_detail"]).replace(raw_fqdn, public_host)
        d_copy["configs"] = generate_domain_configs(d, config_target)
        enriched_domains.append(d_copy)

    return {
        "id": srv["id"],
        "uuid": srv["uuid"],
        "name": srv["name"],
        "description": srv["description"],
        "subdomain": srv.get("subdomain") or "",
        "public_domain": pub_domain,
        "public_hostname": public_host,
        "display_address": display_address,
        "direct_address": direct_address,
        "custom_address": custom_addr,
        "srv_synced": bool(srv.get("cf_srv_record_id")),
        "external_port": int(srv.get("external_port") or 0),
        "owner_id": srv["owner_id"],
        "owner_username": srv.get("owner_username"),
        "owner_email": srv.get("owner_email"),
        "node_id": srv["node_id"],
        "node_name": srv.get("node_name"),
        "node_fqdn": visible_node_fqdn,
        "node_status": srv.get("node_status"),
        "egg_id": srv["egg_id"],
        "egg_name": srv.get("egg_name"),
        "egg_stop_command": srv.get("egg_stop_command", "__SIGINT__"),
        "env_schema": egg_schema,
        "memory_mb": srv["memory_mb"],
        "disk_mb": srv["disk_mb"],
        "cpu_limit": srv["cpu_limit"],
        "startup_command": srv["startup_command"],
        "resolved_startup_command": _render_startup_command(srv["startup_command"], env_map),
        "env": json.loads(srv.get("env_json") or "{}"),
        "status": srv["status"],
        "suspended": bool(srv["suspended"]),
        "stats": stats,
        "allocations": allocs,
        "primary_allocation": primary_alloc,
        "domains": enriched_domains,
        "permissions": permissions,
        "created_at": srv["created_at"],
    }


def _build_node_runtime_payload(db: Database, srv: dict[str, Any]) -> dict[str, Any]:
    with db.read() as conn:
        allocs = [
            dict(r)
            for r in conn.execute(
                "SELECT id, ip, port, alias FROM allocations WHERE server_id = ? ORDER BY id ASC",
                (srv["id"],),
            ).fetchall()
        ]
    primary_alloc = allocs[0] if allocs else None
    env = _resolve_server_env(srv, primary_alloc)
    cmd = _render_startup_command(srv["startup_command"], env)
    return {
        "uuid": srv["uuid"],
        "name": srv["name"],
        "memory_mb": srv["memory_mb"],
        "disk_mb": srv["disk_mb"],
        "cpu_limit": srv["cpu_limit"],
        "startup_command": cmd,
        "stop_command": srv.get("egg_stop_command") or "__SIGINT__",
        "env": env,
        "allocations": allocs,
        "egg_name": srv.get("egg_name", ""),
    }


class ApiRouter:
    """Dispatches `/api/*` requests to Client, Admin, and Node handlers."""

    def __init__(self, db: Database, hub: ConsoleHub) -> None:
        self.db = db
        self.hub = hub

    def handle(
        self,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: Any,
        body: dict[str, Any],
        client_ip: str = "",
        base_url: str = "http://127.0.0.1:8080",
    ) -> ApiResponse:
        parts = [p for p in path.split("/") if p]
        # Expect /api/...
        if len(parts) < 2 or parts[0] != "api":
            return err("Not found", 404)

        section = parts[1]
        subparts = parts[2:]

        if section == "health" and method == "GET":
            return ok({"status": "ok", "time": utc_now()})

        if section == "panel" and subparts == ["meta"] and method == "GET":
            s = _get_panel_settings(self.db)
            return ok(
                {
                    "panel_name": s.get("panel_name", "Rainy Clouds"),
                    "announcement_text": s.get("announcement_text", ""),
                    "announcement_type": s.get("announcement_type", "info"),
                    "allow_registration": s.get("allow_registration", "1") == "1",
                    "default_theme": s.get("default_theme", "cyan"),
                    "nebula_motion": s.get("nebula_motion", "normal"),
                    "nebula_blur": int(s.get("nebula_blur", "18") or 18),
                    "nebula_particles": s.get("nebula_particles", "1") == "1",
                    "nebula_wallpaper_url": s.get("nebula_wallpaper_url", ""),
                    "nebula_wallpaper_dim": float(s.get("nebula_wallpaper_dim", "0.45") or 0.45),
                    "maintenance_message": s.get("maintenance_message", ""),
                    "public_domain": s.get("public_domain", "rainyclouds.sryze.cc"),
                    "mask_node_ip": s.get("mask_node_ip", "1") == "1",
                    "cf_srv_configured": bool((s.get("cf_api_token") or "").strip() and (s.get("cf_zone_id") or "").strip()),
                }
            )

        if section == "auth":
            return self._handle_auth(method, subparts, headers, body, client_ip)

        if section == "node":
            return self._handle_node_daemon(method, subparts, headers, body)

        # All remaining endpoints require an authenticated user
        user = authenticate_request(self.db, headers)
        if not user:
            return err("Authentication required", 401)

        if section == "account":
            return self._handle_account(method, subparts, user, body, client_ip)

        if section == "servers":
            return self._handle_servers(method, subparts, query, user, body, client_ip)

        if section == "admin":
            if user["role"] != "admin" or user.get("token_scope") != "admin":
                return err("Admin privileges required", 403)
            return self._handle_admin(method, subparts, query, user, body, client_ip, base_url)

        return err("Unknown API endpoint", 404)

    # ------------------------------------------------------------------
    # Auth & Account
    # ------------------------------------------------------------------
    def _handle_auth(
        self, method: str, parts: list[str], headers: Any, body: dict[str, Any], client_ip: str
    ) -> ApiResponse:
        action = parts[0] if parts else ""

        if action == "login" and method == "POST":
            identifier = str(body.get("identifier") or body.get("username") or body.get("email") or "").strip()
            password = str(body.get("password") or "")
            if not identifier or not password:
                return err("Username/email and password are required", 400)

            with self.db.read() as conn:
                user = row_to_dict(
                    conn.execute(
                        "SELECT * FROM users WHERE username = ? OR email = ?",
                        (identifier, identifier),
                    ).fetchone()
                )
            if not user or not verify_password(password, user["password_hash"]):
                return err("Invalid credentials", 401)
            if user["suspended"]:
                return err("This account is suspended. Contact an administrator.", 403)
            if user.get("totp_enabled"):
                code = str(body.get("totp_code") or "").strip()
                if not code:
                    return ApiResponse(
                        status=200,
                        body={"ok": True, "requires_2fa": True},
                    )
                if not verify_totp(user.get("totp_secret") or "", code):
                    return err("Invalid 2FA verification code", 401)

            ua = headers.get("User-Agent", "")
            token = create_session(self.db, user["id"], ip_address=client_ip, user_agent=ua)
            log_activity(self.db, "auth.login", user_id=user["id"], ip_address=client_ip)
            cookie = (
                f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; "
                f"Max-Age={SESSION_TTL_SECONDS}"
            )
            return ok(
                {"user": _sanitize_user(user), "token": token},
                headers={"Set-Cookie": cookie},
            )

        if action == "register" and method == "POST":
            settings = _get_panel_settings(self.db)
            if settings.get("allow_registration", "1") != "1":
                return err("Client self-registration is currently disabled by an administrator.", 403)
            username = str(body.get("username") or "").strip()
            email = str(body.get("email") or "").strip().lower()
            password = str(body.get("password") or "")
            if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
                return err("Username must be 3-32 characters (letters, numbers, _, ., -)", 400)
            if "@" not in email or "." not in email:
                return err("Valid email address is required", 400)
            if len(password) < 6:
                return err("Password must be at least 6 characters", 400)

            now = utc_now()
            try:
                with self.db.write() as conn:
                    cur = conn.execute(
                        """
                        INSERT INTO users (username, email, password_hash, role, suspended, created_at, updated_at)
                        VALUES (?, ?, ?, 'client', 0, ?, ?)
                        """,
                        (username, email, hash_password(password), now, now),
                    )
                    user = row_to_dict(
                        conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
                    )
            except sqlite3.IntegrityError:
                return err("Username or email is already registered", 409)

            token = create_session(self.db, user["id"])
            log_activity(self.db, "auth.register", user_id=user["id"], ip_address=client_ip)
            cookie = (
                f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; "
                f"Max-Age={SESSION_TTL_SECONDS}"
            )
            return ok(
                {"user": _sanitize_user(user), "token": token},
                status=201,
                headers={"Set-Cookie": cookie},
            )

        if action == "logout" and method == "POST":
            raw_cookie = extract_session_token(headers)
            auth_hdr = headers.get("Authorization", "")
            bearer = auth_hdr[7:].strip() if auth_hdr.startswith("Bearer ") else ""
            revoke_session(self.db, raw_cookie or bearer)
            return ok(
                {"logged_out": True},
                headers={"Set-Cookie": f"{SESSION_COOKIE_NAME}=; Path=/; HttpOnly; Max-Age=0"},
            )

        if action == "me" and method == "GET":
            user = authenticate_request(self.db, headers)
            if not user:
                return err("Not authenticated", 401)
            return ok({"user": _sanitize_user(user)})

        return err("Not found", 404)

    def _handle_account(
        self, method: str, parts: list[str], user: dict[str, Any], body: dict[str, Any], client_ip: str
    ) -> ApiResponse:
        action = parts[0] if parts else ""

        if action == "profile" and method == "PUT":
            username = str(body.get("username") or user["username"]).strip()
            email = str(body.get("email") or user["email"]).strip().lower()
            if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
                return err("Invalid username format", 400)
            if "@" not in email or "." not in email:
                return err("Valid email address is required", 400)
            try:
                with self.db.write() as conn:
                    conn.execute(
                        "UPDATE users SET username = ?, email = ?, updated_at = ? WHERE id = ?",
                        (username, email, utc_now(), user["id"]),
                    )
                    updated = row_to_dict(
                        conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
                    )
            except sqlite3.IntegrityError:
                return err("Username or email already in use", 409)
            log_activity(self.db, "account.profile_update", user_id=user["id"], ip_address=client_ip)
            return ok({"user": _sanitize_user(updated)})

        if action == "password" and method == "PUT":
            current_pw = str(body.get("current_password") or "")
            new_pw = str(body.get("new_password") or "")
            if len(new_pw) < 6:
                return err("New password must be at least 6 characters", 400)
            with self.db.read() as conn:
                row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
            if not row or not verify_password(current_pw, row["password_hash"]):
                return err("Current password is incorrect", 403)
            with self.db.write() as conn:
                conn.execute(
                    "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                    (hash_password(new_pw), utc_now(), user["id"]),
                )
            log_activity(self.db, "account.password_change", user_id=user["id"], ip_address=client_ip)
            return ok({"updated": True})

        if action == "api-keys":
            if method == "GET":
                with self.db.read() as conn:
                    keys = [
                        dict(r)
                        for r in conn.execute(
                            """
                            SELECT id, name, key_prefix, role_scope, last_used_at, created_at
                            FROM api_keys WHERE user_id = ? ORDER BY created_at DESC
                            """,
                            (user["id"],),
                        ).fetchall()
                    ]
                return ok({"api_keys": keys})
            if method == "POST":
                name = str(body.get("name") or "API Key").strip()[:64]
                requested_scope = str(body.get("role_scope") or "client").strip()
                scope = "admin" if (requested_scope == "admin" and user["role"] == "admin") else "client"
                key_row, raw_key = create_api_key(self.db, user["id"], name, scope)
                log_activity(
                    self.db,
                    "account.api_key_create",
                    user_id=user["id"],
                    detail={"name": name, "scope": scope},
                    ip_address=client_ip,
                )
                return ok(
                    {
                        "api_key": {
                            "id": key_row["id"],
                            "name": key_row["name"],
                            "key_prefix": key_row["key_prefix"],
                            "role_scope": key_row["role_scope"],
                            "created_at": key_row["created_at"],
                        },
                        "secret": raw_key,
                    },
                    status=201,
                )
            if method == "DELETE" and len(parts) == 2 and parts[1].isdigit():
                with self.db.write() as conn:
                    cur = conn.execute(
                        "DELETE FROM api_keys WHERE id = ? AND user_id = ?",
                        (int(parts[1]), user["id"]),
                    )
                if cur.rowcount == 0:
                    return err("API key not found", 404)
                return ok({"deleted": True})

        if action == "2fa":
            sub_op = parts[1] if len(parts) > 1 else ""
            if sub_op == "setup" and method == "POST":
                secret = generate_totp_secret()
                with self.db.write() as conn:
                    conn.execute(
                        "UPDATE users SET totp_secret = ?, updated_at = ? WHERE id = ?",
                        (secret, utc_now(), user["id"]),
                    )
                settings = _get_panel_settings(self.db)
                uri = build_totp_uri(secret, user["email"], settings.get("panel_name", "Rainy Clouds"))
                return ok({"secret": secret, "otpauth_uri": uri})

            if sub_op == "enable" and method == "POST":
                code = str(body.get("code") or "").strip()
                with self.db.read() as conn:
                    row = conn.execute("SELECT totp_secret FROM users WHERE id = ?", (user["id"],)).fetchone()
                if not row or not row["totp_secret"]:
                    return err("Run 2FA setup first", 400)
                if not verify_totp(row["totp_secret"], code):
                    return err("Invalid 6-digit TOTP code", 400)
                with self.db.write() as conn:
                    conn.execute("UPDATE users SET totp_enabled = 1, updated_at = ? WHERE id = ?", (utc_now(), user["id"]))
                log_activity(self.db, "account.2fa_enable", user_id=user["id"], ip_address=client_ip)
                return ok({"totp_enabled": True})

            if sub_op == "disable" and method == "POST":
                pw = str(body.get("password") or "")
                with self.db.read() as conn:
                    row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
                if not row or not verify_password(pw, row["password_hash"]):
                    return err("Password verification failed", 403)
                with self.db.write() as conn:
                    conn.execute(
                        "UPDATE users SET totp_enabled = 0, totp_secret = '', updated_at = ? WHERE id = ?",
                        (utc_now(), user["id"]),
                    )
                log_activity(self.db, "account.2fa_disable", user_id=user["id"], ip_address=client_ip)
                return ok({"totp_enabled": False})

        if action == "sessions":
            if len(parts) == 1 and method == "GET":
                now = utc_now()
                cur_hash = user.get("session_token_hash", "")
                with self.db.read() as conn:
                    rows = conn.execute(
                        """
                        SELECT token_hash, user_agent, ip_address, expires_at, created_at
                        FROM sessions WHERE user_id = ? AND expires_at > ?
                        ORDER BY created_at DESC
                        """,
                        (user["id"], now),
                    ).fetchall()
                sessions = [
                    {
                        "id_prefix": r["token_hash"][:16],
                        "user_agent": r["user_agent"] or "API / Browser",
                        "ip_address": r["ip_address"] or "—",
                        "expires_at": r["expires_at"],
                        "created_at": r["created_at"],
                        "is_current": r["token_hash"] == cur_hash,
                    }
                    for r in rows
                ]
                return ok({"sessions": sessions})
            if len(parts) == 2 and method == "DELETE":
                prefix = parts[1]
                with self.db.write() as conn:
                    cur = conn.execute(
                        "DELETE FROM sessions WHERE user_id = ? AND token_hash LIKE ?",
                        (user["id"], f"{prefix}%"),
                    )
                if cur.rowcount == 0:
                    return err("Session not found", 404)
                return ok({"revoked": True})

        if action == "activity" and method == "GET":
            with self.db.read() as conn:
                logs = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT * FROM activity_logs WHERE user_id = ?
                        ORDER BY created_at DESC LIMIT 40
                        """,
                        (user["id"],),
                    ).fetchall()
                ]
            return ok({"activity": logs})

        return err("Not found", 404)

    # ------------------------------------------------------------------
    # Client Server Operations
    # ------------------------------------------------------------------
    def _handle_servers(
        self,
        method: str,
        parts: list[str],
        query: dict[str, list[str]],
        user: dict[str, Any],
        body: dict[str, Any],
        client_ip: str,
    ) -> ApiResponse:
        if not parts and method == "GET":
            show_all = query.get("all", ["0"])[0] == "1" and user["role"] == "admin"
            with self.db.read() as conn:
                if show_all:
                    rows = conn.execute(
                        """
                        SELECT s.*, n.name AS node_name, n.fqdn AS node_fqdn, n.scheme AS node_scheme,
                               n.daemon_port AS node_daemon_port, n.status AS node_status,
                               e.name AS egg_name, e.stop_command AS egg_stop_command, e.env_schema_json,
                               u.username AS owner_username, u.email AS owner_email
                        FROM servers s
                        JOIN nodes n ON n.id = s.node_id
                        JOIN eggs e ON e.id = s.egg_id
                        JOIN users u ON u.id = s.owner_id
                        ORDER BY s.id DESC
                        """
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT DISTINCT s.*, n.name AS node_name, n.fqdn AS node_fqdn, n.scheme AS node_scheme,
                               n.daemon_port AS node_daemon_port, n.status AS node_status,
                               e.name AS egg_name, e.stop_command AS egg_stop_command, e.env_schema_json,
                               u.username AS owner_username, u.email AS owner_email
                        FROM servers s
                        JOIN nodes n ON n.id = s.node_id
                        JOIN eggs e ON e.id = s.egg_id
                        JOIN users u ON u.id = s.owner_id
                        LEFT JOIN server_subusers su ON su.server_id = s.id AND su.user_id = ?
                        WHERE s.owner_id = ? OR su.user_id = ?
                        ORDER BY s.id DESC
                        """,
                        (user["id"], user["id"], user["id"]),
                    ).fetchall()

            is_adm = user["role"] == "admin"
            servers = []
            for r in rows:
                srv_dict = dict(r)
                perms = (
                    list(ALL_SERVER_PERMISSIONS)
                    if srv_dict["owner_id"] == user["id"] or is_adm
                    else ["console", "power", "files", "startup", "domains"]
                )
                servers.append(_fetch_server_bundle(self.db, srv_dict, perms, is_admin=is_adm))
            return ok({"servers": servers})

        if parts == ["bulk-power"] and method == "POST":
            action = str(body.get("action") or "").lower()
            if action not in ("start", "stop", "restart", "kill"):
                return err("Invalid power action", 400)
            with self.db.read() as conn:
                rows = conn.execute(
                    """
                    SELECT DISTINCT s.id FROM servers s
                    LEFT JOIN server_subusers su ON su.server_id = s.id AND su.user_id = ?
                    WHERE (s.owner_id = ? OR su.user_id = ? OR ? = 'admin') AND s.suspended = 0
                    """,
                    (user["id"], user["id"], user["id"], user["role"]),
                ).fetchall()
            results = []
            for r in rows:
                srv_item, p_item = get_server_access(self.db, user, r["id"])
                if not srv_item or "power" not in p_item:
                    continue
                try:
                    runtime_payload = _build_node_runtime_payload(self.db, srv_item)
                    res = call_node(
                        srv_item,
                        "POST",
                        f"/api/servers/{srv_item['uuid']}/power",
                        {"action": action, "server": runtime_payload},
                        timeout=4.0,
                    )
                    new_status = res.get("status") or ("starting" if action in ("start", "restart") else "stopping")
                    with self.db.write() as conn:
                        conn.execute(
                            "UPDATE servers SET status = ?, updated_at = ? WHERE id = ?",
                            (new_status, utc_now(), srv_item["id"]),
                        )
                    self.hub.publish(srv_item["uuid"], "status", {"status": new_status})
                    results.append({"id": srv_item["id"], "ok": True, "status": new_status})
                except NodeClientError as exc:
                    results.append({"id": srv_item["id"], "ok": False, "error": str(exc)})
            return ok({"results": results})

        server_ident = parts[0]
        srv, perms = get_server_access(self.db, user, server_ident)
        if not srv:
            return err("Server not found or access denied", 404)

        if len(parts) == 1 and method == "GET":
            return ok({"server": _fetch_server_bundle(self.db, srv, perms, is_admin=(user["role"] == "admin"))})

        if srv["suspended"] and user["role"] != "admin":
            return err("Server is suspended by an administrator", 403)

        sub = parts[1]

        if sub == "power" and method == "POST":
            if "power" not in perms:
                return err("Missing 'power' permission", 403)
            action = str(body.get("action") or "").lower()
            if action not in ("start", "stop", "restart", "kill"):
                return err("Invalid power action. Must be start, stop, restart, or kill.", 400)

            runtime_payload = _build_node_runtime_payload(self.db, srv)
            if action in ("start", "restart"):
                mc_prof = detect_server_mc_profile(srv)
                jar_name = runtime_payload["env"].get("SERVER_JARFILE", "").strip()
                if mc_prof["is_minecraft"]:
                    try:
                        java_res = call_node(srv, "GET", "/api/java/status", timeout=6.0)
                        java_info = java_res.get("java") or {}
                        if not java_info.get("installed") or int(java_info.get("major") or 0) < 25:
                            self.hub.publish(
                                srv["uuid"],
                                "log",
                                {
                                    "ts": utc_now(),
                                    "stream": "daemon",
                                    "text": f"[Rainy Clouds] Java {java_info.get('major') or 0} detected — auto-installing Eclipse Temurin Java 25 JRE...",
                                },
                            )
                            inst = call_node(srv, "POST", "/api/java/install", {}, timeout=190.0)
                            self.hub.publish(
                                srv["uuid"],
                                "log",
                                {
                                    "ts": utc_now(),
                                    "stream": "daemon",
                                    "text": f"[Rainy Clouds] {inst.get('output') or 'Java 25 ready.'}",
                                },
                            )
                    except Exception as exc:
                        self.hub.publish(
                            srv["uuid"],
                            "log",
                            {
                                "ts": utc_now(),
                                "stream": "stderr",
                                "text": f"[Rainy Clouds] Java 25 auto-install warning: {exc}",
                            },
                        )
                if mc_prof["is_minecraft"] and jar_name:
                    try:
                        listed = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/files/list", {"path": "/"})
                        existing_files = {e["name"] for e in (listed.get("entries") or []) if not e.get("is_dir")}
                        if jar_name not in existing_files:
                            self.hub.publish(
                                srv["uuid"],
                                "log",
                                {
                                    "ts": utc_now(),
                                    "stream": "daemon",
                                    "text": f"[Rainy Clouds] {jar_name} not found — auto-downloading {mc_prof['loader']} {mc_prof['mc_version']}...",
                                },
                            )
                            jar_info = resolve_server_jar_url(mc_prof["loader"], mc_prof["mc_version"])
                            call_node(
                                srv,
                                "POST",
                                f"/api/servers/{srv['uuid']}/files/fetch_url",
                                {"url": jar_info["url"], "path": f"/{jar_name}"},
                                timeout=90.0,
                            )
                            if "eula.txt" not in existing_files:
                                call_node(
                                    srv,
                                    "POST",
                                    f"/api/servers/{srv['uuid']}/files/write",
                                    {"path": "/eula.txt", "content": "eula=true\n"},
                                )
                            self.hub.publish(
                                srv["uuid"],
                                "log",
                                {
                                    "ts": utc_now(),
                                    "stream": "daemon",
                                    "text": f"[Rainy Clouds] Installed {jar_info['detail']} and accepted eula.txt.",
                                },
                            )
                    except Exception as exc:
                        self.hub.publish(
                            srv["uuid"],
                            "log",
                            {
                                "ts": utc_now(),
                                "stream": "stderr",
                                "text": f"[Rainy Clouds] Auto-JAR install failed: {exc}",
                            },
                        )

            try:
                res = call_node(
                    srv,
                    "POST",
                    f"/api/servers/{srv['uuid']}/power",
                    {"action": action, "server": runtime_payload},
                )
            except NodeClientError as exc:
                return err(str(exc), exc.status_code)

            new_status = res.get("status") or (
                "starting" if action in ("start", "restart") else "stopping" if action == "stop" else "offline"
            )
            with self.db.write() as conn:
                conn.execute(
                    "UPDATE servers SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, utc_now(), srv["id"]),
                )
            self.hub.publish(srv["uuid"], "status", {"status": new_status})
            log_activity(
                self.db,
                f"server.power.{action}",
                user_id=user["id"],
                server_id=srv["id"],
                node_id=srv["node_id"],
                ip_address=client_ip,
            )
            return ok({"status": new_status, "node_response": res})

        if sub == "command" and method == "POST":
            if "console" not in perms:
                return err("Missing 'console' permission", 403)
            command = str(body.get("command") or "")
            if not command.strip():
                return err("Command cannot be empty", 400)
            try:
                res = call_node(
                    srv,
                    "POST",
                    f"/api/servers/{srv['uuid']}/command",
                    {"command": command},
                )
            except NodeClientError as exc:
                return err(str(exc), exc.status_code)
            self.hub.publish(
                srv["uuid"],
                "log",
                {"ts": utc_now(), "stream": "stdin", "text": f"> {command}"},
            )
            return ok({"sent": True, "node_response": res})

        if sub == "console" and len(parts) == 3 and parts[2] == "history" and method == "GET":
            return ok({"lines": self.hub.get_history(srv["uuid"]), "status": srv["status"]})

        if sub == "files":
            if "files" not in perms:
                return err("Missing 'files' permission", 403)
            if len(parts) == 2 and method == "GET":
                rel_path = query.get("path", ["/"])[0]
                try:
                    res = call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/files/list",
                        {"path": rel_path},
                    )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                return ok(res)

            if len(parts) == 3 and parts[2] == "content":
                if method == "GET":
                    rel_path = query.get("path", [""])[0]
                    try:
                        res = call_node(
                            srv,
                            "POST",
                            f"/api/servers/{srv['uuid']}/files/read",
                            {"path": rel_path},
                        )
                    except NodeClientError as exc:
                        return err(str(exc), exc.status_code)
                    return ok(res)
                if method == "PUT":
                    rel_path = str(body.get("path") or "")
                    content = str(body.get("content") or "")
                    try:
                        res = call_node(
                            srv,
                            "POST",
                            f"/api/servers/{srv['uuid']}/files/write",
                            {"path": rel_path, "content": content},
                        )
                    except NodeClientError as exc:
                        return err(str(exc), exc.status_code)
                    log_activity(
                        self.db,
                        "server.file.write",
                        user_id=user["id"],
                        server_id=srv["id"],
                        detail={"path": rel_path},
                        ip_address=client_ip,
                    )
                    return ok(res)

            if len(parts) == 3 and parts[2] == "action" and method == "POST":
                action = str(body.get("action") or "")
                try:
                    res = call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/files/action",
                        body,
                    )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                log_activity(
                    self.db,
                    f"server.file.{action}",
                    user_id=user["id"],
                    server_id=srv["id"],
                    detail={"path": body.get("path", "")},
                    ip_address=client_ip,
                )
                return ok(res)

            if len(parts) == 3 and parts[2] == "upload" and method == "POST":
                try:
                    res = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/files/upload_b64", body, timeout=25.0)
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                return ok(res)

            if len(parts) == 3 and parts[2] == "download" and method == "GET":
                rel_path = query.get("path", [""])[0]
                try:
                    res = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/files/download_b64", {"path": rel_path}, timeout=25.0)
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                return ok(res)

        if sub == "startup" and method == "PUT":
            if "startup" not in perms:
                return err("Missing 'startup' permission", 403)
            startup_cmd = str(body.get("startup_command") or srv["startup_command"]).strip()
            env_updates = body.get("env")
            if env_updates is not None and not isinstance(env_updates, dict):
                return err("'env' must be an object", 400)
            current_env = json.loads(srv.get("env_json") or "{}")
            if isinstance(env_updates, dict):
                for k, v in env_updates.items():
                    current_env[str(k)] = str(v)
            with self.db.write() as conn:
                conn.execute(
                    "UPDATE servers SET startup_command = ?, env_json = ?, updated_at = ? WHERE id = ?",
                    (startup_cmd, json.dumps(current_env), utc_now(), srv["id"]),
                )
            log_activity(
                self.db,
                "server.startup.update",
                user_id=user["id"],
                server_id=srv["id"],
                ip_address=client_ip,
            )
            updated_srv, _ = get_server_access(self.db, user, srv["id"])
            return ok({"server": _fetch_server_bundle(self.db, updated_srv, perms, is_admin=(user["role"] == "admin"))})

        if sub == "domains":
            if "domains" not in perms:
                return err("Missing 'domains' permission", 403)
            settings = _get_panel_settings(self.db)
            is_adm = user["role"] == "admin"
            mask_client = (settings.get("mask_node_ip", "1") == "1") and not is_adm
            public_host = _server_public_hostname(srv, settings)

            if len(parts) == 2 and method == "GET":
                with self.db.read() as conn:
                    doms = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT * FROM domains WHERE server_id = ? ORDER BY created_at DESC",
                            (srv["id"],),
                        ).fetchall()
                    ]
                    base_doms = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT * FROM base_domains WHERE enabled = 1 ORDER BY domain ASC"
                        ).fetchall()
                    ]
                if mask_client:
                    for b in base_doms:
                        b["target_ip"] = ""
                cfg_target = public_host if mask_client else srv["node_fqdn"]
                raw_fqdn = str(srv.get("node_fqdn") or "")
                for d in doms:
                    d["verified"] = bool(d["verified"])
                    d["ssl_enabled"] = bool(d["ssl_enabled"])
                    if mask_client and raw_fqdn and raw_fqdn in str(d.get("dns_detail") or ""):
                        d["dns_detail"] = str(d["dns_detail"]).replace(raw_fqdn, public_host)
                    d["configs"] = generate_domain_configs(d, cfg_target)
                return ok({"domains": doms, "base_domains": base_doms})

            if len(parts) == 2 and method == "POST":
                base_domain_id = body.get("base_domain_id")
                subdomain_label = str(body.get("subdomain") or "").strip().lower()
                custom_domain = str(body.get("domain_name") or "").strip().lower().rstrip(".")
                link_type = str(body.get("link_type") or "http_proxy")
                if link_type not in ("http_proxy", "srv", "cname", "a_record"):
                    return err("Invalid link_type", 400)

                with self.db.read() as conn:
                    primary_alloc = conn.execute(
                        "SELECT * FROM allocations WHERE server_id = ? ORDER BY id ASC LIMIT 1",
                        (srv["id"],),
                    ).fetchone()
                    default_port = primary_alloc["port"] if primary_alloc else 8080

                target_port = int(body.get("target_port") or default_port)
                is_base_sub = False
                resolved_base_id = None
                expected_host = srv["node_fqdn"]

                if base_domain_id:
                    if not re.match(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$", subdomain_label):
                        return err("Subdomain must be 1-32 lowercase alphanumeric/hyphen characters", 400)
                    with self.db.read() as conn:
                        bd = row_to_dict(
                            conn.execute(
                                "SELECT * FROM base_domains WHERE id = ? AND enabled = 1",
                                (int(base_domain_id),),
                            ).fetchone()
                        )
                    if not bd:
                        return err("Selected base domain not found or disabled", 404)
                    full_domain = f"{subdomain_label}.{bd['domain']}".lower()
                    is_base_sub = True
                    resolved_base_id = bd["id"]
                    if bd["target_ip"]:
                        expected_host = bd["target_ip"]
                else:
                    if not is_valid_domain(custom_domain):
                        return err("Enter a valid domain name (e.g. play.example.com)", 400)
                    full_domain = custom_domain

                verif_token = f"pterolite-verify={secrets.token_hex(12)}"
                dns_res = verify_domain_dns(full_domain, expected_host, verif_token, is_base_sub)
                now = utc_now()
                try:
                    with self.db.write() as conn:
                        cur = conn.execute(
                            """
                            INSERT INTO domains (
                                server_id, domain_name, base_domain_id, link_type, target_port,
                                verification_token, verified, dns_status, dns_detail, ssl_enabled,
                                last_checked_at, created_at
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                srv["id"],
                                full_domain,
                                resolved_base_id,
                                link_type,
                                target_port,
                                verif_token,
                                1 if dns_res["verified"] else 0,
                                dns_res["dns_status"],
                                dns_res["dns_detail"],
                                1 if body.get("ssl_enabled") else 0,
                                now,
                                now,
                            ),
                        )
                        dom = row_to_dict(
                            conn.execute("SELECT * FROM domains WHERE id = ?", (cur.lastrowid,)).fetchone()
                        )
                except sqlite3.IntegrityError:
                    return err(f"Domain '{full_domain}' is already linked to a server", 409)

                dom["verified"] = bool(dom["verified"])
                dom["ssl_enabled"] = bool(dom["ssl_enabled"])
                if mask_client and str(srv.get("node_fqdn") or "") in str(dom.get("dns_detail") or ""):
                    dom["dns_detail"] = str(dom["dns_detail"]).replace(srv["node_fqdn"], public_host)
                dom["configs"] = generate_domain_configs(dom, public_host if mask_client else srv["node_fqdn"])
                log_activity(
                    self.db,
                    "server.domain.link",
                    user_id=user["id"],
                    server_id=srv["id"],
                    detail={"domain": full_domain, "link_type": link_type},
                    ip_address=client_ip,
                )
                return ok({"domain": dom}, status=201)

            if len(parts) == 4 and parts[2].isdigit() and parts[3] == "verify" and method == "POST":
                dom_id = int(parts[2])
                with self.db.read() as conn:
                    dom = row_to_dict(
                        conn.execute(
                            "SELECT * FROM domains WHERE id = ? AND server_id = ?",
                            (dom_id, srv["id"]),
                        ).fetchone()
                    )
                if not dom:
                    return err("Domain not found", 404)
                dns_res = verify_domain_dns(
                    dom["domain_name"],
                    srv["node_fqdn"],
                    dom["verification_token"],
                    is_base_subdomain=bool(dom["base_domain_id"]),
                )
                now = utc_now()
                with self.db.write() as conn:
                    conn.execute(
                        """
                        UPDATE domains SET verified = ?, dns_status = ?, dns_detail = ?, last_checked_at = ?
                        WHERE id = ?
                        """,
                        (
                            1 if dns_res["verified"] else 0,
                            dns_res["dns_status"],
                            dns_res["dns_detail"],
                            now,
                            dom_id,
                        ),
                    )
                    updated = row_to_dict(conn.execute("SELECT * FROM domains WHERE id = ?", (dom_id,)).fetchone())
                updated["verified"] = bool(updated["verified"])
                if mask_client and str(srv.get("node_fqdn") or "") in str(updated.get("dns_detail") or ""):
                    updated["dns_detail"] = str(updated["dns_detail"]).replace(srv["node_fqdn"], public_host)
                if mask_client and str(srv.get("node_fqdn") or "") in str(dns_res.get("dns_detail") or ""):
                    dns_res["dns_detail"] = str(dns_res["dns_detail"]).replace(srv["node_fqdn"], public_host)
                    dns_res["resolved_ips"] = []
                updated["configs"] = generate_domain_configs(updated, public_host if mask_client else srv["node_fqdn"])
                return ok({"domain": updated, "dns": dns_res})

            if len(parts) == 3 and parts[2].isdigit() and method == "DELETE":
                dom_id = int(parts[2])
                with self.db.write() as conn:
                    cur = conn.execute(
                        "DELETE FROM domains WHERE id = ? AND server_id = ?",
                        (dom_id, srv["id"]),
                    )
                if cur.rowcount == 0:
                    return err("Domain not found", 404)
                log_activity(
                    self.db,
                    "server.domain.unlink",
                    user_id=user["id"],
                    server_id=srv["id"],
                    detail={"domain_id": dom_id},
                    ip_address=client_ip,
                )
                return ok({"deleted": True})

        if sub == "subusers":
            if "subusers" not in perms:
                return err("Only the server owner or admin can manage subusers", 403)
            if len(parts) == 2 and method == "GET":
                with self.db.read() as conn:
                    subs = [
                        dict(r)
                        for r in conn.execute(
                            """
                            SELECT su.id, su.user_id, su.permissions_json, su.created_at,
                                   u.username, u.email
                            FROM server_subusers su
                            JOIN users u ON u.id = su.user_id
                            WHERE su.server_id = ?
                            """,
                            (srv["id"],),
                        ).fetchall()
                    ]
                for s in subs:
                    s["permissions"] = json.loads(s.pop("permissions_json") or "[]")
                return ok({"subusers": subs})
            if len(parts) == 2 and method == "POST":
                ident = str(body.get("identifier") or "").strip()
                req_perms = body.get("permissions") or ["console", "power", "files"]
                with self.db.read() as conn:
                    target = row_to_dict(
                        conn.execute(
                            "SELECT id, username, email FROM users WHERE username = ? OR email = ?",
                            (ident, ident),
                        ).fetchone()
                    )
                if not target:
                    return err("User not found", 404)
                if target["id"] == srv["owner_id"]:
                    return err("Server owner already has full access", 400)
                try:
                    with self.db.write() as conn:
                        conn.execute(
                            """
                            INSERT INTO server_subusers (server_id, user_id, permissions_json, created_at)
                            VALUES (?, ?, ?, ?)
                            """,
                            (srv["id"], target["id"], json.dumps(req_perms), utc_now()),
                        )
                except sqlite3.IntegrityError:
                    return err("User is already a subuser on this server", 409)
                return ok({"added": True}, status=201)
            if len(parts) == 3 and parts[2].isdigit() and method == "DELETE":
                with self.db.write() as conn:
                    cur = conn.execute(
                        "DELETE FROM server_subusers WHERE id = ? AND server_id = ?",
                        (int(parts[2]), srv["id"]),
                    )
                if cur.rowcount == 0:
                    return err("Subuser not found", 404)
                return ok({"deleted": True})

        if sub == "activity" and method == "GET":
            with self.db.read() as conn:
                logs = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT a.*, u.username
                        FROM activity_logs a
                        LEFT JOIN users u ON u.id = a.user_id
                        WHERE a.server_id = ?
                        ORDER BY a.created_at DESC LIMIT 50
                        """,
                        (srv["id"],),
                    ).fetchall()
                ]
            return ok({"activity": logs})

        if sub == "schedules":
            if "startup" not in perms and "power" not in perms:
                return err("Missing schedule permissions", 403)
            if len(parts) == 2 and method == "GET":
                with self.db.read() as conn:
                    items = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT * FROM schedules WHERE server_id = ? ORDER BY id DESC",
                            (srv["id"],),
                        ).fetchall()
                    ]
                for it in items:
                    it["enabled"] = bool(it["enabled"])
                return ok({"schedules": items})

            if len(parts) == 2 and method == "POST":
                name = str(body.get("name") or "").strip()
                action = str(body.get("action") or "restart").lower()
                payload = str(body.get("payload") or "").strip()
                interval_minutes = max(1, min(43200, int(body.get("interval_minutes") or 60)))
                if not name:
                    return err("Schedule name is required", 400)
                if action not in ("start", "stop", "restart", "command"):
                    return err("Invalid action (start, stop, restart, command)", 400)
                if action == "command" and not payload:
                    return err("Command payload is required for command schedules", 400)
                now = utc_now()
                with self.db.write() as conn:
                    cur = conn.execute(
                        """
                        INSERT INTO schedules (server_id, name, action, payload, interval_minutes, enabled, next_run_at, created_at)
                        VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                        """,
                        (srv["id"], name, action, payload, interval_minutes, now + interval_minutes * 60, now),
                    )
                    sched = row_to_dict(conn.execute("SELECT * FROM schedules WHERE id = ?", (cur.lastrowid,)).fetchone())
                sched["enabled"] = bool(sched["enabled"])
                log_activity(self.db, "server.schedule.create", user_id=user["id"], server_id=srv["id"], detail={"name": name}, ip_address=client_ip)
                return ok({"schedule": sched}, status=201)

            if len(parts) >= 3 and parts[2].isdigit():
                sched_id = int(parts[2])
                if len(parts) == 3 and method == "PUT":
                    enabled = 1 if body.get("enabled", True) else 0
                    with self.db.write() as conn:
                        cur = conn.execute(
                            "UPDATE schedules SET enabled = ? WHERE id = ? AND server_id = ?",
                            (enabled, sched_id, srv["id"]),
                        )
                        if cur.rowcount == 0:
                            return err("Schedule not found", 404)
                        sched = row_to_dict(conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone())
                    sched["enabled"] = bool(sched["enabled"])
                    return ok({"schedule": sched})

                if len(parts) == 4 and parts[3] == "run" and method == "POST":
                    with self.db.read() as conn:
                        sched = row_to_dict(
                            conn.execute(
                                "SELECT * FROM schedules WHERE id = ? AND server_id = ?",
                                (sched_id, srv["id"]),
                            ).fetchone()
                        )
                    if not sched:
                        return err("Schedule not found", 404)
                    try:
                        run_schedule_task(self.db, self.hub, srv, sched)
                    except NodeClientError as exc:
                        return err(str(exc), exc.status_code)
                    log_activity(self.db, "server.schedule.run", user_id=user["id"], server_id=srv["id"], detail={"name": sched["name"]}, ip_address=client_ip)
                    return ok({"executed": True})

                if len(parts) == 3 and method == "DELETE":
                    with self.db.write() as conn:
                        cur = conn.execute(
                            "DELETE FROM schedules WHERE id = ? AND server_id = ?",
                            (sched_id, srv["id"]),
                        )
                    if cur.rowcount == 0:
                        return err("Schedule not found", 404)
                    return ok({"deleted": True})

        if sub == "backups":
            if "files" not in perms:
                return err("Missing 'files' permission for backups", 403)
            if len(parts) == 2 and method == "GET":
                with self.db.read() as conn:
                    items = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT * FROM backups WHERE server_id = ? ORDER BY created_at DESC",
                            (srv["id"],),
                        ).fetchall()
                    ]
                return ok({"backups": items})

            if len(parts) == 2 and method == "POST":
                name = str(body.get("name") or f"Backup {utc_now()}").strip()[:80]
                b_uuid = str(uuid.uuid4())
                try:
                    res = call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/backups/create",
                        {"backup_uuid": b_uuid},
                        timeout=30.0,
                    )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                now = utc_now()
                with self.db.write() as conn:
                    cur = conn.execute(
                        """
                        INSERT INTO backups (server_id, uuid, name, size_bytes, status, created_at)
                        VALUES (?, ?, ?, ?, 'completed', ?)
                        """,
                        (srv["id"], b_uuid, name, int(res.get("size_bytes") or 0), now),
                    )
                    bkp = row_to_dict(conn.execute("SELECT * FROM backups WHERE id = ?", (cur.lastrowid,)).fetchone())
                log_activity(self.db, "server.backup.create", user_id=user["id"], server_id=srv["id"], detail={"name": name}, ip_address=client_ip)
                return ok({"backup": bkp}, status=201)

            if len(parts) == 4 and parts[2].isdigit() and parts[3] == "restore" and method == "POST":
                bid = int(parts[2])
                with self.db.read() as conn:
                    bkp = row_to_dict(
                        conn.execute(
                            "SELECT * FROM backups WHERE id = ? AND server_id = ?",
                            (bid, srv["id"]),
                        ).fetchone()
                    )
                if not bkp:
                    return err("Backup not found", 404)
                try:
                    call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/backups/restore",
                        {"backup_uuid": bkp["uuid"]},
                        timeout=30.0,
                    )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                with self.db.write() as conn:
                    conn.execute("UPDATE servers SET status = 'offline', updated_at = ? WHERE id = ?", (utc_now(), srv["id"]))
                self.hub.publish(srv["uuid"], "status", {"status": "offline"})
                log_activity(self.db, "server.backup.restore", user_id=user["id"], server_id=srv["id"], detail={"name": bkp["name"]}, ip_address=client_ip)
                return ok({"restored": True})

            if len(parts) == 3 and parts[2].isdigit() and method == "DELETE":
                bid = int(parts[2])
                with self.db.read() as conn:
                    bkp = row_to_dict(
                        conn.execute(
                            "SELECT * FROM backups WHERE id = ? AND server_id = ?",
                            (bid, srv["id"]),
                        ).fetchone()
                    )
                if not bkp:
                    return err("Backup not found", 404)
                if bkp.get("locked"):
                    return err("Backup is locked. Unlock it before deleting.", 409)
                try:
                    call_node(srv, "POST", f"/api/servers/{srv['uuid']}/backups/delete", {"backup_uuid": bkp["uuid"]})
                except NodeClientError:
                    pass
                with self.db.write() as conn:
                    conn.execute("DELETE FROM backups WHERE id = ?", (bid,))
                return ok({"deleted": True})

            if len(parts) == 4 and parts[2].isdigit() and parts[3] == "lock" and method == "POST":
                bid = int(parts[2])
                locked = 1 if body.get("locked", True) else 0
                with self.db.write() as conn:
                    cur = conn.execute(
                        "UPDATE backups SET locked = ? WHERE id = ? AND server_id = ?",
                        (locked, bid, srv["id"]),
                    )
                if cur.rowcount == 0:
                    return err("Backup not found", 404)
                return ok({"locked": bool(locked)})

            if len(parts) == 4 and parts[2].isdigit() and parts[3] == "download" and method == "GET":
                bid = int(parts[2])
                with self.db.read() as conn:
                    bkp = row_to_dict(
                        conn.execute("SELECT * FROM backups WHERE id = ? AND server_id = ?", (bid, srv["id"])).fetchone()
                    )
                if not bkp:
                    return err("Backup not found", 404)
                try:
                    res = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/backups/download", {"backup_uuid": bkp["uuid"]}, timeout=30.0)
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                return ok({"name": bkp["name"], "content_b64": res.get("content_b64", "")})

        if sub == "databases":
            if "databases" not in perms and "files" not in perms:
                return err("Missing 'databases' permission", 403)
            if len(parts) == 2 and method == "GET":
                with self.db.read() as conn:
                    dbs = [
                        dict(r)
                        for r in conn.execute(
                            "SELECT * FROM server_databases WHERE server_id = ? ORDER BY id DESC",
                            (srv["id"],),
                        ).fetchall()
                    ]
                return ok({"databases": dbs})

            if len(parts) == 2 and method == "POST":
                db_name = str(body.get("name") or "").strip()
                if not re.match(r"^[a-zA-Z0-9_-]{2,40}$", db_name):
                    return err("Database name must be 2-40 chars (alphanumeric, _, -)", 400)
                try:
                    res = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/databases/create", {"name": db_name})
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                try:
                    with self.db.write() as conn:
                        cur = conn.execute(
                            "INSERT INTO server_databases (server_id, name, db_type, created_at) VALUES (?, ?, 'sqlite', ?)",
                            (srv["id"], db_name, utc_now()),
                        )
                        row = row_to_dict(conn.execute("SELECT * FROM server_databases WHERE id = ?", (cur.lastrowid,)).fetchone())
                except sqlite3.IntegrityError:
                    return err("Database with this name already exists on server", 409)
                log_activity(self.db, "server.database.create", user_id=user["id"], server_id=srv["id"], detail={"name": db_name}, ip_address=client_ip)
                return ok({"database": row, "node": res}, status=201)

            if len(parts) >= 3 and parts[2].isdigit():
                did = int(parts[2])
                with self.db.read() as conn:
                    sdb = row_to_dict(
                        conn.execute("SELECT * FROM server_databases WHERE id = ? AND server_id = ?", (did, srv["id"])).fetchone()
                    )
                if not sdb:
                    return err("Database not found", 404)
                if len(parts) == 3 and method == "DELETE":
                    try:
                        call_node(srv, "POST", f"/api/servers/{srv['uuid']}/databases/delete", {"name": sdb["name"]})
                    except NodeClientError:
                        pass
                    with self.db.write() as conn:
                        conn.execute("DELETE FROM server_databases WHERE id = ?", (did,))
                    return ok({"deleted": True})
                if len(parts) == 4 and parts[3] == "inspect" and method == "POST":
                    try:
                        res = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/databases/inspect", {"name": sdb["name"]})
                    except NodeClientError as exc:
                        return err(str(exc), exc.status_code)
                    return ok(res)
                if len(parts) == 4 and parts[3] == "query" and method == "POST":
                    try:
                        res = call_node(
                            srv,
                            "POST",
                            f"/api/servers/{srv['uuid']}/databases/query",
                            {"name": sdb["name"], "sql": str(body.get("sql") or "")},
                        )
                    except NodeClientError as exc:
                        return err(str(exc), exc.status_code)
                    return ok(res)

        if sub == "settings" and method == "PUT":
            if "settings" not in perms and "startup" not in perms:
                return err("Missing 'settings' permission", 403)
            new_name = str(body.get("name") or srv["name"]).strip()
            new_desc = str(body.get("description") if "description" in body else srv["description"]).strip()
            if not new_name:
                return err("Server name cannot be empty", 400)

            settings = _get_panel_settings(self.db)
            pub_domain = (settings.get("public_domain") or "").strip().lower().rstrip(".")
            new_sub = srv.get("subdomain") or ""
            if "subdomain" in body:
                raw_sub = str(body.get("subdomain") or "").strip().lower().rstrip(".")
                if pub_domain and raw_sub.endswith(f".{pub_domain}"):
                    raw_sub = raw_sub[: -(len(pub_domain) + 1)].strip(".")
                if not raw_sub or not SUBDOMAIN_LABEL_RE.match(raw_sub):
                    return err("Subdomain must be 1-32 lowercase letters, numbers, or hyphens", 400)
                new_sub = raw_sub

            new_ext_port = int(srv.get("external_port") or 0)
            if "external_port" in body:
                raw_ep = str(body.get("external_port") or "").strip()
                if not raw_ep or raw_ep == "0":
                    new_ext_port = 0
                else:
                    try:
                        new_ext_port = int(raw_ep)
                    except ValueError:
                        return err("external_port must be a number between 1 and 65535", 400)
                    if new_ext_port < 1 or new_ext_port > 65535:
                        return err("external_port must be between 1 and 65535", 400)

            new_custom_addr = str(body.get("custom_address") if "custom_address" in body else (srv.get("custom_address") or "")).strip()

            try:
                with self.db.write() as conn:
                    if new_sub:
                        dup = conn.execute(
                            "SELECT id FROM servers WHERE LOWER(subdomain) = LOWER(?) AND id != ?",
                            (new_sub, srv["id"]),
                        ).fetchone()
                        if dup:
                            return err(f"Address '{new_sub}.{pub_domain or 'domain'}' is already taken", 409)
                    conn.execute(
                        "UPDATE servers SET name = ?, description = ?, subdomain = ?, external_port = ?, custom_address = ?, updated_at = ? WHERE id = ?",
                        (new_name, new_desc, new_sub, new_ext_port, new_custom_addr, utc_now(), srv["id"]),
                    )
            except sqlite3.IntegrityError:
                return err("That subdomain is already in use", 409)

            dns_sync = _sync_server_dns(self.db, srv["id"])
            log_activity(
                self.db,
                "server.settings.update",
                user_id=user["id"],
                server_id=srv["id"],
                detail={"name": new_name, "subdomain": new_sub},
                ip_address=client_ip,
            )
            updated_srv, _ = get_server_access(self.db, user, srv["id"])
            return ok(
                {
                    "server": _fetch_server_bundle(self.db, updated_srv, perms, is_admin=(user["role"] == "admin")),
                    "dns_sync": dns_sync,
                }
            )

        if sub == "modrinth":
            if "files" not in perms:
                return err("Missing 'files' permission", 403)
            profile = detect_server_mc_profile(srv)
            op = parts[2] if len(parts) >= 3 else ""

            if op == "profile" and method == "GET":
                installed: list[dict[str, Any]] = []
                try:
                    listed = call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/files/list",
                        {"path": profile["target_dir"]},
                    )
                    installed = [
                        e for e in (listed.get("entries") or [])
                        if not e.get("is_dir") and str(e.get("name", "")).endswith(".jar")
                    ]
                except NodeClientError:
                    installed = []
                return ok(
                    {
                        "profile": profile,
                        "mc_versions": list_mc_versions(),
                        "installed": installed,
                    }
                )

            if op == "search" and method == "GET":
                q = query.get("q", [""])[0]
                loader = query.get("loader", [profile["loader"]])[0]
                mc_ver = query.get("version", [profile["mc_version"]])[0]
                limit = int(query.get("limit", ["18"])[0])
                offset = int(query.get("offset", ["0"])[0])
                try:
                    res = search_compatible_projects(q, loader, mc_ver, limit=limit, offset=offset)
                except Exception as exc:
                    return err(str(exc), 502)
                return ok(res)

            if op == "install" and method == "POST":
                project_id = str(body.get("project_id") or "").strip()
                if not project_id:
                    return err("project_id is required", 400)
                loader = str(body.get("loader") or profile["loader"]).strip().lower()
                mc_ver = str(body.get("mc_version") or profile["mc_version"]).strip()
                target_dir = "/mods" if loader == "fabric" else "/plugins"
                try:
                    ver_info = resolve_compatible_version(project_id, loader, mc_ver)
                except Exception as exc:
                    return err(str(exc), 404)
                dest_path = f"{target_dir}/{ver_info['filename']}"
                try:
                    dl_res = call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/files/fetch_url",
                        {"url": ver_info["url"], "path": dest_path},
                        timeout=65.0,
                    )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                log_activity(
                    self.db,
                    "server.modrinth.install",
                    user_id=user["id"],
                    server_id=srv["id"],
                    detail={"project_id": project_id, "file": dest_path, "loader": loader, "mc_version": mc_ver},
                    ip_address=client_ip,
                )
                return ok({"installed": ver_info, "path": dest_path, "node": dl_res})

            if op == "install-server" and method == "POST":
                loader = str(body.get("loader") or profile["loader"]).strip().lower()
                mc_ver = str(body.get("mc_version") or profile["mc_version"]).strip() or "26.3"
                accept_eula = bool(body.get("accept_eula", True))
                try:
                    jar_info = resolve_server_jar_url(loader, mc_ver)
                except Exception as exc:
                    return err(str(exc), 400)
                dest_path = f"/{jar_info['filename']}"
                try:
                    dl_res = call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/files/fetch_url",
                        {"url": jar_info["url"], "path": dest_path},
                        timeout=90.0,
                    )
                    if accept_eula:
                        call_node(
                            srv,
                            "POST",
                            f"/api/servers/{srv['uuid']}/files/write",
                            {"path": "/eula.txt", "content": "eula=true\n"},
                        )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                # Keep server env in sync with chosen loader/version/jar
                cur_env = json.loads(srv.get("env_json") or "{}")
                cur_env["SERVER_LOADER"] = loader
                cur_env["MINECRAFT_VERSION"] = mc_ver
                cur_env["SERVER_JARFILE"] = jar_info["filename"]
                with self.db.write() as conn:
                    conn.execute(
                        "UPDATE servers SET env_json = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(cur_env), utc_now(), srv["id"]),
                    )
                log_activity(
                    self.db,
                    "server.mc.install_jar",
                    user_id=user["id"],
                    server_id=srv["id"],
                    detail={"loader": loader, "mc_version": mc_ver, "detail": jar_info["detail"]},
                    ip_address=client_ip,
                )
                return ok({"jar": jar_info, "node": dl_res})

        if sub == "properties":
            if "files" not in perms and "startup" not in perms and "settings" not in perms:
                return err("Missing permission to manage server.properties", 403)
            with self.db.read() as conn:
                primary_alloc = conn.execute(
                    "SELECT port FROM allocations WHERE server_id = ? ORDER BY id ASC LIMIT 1",
                    (srv["id"],),
                ).fetchone()
            assigned_port = int(primary_alloc["port"]) if primary_alloc else 25565
            defaults = {
                "online-mode": "true",
                "enforce-secure-profile": "true",
                "motd": f"{srv['name']} — Hosted on Rainy Clouds",
                "max-players": "20",
                "difficulty": "easy",
                "gamemode": "survival",
                "force-gamemode": "false",
                "hardcore": "false",
                "pvp": "true",
                "white-list": "false",
                "enforce-whitelist": "false",
                "enable-command-block": "false",
                "allow-flight": "false",
                "allow-nether": "true",
                "spawn-monsters": "true",
                "spawn-animals": "true",
                "spawn-npcs": "true",
                "spawn-protection": "16",
                "view-distance": "10",
                "simulation-distance": "10",
                "level-name": "world",
                "level-seed": "",
                "level-type": "minecraft:normal",
                "resource-pack": "",
                "server-ip": "",
                "server-port": str(assigned_port),
            }

            def _parse_props(text: str) -> dict[str, str]:
                parsed = dict(defaults)
                for raw_line in (text or "").splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if k:
                        parsed[k] = v.strip()
                parsed["server-port"] = str(assigned_port)
                parsed["server-ip"] = ""
                return parsed

            def _render_props(existing_text: str, updates: dict[str, str]) -> str:
                clean_updates = {str(k).strip(): str(v).replace("\r", "").replace("\n", "") for k, v in updates.items() if str(k).strip()}
                clean_updates["server-port"] = str(assigned_port)
                clean_updates["server-ip"] = ""
                out_lines: list[str] = []
                seen: set[str] = set()
                has_header = False
                for raw_line in (existing_text or "").splitlines():
                    stripped = raw_line.strip()
                    if stripped.startswith("#Minecraft server properties"):
                        has_header = True
                    if not stripped or stripped.startswith("#") or "=" not in stripped:
                        out_lines.append(raw_line.rstrip("\r"))
                        continue
                    k, _ = stripped.split("=", 1)
                    k = k.strip()
                    if not k or k in seen:
                        continue
                    seen.add(k)
                    val = clean_updates[k] if k in clean_updates else stripped.split("=", 1)[1].strip()
                    out_lines.append(f"{k}={val}")
                if not has_header and not out_lines:
                    out_lines.append("#Minecraft server properties")
                for k, v in clean_updates.items():
                    if k not in seen:
                        out_lines.append(f"{k}={v}")
                        seen.add(k)
                return "\n".join(out_lines) + "\n"

            if len(parts) == 2 and method == "GET":
                existing_raw = ""
                exists = False
                try:
                    rf = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/files/read", {"path": "/server.properties"})
                    existing_raw = rf.get("content", "")
                    exists = True
                except NodeClientError as exc:
                    if exc.status_code != 404 and "does not exist" not in str(exc).lower() and "no such file" not in str(exc).lower():
                        # File simply missing yet -> return defaults cleanly if file not found, else error if node offline
                        if exc.status_code in (502, 503, 504):
                            return err(str(exc), exc.status_code)
                props = _parse_props(existing_raw)
                return ok(
                    {
                        "exists": exists,
                        "properties": props,
                        "raw": existing_raw or _render_props("", props),
                        "server_status": srv["status"],
                        "assigned_port": assigned_port,
                    }
                )

            if len(parts) == 2 and method == "PUT":
                existing_raw = ""
                try:
                    rf = call_node(srv, "POST", f"/api/servers/{srv['uuid']}/files/read", {"path": "/server.properties"})
                    existing_raw = rf.get("content", "")
                except NodeClientError as exc:
                    if exc.status_code in (502, 503, 504):
                        return err(str(exc), exc.status_code)

                if isinstance(body.get("raw_text"), str) and "properties" not in body:
                    incoming = _parse_props(body["raw_text"])
                    new_content = _render_props(body["raw_text"], incoming)
                else:
                    incoming_map = body.get("properties") or {}
                    if not isinstance(incoming_map, dict):
                        return err("properties must be an object", 400)
                    merged = _parse_props(existing_raw)
                    for k, v in incoming_map.items():
                        ks = str(k).strip()
                        if ks:
                            merged[ks] = str(v).strip()
                    new_content = _render_props(existing_raw, merged)

                try:
                    call_node(
                        srv,
                        "POST",
                        f"/api/servers/{srv['uuid']}/files/write",
                        {"path": "/server.properties", "content": new_content},
                    )
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)

                restarted = False
                if body.get("restart") and "power" in perms:
                    try:
                        runtime_payload = _build_node_runtime_payload(self.db, srv)
                        res_pw = call_node(
                            srv,
                            "POST",
                            f"/api/servers/{srv['uuid']}/power",
                            {"action": "restart", "server": runtime_payload},
                            timeout=15.0,
                        )
                        restarted = True
                        new_status = res_pw.get("status") or "starting"
                        with self.db.write() as conn:
                            conn.execute(
                                "UPDATE servers SET status = ?, updated_at = ? WHERE id = ?",
                                (new_status, utc_now(), srv["id"]),
                            )
                        self.hub.publish(srv["uuid"], "status", {"status": new_status})
                    except NodeClientError:
                        pass

                log_activity(
                    self.db,
                    "server.properties.update",
                    user_id=user["id"],
                    server_id=srv["id"],
                    detail={"restarted": restarted},
                    ip_address=client_ip,
                )
                return ok(
                    {
                        "properties": _parse_props(new_content),
                        "raw": new_content,
                        "restarted": restarted,
                        "needs_restart": (srv["status"] == "running") and not restarted,
                    }
                )

        if sub == "java":
            if len(parts) == 2 and method == "GET":
                try:
                    res = call_node(srv, "GET", "/api/java/status", timeout=6.0)
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                return ok(res)
            if len(parts) == 3 and parts[2] == "install" and method == "POST":
                if "startup" not in perms and "admin" not in perms:
                    return err("Missing permissions to install Java on node", 403)
                try:
                    res = call_node(srv, "POST", "/api/java/install", {}, timeout=185.0)
                except NodeClientError as exc:
                    return err(str(exc), exc.status_code)
                return ok(res)

        if sub == "wipe" and method == "POST":
            if "files" not in perms or "power" not in perms:
                return err("Missing permissions to wipe server volume", 403)
            try:
                call_node(srv, "POST", f"/api/servers/{srv['uuid']}/wipe", {})
            except NodeClientError as exc:
                return err(str(exc), exc.status_code)
            with self.db.write() as conn:
                conn.execute("UPDATE servers SET status = 'offline', updated_at = ? WHERE id = ?", (utc_now(), srv["id"]))
            self.hub.publish(srv["uuid"], "status", {"status": "offline"})
            log_activity(self.db, "server.wipe", user_id=user["id"], server_id=srv["id"], ip_address=client_ip)
            return ok({"wiped": True})

        return err("Not found", 404)

    # ------------------------------------------------------------------
    # Admin Panel Routes
    # ------------------------------------------------------------------
    def _handle_admin(
        self,
        method: str,
        parts: list[str],
        query: dict[str, list[str]],
        user: dict[str, Any],
        body: dict[str, Any],
        client_ip: str,
        base_url: str,
    ) -> ApiResponse:
        resource = parts[0] if parts else ""

        if resource == "overview" and method == "GET":
            with self.db.read() as conn:
                users_total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                admins_total = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
                nodes_rows = [dict(r) for r in conn.execute("SELECT * FROM nodes").fetchall()]
                servers_rows = [dict(r) for r in conn.execute("SELECT * FROM servers").fetchall()]
                domains_total = conn.execute("SELECT COUNT(*) FROM domains").fetchone()[0]
                allocs_total = conn.execute("SELECT COUNT(*) FROM allocations").fetchone()[0]
                allocs_used = conn.execute("SELECT COUNT(*) FROM allocations WHERE server_id IS NOT NULL").fetchone()[0]
                recent = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT a.*, u.username FROM activity_logs a
                        LEFT JOIN users u ON u.id = a.user_id
                        ORDER BY a.created_at DESC LIMIT 15
                        """
                    ).fetchall()
                ]
            panel_ident = get_process_identity()
            root_nodes = []
            for n in nodes_rows:
                try:
                    tel = json.loads(n.get("telemetry_json") or "{}")
                except Exception:
                    tel = {}
                if tel.get("is_root"):
                    root_nodes.append(n["name"])
            return ok(
                {
                    "stats": {
                        "users": users_total,
                        "admins": admins_total,
                        "clients": users_total - admins_total,
                        "nodes_total": len(nodes_rows),
                        "nodes_online": sum(1 for n in nodes_rows if n["status"] == "online"),
                        "servers_total": len(servers_rows),
                        "servers_running": sum(1 for s in servers_rows if s["status"] == "running"),
                        "domains_total": domains_total,
                        "allocations_used": allocs_used,
                        "allocations_total": allocs_total,
                        "total_memory_mb": sum(n["memory_mb"] for n in nodes_rows),
                        "allocated_memory_mb": sum(s["memory_mb"] for s in servers_rows),
                        "total_disk_mb": sum(n["disk_mb"] for n in nodes_rows),
                        "allocated_disk_mb": sum(s["disk_mb"] for s in servers_rows),
                    },
                    "security": {
                        "panel_is_root": bool(panel_ident.get("is_root")),
                        "panel_user": panel_ident.get("username"),
                        "nodes_running_as_root": root_nodes,
                    },
                    "recent_activity": recent,
                }
            )

        # ---- Users ----
        if resource == "users":
            if len(parts) == 1 and method == "GET":
                with self.db.read() as conn:
                    rows = conn.execute(
                        """
                        SELECT u.id, u.username, u.email, u.role, u.suspended, u.totp_enabled, u.created_at,
                               (SELECT COUNT(*) FROM servers s WHERE s.owner_id = u.id) AS server_count
                        FROM users u ORDER BY u.id DESC
                        """
                    ).fetchall()
                users = []
                for r in rows:
                    d = dict(r)
                    d["suspended"] = bool(d["suspended"])
                    d["totp_enabled"] = bool(d["totp_enabled"])
                    users.append(d)
                return ok({"users": users})

            if len(parts) == 1 and method == "POST":
                username = str(body.get("username") or "").strip()
                email = str(body.get("email") or "").strip().lower()
                password = str(body.get("password") or "")
                role = str(body.get("role") or "client")
                if role not in ("admin", "client"):
                    return err("Role must be 'admin' or 'client'", 400)
                if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
                    return err("Invalid username", 400)
                if "@" not in email:
                    return err("Valid email required", 400)
                if len(password) < 6:
                    return err("Password must be at least 6 characters", 400)
                now = utc_now()
                try:
                    with self.db.write() as conn:
                        cur = conn.execute(
                            """
                            INSERT INTO users (username, email, password_hash, role, suspended, created_at, updated_at)
                            VALUES (?, ?, ?, ?, 0, ?, ?)
                            """,
                            (username, email, hash_password(password), role, now, now),
                        )
                        created = row_to_dict(
                            conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
                        )
                except sqlite3.IntegrityError:
                    return err("Username or email already exists", 409)
                log_activity(
                    self.db,
                    "admin.user.create",
                    user_id=user["id"],
                    detail={"created_user": username, "role": role},
                    ip_address=client_ip,
                )
                return ok({"user": _sanitize_user(created)}, status=201)

            if len(parts) == 2 and parts[1].isdigit():
                uid = int(parts[1])
                if method == "PUT":
                    with self.db.read() as conn:
                        target = row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
                    if not target:
                        return err("User not found", 404)
                    new_role = str(body.get("role") or target["role"])
                    if new_role not in ("admin", "client"):
                        return err("Invalid role", 400)
                    if uid == user["id"] and new_role != "admin":
                        return err("Cannot demote your own admin account", 400)
                    suspended = 1 if body.get("suspended", target["suspended"]) else 0
                    if uid == user["id"] and suspended:
                        return err("Cannot suspend yourself", 400)
                    username = str(body.get("username") or target["username"]).strip()
                    email = str(body.get("email") or target["email"]).strip().lower()
                    new_pw = str(body.get("password") or "")
                    pw_hash = hash_password(new_pw) if new_pw else target["password_hash"]
                    try:
                        with self.db.write() as conn:
                            conn.execute(
                                """
                                UPDATE users SET username = ?, email = ?, role = ?, suspended = ?,
                                                 password_hash = ?, updated_at = ?
                                WHERE id = ?
                                """,
                                (username, email, new_role, suspended, pw_hash, utc_now(), uid),
                            )
                            updated = row_to_dict(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
                    except sqlite3.IntegrityError:
                        return err("Username or email conflict", 409)
                    log_activity(
                        self.db,
                        "admin.user.update",
                        user_id=user["id"],
                        detail={"target_id": uid, "role": new_role, "suspended": bool(suspended)},
                        ip_address=client_ip,
                    )
                    return ok({"user": _sanitize_user(updated)})

                if method == "DELETE":
                    if uid == user["id"]:
                        return err("Cannot delete your own account", 400)
                    with self.db.write() as conn:
                        cur = conn.execute("DELETE FROM users WHERE id = ?", (uid,))
                    if cur.rowcount == 0:
                        return err("User not found", 404)
                    log_activity(
                        self.db,
                        "admin.user.delete",
                        user_id=user["id"],
                        detail={"deleted_user_id": uid},
                        ip_address=client_ip,
                    )
                    return ok({"deleted": True})

            if len(parts) == 3 and parts[1].isdigit() and parts[2] == "disable-2fa" and method == "POST":
                uid = int(parts[1])
                with self.db.write() as conn:
                    cur = conn.execute(
                        "UPDATE users SET totp_enabled = 0, totp_secret = '', updated_at = ? WHERE id = ?",
                        (utc_now(), uid),
                    )
                if cur.rowcount == 0:
                    return err("User not found", 404)
                return ok({"totp_enabled": False})

        # ---- Nodes & Node Linking ----
        if resource == "nodes":
            if len(parts) == 1 and method == "GET":
                with self.db.read() as conn:
                    rows = conn.execute("SELECT * FROM nodes ORDER BY id ASC").fetchall()
                    alloc_counts = {
                        r["node_id"]: (r["total"], r["used"])
                        for r in conn.execute(
                            """
                            SELECT node_id, COUNT(*) AS total,
                                   SUM(CASE WHEN server_id IS NOT NULL THEN 1 ELSE 0 END) AS used
                            FROM allocations GROUP BY node_id
                            """
                        ).fetchall()
                    }
                    srv_counts = {
                        r["node_id"]: r["cnt"]
                        for r in conn.execute(
                            "SELECT node_id, COUNT(*) AS cnt FROM servers GROUP BY node_id"
                        ).fetchall()
                    }
                nodes = []
                for r in rows:
                    n = _sanitize_node(dict(r))
                    tot, used = alloc_counts.get(n["id"], (0, 0))
                    n["allocations_total"] = tot
                    n["allocations_used"] = used or 0
                    n["servers_count"] = srv_counts.get(n["id"], 0)
                    nodes.append(n)
                return ok({"nodes": nodes})

            if len(parts) == 1 and method == "POST":
                name = str(body.get("name") or "").strip()
                fqdn = str(body.get("fqdn") or "").strip()
                if not name or not fqdn:
                    return err("Node name and FQDN/IP are required", 400)
                scheme = str(body.get("scheme") or "http")
                if scheme not in ("http", "https"):
                    return err("Scheme must be http or https", 400)
                daemon_port = int(body.get("daemon_port") or 8085)
                memory_mb = int(body.get("memory_mb") or 8192)
                disk_mb = int(body.get("disk_mb") or 51200)
                cpu_cores = int(body.get("cpu_cores") or 4)
                desc = str(body.get("description") or "").strip()

                node_uuid = str(uuid.uuid4())
                token_id = secrets.token_hex(8)
                token_secret = secrets.token_urlsafe(32)
                now = utc_now()
                try:
                    with self.db.write() as conn:
                        cur = conn.execute(
                            """
                            INSERT INTO nodes (
                                uuid, name, description, fqdn, scheme, daemon_port,
                                memory_mb, disk_mb, cpu_cores, token_id, token_secret,
                                status, created_at
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                            """,
                            (
                                node_uuid, name, desc, fqdn, scheme, daemon_port,
                                memory_mb, disk_mb, cpu_cores, token_id, token_secret, now,
                            ),
                        )
                        node_row = row_to_dict(
                            conn.execute("SELECT * FROM nodes WHERE id = ?", (cur.lastrowid,)).fetchone()
                        )
                except sqlite3.IntegrityError:
                    return err("A node with that name already exists", 409)

                log_activity(
                    self.db,
                    "admin.node.create",
                    user_id=user["id"],
                    node_id=node_row["id"],
                    detail={"name": name, "fqdn": fqdn},
                    ip_address=client_ip,
                )
                return ok(
                    {
                        "node": _sanitize_node(node_row, include_secret=True),
                        "link": self._build_node_link_bundle(node_row, base_url),
                    },
                    status=201,
                )

            if len(parts) >= 2 and parts[1].isdigit():
                nid = int(parts[1])
                with self.db.read() as conn:
                    node_row = row_to_dict(conn.execute("SELECT * FROM nodes WHERE id = ?", (nid,)).fetchone())
                if not node_row:
                    return err("Node not found", 404)

                if len(parts) == 2 and method == "PUT":
                    name = str(body.get("name") or node_row["name"]).strip()
                    fqdn = str(body.get("fqdn") or node_row["fqdn"]).strip()
                    scheme = str(body.get("scheme") or node_row["scheme"])
                    daemon_port = int(body.get("daemon_port") or node_row["daemon_port"])
                    memory_mb = int(body.get("memory_mb") or node_row["memory_mb"])
                    disk_mb = int(body.get("disk_mb") or node_row["disk_mb"])
                    cpu_cores = int(body.get("cpu_cores") or node_row["cpu_cores"])
                    desc = str(body.get("description") if "description" in body else node_row["description"])
                    maint = 1 if body.get("maintenance_mode", node_row["maintenance_mode"]) else 0
                    try:
                        with self.db.write() as conn:
                            conn.execute(
                                """
                                UPDATE nodes SET name=?, description=?, fqdn=?, scheme=?, daemon_port=?,
                                                 memory_mb=?, disk_mb=?, cpu_cores=?, maintenance_mode=?
                                WHERE id=?
                                """,
                                (name, desc, fqdn, scheme, daemon_port, memory_mb, disk_mb, cpu_cores, maint, nid),
                            )
                            updated = row_to_dict(conn.execute("SELECT * FROM nodes WHERE id = ?", (nid,)).fetchone())
                    except sqlite3.IntegrityError:
                        return err("Node name already exists", 409)
                    return ok({"node": _sanitize_node(updated)})

                if len(parts) == 2 and method == "DELETE":
                    with self.db.read() as conn:
                        srv_cnt = conn.execute(
                            "SELECT COUNT(*) FROM servers WHERE node_id = ?", (nid,)
                        ).fetchone()[0]
                    if srv_cnt > 0:
                        return err("Cannot delete a node that still hosts servers. Delete or move servers first.", 409)
                    with self.db.write() as conn:
                        conn.execute("DELETE FROM nodes WHERE id = ?", (nid,))
                    log_activity(
                        self.db,
                        "admin.node.delete",
                        user_id=user["id"],
                        detail={"node_id": nid, "name": node_row["name"]},
                        ip_address=client_ip,
                    )
                    return ok({"deleted": True})

                if len(parts) == 3 and parts[2] == "link-info" and method == "GET":
                    return ok(
                        {
                            "node": _sanitize_node(node_row, include_secret=True),
                            "link": self._build_node_link_bundle(node_row, base_url),
                        }
                    )

                if len(parts) == 3 and parts[2] == "regenerate-token" and method == "POST":
                    new_token_id = secrets.token_hex(8)
                    new_secret = secrets.token_urlsafe(32)
                    with self.db.write() as conn:
                        conn.execute(
                            "UPDATE nodes SET token_id = ?, token_secret = ?, status = 'pending' WHERE id = ?",
                            (new_token_id, new_secret, nid),
                        )
                        updated = row_to_dict(conn.execute("SELECT * FROM nodes WHERE id = ?", (nid,)).fetchone())
                    return ok(
                        {
                            "node": _sanitize_node(updated, include_secret=True),
                            "link": self._build_node_link_bundle(updated, base_url),
                        }
                    )

                if len(parts) == 3 and parts[2] == "ping" and method == "POST":
                    try:
                        res = call_node(node_row, "GET", "/api/health", timeout=4.0)
                    except NodeClientError as exc:
                        with self.db.write() as conn:
                            conn.execute("UPDATE nodes SET status = 'offline' WHERE id = ?", (nid,))
                        return err(str(exc), exc.status_code)
                    with self.db.write() as conn:
                        conn.execute(
                            "UPDATE nodes SET status = 'online', last_seen_at = ? WHERE id = ?",
                            (utc_now(), nid),
                        )
                    return ok({"reachable": True, "health": res})

                if len(parts) >= 3 and parts[2] == "java":
                    if len(parts) == 3 and method == "GET":
                        try:
                            res = call_node(node_row, "GET", "/api/java/status", timeout=6.0)
                        except NodeClientError as exc:
                            return err(str(exc), exc.status_code)
                        return ok(res)
                    if len(parts) == 4 and parts[3] == "install" and method == "POST":
                        try:
                            res = call_node(node_row, "POST", "/api/java/install", {}, timeout=185.0)
                        except NodeClientError as exc:
                            return err(str(exc), exc.status_code)
                        return ok(res)

                if len(parts) >= 3 and parts[2] == "allocations":
                    if len(parts) == 3 and method == "GET":
                        with self.db.read() as conn:
                            allocs = [
                                dict(r)
                                for r in conn.execute(
                                    """
                                    SELECT a.*, s.name AS server_name, s.uuid AS server_uuid
                                    FROM allocations a
                                    LEFT JOIN servers s ON s.id = a.server_id
                                    WHERE a.node_id = ?
                                    ORDER BY a.port ASC
                                    """,
                                    (nid,),
                                ).fetchall()
                            ]
                        return ok({"allocations": allocs})

                    if len(parts) == 3 and method == "POST":
                        ip = str(body.get("ip") or "0.0.0.0").strip()
                        alias = str(body.get("alias") or "").strip()
                        notes = str(body.get("notes") or "").strip()
                        port_spec = str(body.get("ports") or body.get("port") or "").strip()
                        ports_to_add: list[int] = []
                        if "-" in port_spec:
                            try:
                                start_p, end_p = [int(x.strip()) for x in port_spec.split("-", 1)]
                                if start_p < 1 or end_p > 65535 or end_p < start_p or (end_p - start_p) > 200:
                                    return err("Port range invalid or exceeds 200 ports", 400)
                                ports_to_add = list(range(start_p, end_p + 1))
                            except ValueError:
                                return err("Invalid port range format (use e.g. 25565-25570)", 400)
                        else:
                            try:
                                p = int(port_spec)
                                if p < 1 or p > 65535:
                                    return err("Port must be 1-65535", 400)
                                ports_to_add = [p]
                            except ValueError:
                                return err("Valid port number or range required", 400)

                        added = 0
                        now = utc_now()
                        with self.db.write() as conn:
                            for p in ports_to_add:
                                try:
                                    conn.execute(
                                        """
                                        INSERT INTO allocations (node_id, ip, port, alias, notes, created_at)
                                        VALUES (?, ?, ?, ?, ?, ?)
                                        """,
                                        (nid, ip, p, alias, notes, now),
                                    )
                                    added += 1
                                except sqlite3.IntegrityError:
                                    pass
                        return ok({"added": added}, status=201)

                    if len(parts) == 4 and parts[3].isdigit() and method == "DELETE":
                        aid = int(parts[3])
                        with self.db.read() as conn:
                            alloc = row_to_dict(
                                conn.execute(
                                    "SELECT * FROM allocations WHERE id = ? AND node_id = ?",
                                    (aid, nid),
                                ).fetchone()
                            )
                        if not alloc:
                            return err("Allocation not found", 404)
                        if alloc["server_id"] is not None:
                            return err("Cannot delete an assigned allocation", 409)
                        with self.db.write() as conn:
                            conn.execute("DELETE FROM allocations WHERE id = ?", (aid,))
                        return ok({"deleted": True})

        # ---- Eggs ----
        if resource == "eggs":
            if len(parts) == 1 and method == "GET":
                with self.db.read() as conn:
                    eggs = [dict(r) for r in conn.execute("SELECT * FROM eggs ORDER BY id ASC").fetchall()]
                for e in eggs:
                    e["env_schema"] = json.loads(e.pop("env_schema_json") or "[]")
                return ok({"eggs": eggs})

            if len(parts) == 1 and method == "POST":
                name = str(body.get("name") or "").strip()
                startup_cmd = str(body.get("startup_command") or "").strip()
                if not name or not startup_cmd:
                    return err("Egg name and startup_command are required", 400)
                category = str(body.get("category") or "Generic").strip()
                desc = str(body.get("description") or "").strip()
                stop_cmd = str(body.get("stop_command") or "__SIGINT__").strip()
                default_port = int(body.get("default_port") or 8080)
                env_schema = body.get("env_schema") or []
                try:
                    with self.db.write() as conn:
                        cur = conn.execute(
                            """
                            INSERT INTO eggs (name, category, description, startup_command, stop_command, default_port, env_schema_json, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (name, category, desc, startup_cmd, stop_cmd, default_port, json.dumps(env_schema), utc_now()),
                        )
                        egg = dict(conn.execute("SELECT * FROM eggs WHERE id = ?", (cur.lastrowid,)).fetchone())
                except sqlite3.IntegrityError:
                    return err("An egg with this name already exists", 409)
                egg["env_schema"] = json.loads(egg.pop("env_schema_json") or "[]")
                return ok({"egg": egg}, status=201)

            if len(parts) == 2 and parts[1].isdigit() and method == "PUT":
                eid = int(parts[1])
                with self.db.read() as conn:
                    existing = row_to_dict(conn.execute("SELECT * FROM eggs WHERE id = ?", (eid,)).fetchone())
                if not existing:
                    return err("Egg not found", 404)
                name = str(body.get("name") or existing["name"]).strip()
                category = str(body.get("category") or existing["category"]).strip()
                desc = str(body.get("description") if "description" in body else existing["description"]).strip()
                startup_cmd = str(body.get("startup_command") or existing["startup_command"]).strip()
                stop_cmd = str(body.get("stop_command") or existing["stop_command"]).strip()
                default_port = int(body.get("default_port") or existing["default_port"])
                env_schema = body.get("env_schema") if "env_schema" in body else json.loads(existing["env_schema_json"] or "[]")
                try:
                    with self.db.write() as conn:
                        conn.execute(
                            """
                            UPDATE eggs SET name=?, category=?, description=?, startup_command=?, stop_command=?, default_port=?, env_schema_json=?
                            WHERE id=?
                            """,
                            (name, category, desc, startup_cmd, stop_cmd, default_port, json.dumps(env_schema), eid),
                        )
                        egg = dict(conn.execute("SELECT * FROM eggs WHERE id = ?", (eid,)).fetchone())
                except sqlite3.IntegrityError:
                    return err("An egg with this name already exists", 409)
                egg["env_schema"] = json.loads(egg.pop("env_schema_json") or "[]")
                return ok({"egg": egg})

            if len(parts) == 2 and parts[1].isdigit() and method == "DELETE":
                eid = int(parts[1])
                with self.db.read() as conn:
                    used = conn.execute("SELECT COUNT(*) FROM servers WHERE egg_id = ?", (eid,)).fetchone()[0]
                if used > 0:
                    return err("Egg is in use by existing servers", 409)
                with self.db.write() as conn:
                    cur = conn.execute("DELETE FROM eggs WHERE id = ?", (eid,))
                if cur.rowcount == 0:
                    return err("Egg not found", 404)
                return ok({"deleted": True})

        # ---- Servers (Admin CRUD) ----
        if resource == "servers":
            if len(parts) == 1 and method == "GET":
                with self.db.read() as conn:
                    rows = conn.execute(
                        """
                        SELECT s.*, n.name AS node_name, n.fqdn AS node_fqdn, n.scheme AS node_scheme,
                               n.daemon_port AS node_daemon_port, n.status AS node_status,
                               e.name AS egg_name, e.stop_command AS egg_stop_command, e.env_schema_json,
                               u.username AS owner_username, u.email AS owner_email
                        FROM servers s
                        JOIN nodes n ON n.id = s.node_id
                        JOIN eggs e ON e.id = s.egg_id
                        JOIN users u ON u.id = s.owner_id
                        ORDER BY s.id DESC
                        """
                    ).fetchall()
                servers = [_fetch_server_bundle(self.db, dict(r), ["admin"], is_admin=True) for r in rows]
                return ok({"servers": servers})

            if len(parts) == 1 and method == "POST":
                name = str(body.get("name") or "").strip()
                owner_id = body.get("owner_id")
                node_id = body.get("node_id")
                egg_id = body.get("egg_id")
                allocation_id = body.get("allocation_id")
                if not name or not owner_id or not node_id or not egg_id:
                    return err("name, owner_id, node_id, and egg_id are required", 400)

                memory_mb = int(body.get("memory_mb") or 512)
                disk_mb = int(body.get("disk_mb") or 2048)
                cpu_limit = int(body.get("cpu_limit") or 100)
                desc = str(body.get("description") or "").strip()

                with self.db.read() as conn:
                    owner = conn.execute("SELECT id FROM users WHERE id = ?", (int(owner_id),)).fetchone()
                    node = conn.execute("SELECT id FROM nodes WHERE id = ?", (int(node_id),)).fetchone()
                    egg = row_to_dict(conn.execute("SELECT * FROM eggs WHERE id = ?", (int(egg_id),)).fetchone())
                    if not owner or not node or not egg:
                        return err("Invalid owner_id, node_id, or egg_id", 400)
                    if allocation_id:
                        alloc = conn.execute(
                            "SELECT id, server_id FROM allocations WHERE id = ? AND node_id = ?",
                            (int(allocation_id), int(node_id)),
                        ).fetchone()
                        if not alloc:
                            return err("Allocation does not belong to selected node", 400)
                        if alloc["server_id"] is not None:
                            return err("Selected allocation is already in use", 409)
                    else:
                        pref_port = int(egg.get("default_port") or 0)
                        alloc = conn.execute(
                            """
                            SELECT id FROM allocations
                            WHERE node_id = ? AND server_id IS NULL
                            ORDER BY
                                CASE WHEN port = ? THEN 0 WHEN ? >= 25565 AND port >= 25565 THEN 1 ELSE 2 END,
                                port ASC
                            LIMIT 1
                            """,
                            (int(node_id), pref_port, pref_port),
                        ).fetchone()

                startup_cmd = str(body.get("startup_command") or egg["startup_command"]).strip()
                default_env = {
                    item["env_var"]: item["default_value"]
                    for item in json.loads(egg["env_schema_json"] or "[]")
                }
                if isinstance(body.get("env"), dict):
                    for k, v in body["env"].items():
                        default_env[str(k)] = str(v)

                srv_uuid = str(uuid.uuid4())
                now = utc_now()
                raw_sub = str(body.get("subdomain") or "").strip().lower().rstrip(".")
                settings = _get_panel_settings(self.db)
                pub_domain = (settings.get("public_domain") or "").strip().lower().rstrip(".")
                if pub_domain and raw_sub.endswith(f".{pub_domain}"):
                    raw_sub = raw_sub[: -(len(pub_domain) + 1)].strip(".")
                if raw_sub and not SUBDOMAIN_LABEL_RE.match(raw_sub):
                    return err("Subdomain must be 1-32 lowercase letters, numbers, or hyphens", 400)

                with self.db.write() as conn:
                    chosen_sub = allocate_unique_subdomain(conn, raw_sub or name)
                    cur = conn.execute(
                        """
                        INSERT INTO servers (
                            uuid, name, description, owner_id, node_id, egg_id,
                            memory_mb, disk_mb, cpu_limit, startup_command, env_json,
                            subdomain, status, suspended, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'offline', 0, ?, ?)
                        """,
                        (
                            srv_uuid, name, desc, int(owner_id), int(node_id), int(egg_id),
                            memory_mb, disk_mb, cpu_limit, startup_cmd, json.dumps(default_env), chosen_sub, now, now,
                        ),
                    )
                    srv_id = cur.lastrowid
                    if alloc:
                        conn.execute(
                            "UPDATE allocations SET server_id = ? WHERE id = ?",
                            (srv_id, alloc["id"]),
                        )

                dns_sync = _sync_server_dns(self.db, srv_id)
                created_srv, _ = get_server_access(self.db, user, srv_id)
                log_activity(
                    self.db,
                    "admin.server.create",
                    user_id=user["id"],
                    server_id=srv_id,
                    node_id=int(node_id),
                    detail={"name": name, "owner_id": int(owner_id), "subdomain": chosen_sub},
                    ip_address=client_ip,
                )
                return ok(
                    {
                        "server": _fetch_server_bundle(self.db, created_srv, ["admin"], is_admin=True),
                        "dns_sync": dns_sync,
                    },
                    status=201,
                )

            if len(parts) >= 2 and parts[1].isdigit():
                sid = int(parts[1])
                srv, _ = get_server_access(self.db, user, sid)
                if not srv:
                    return err("Server not found", 404)

                if len(parts) == 2 and method == "PUT":
                    name = str(body.get("name") or srv["name"]).strip()
                    desc = str(body.get("description") if "description" in body else srv["description"])
                    owner_id = int(body.get("owner_id") or srv["owner_id"])
                    memory_mb = int(body.get("memory_mb") or srv["memory_mb"])
                    disk_mb = int(body.get("disk_mb") or srv["disk_mb"])
                    cpu_limit = int(body.get("cpu_limit") or srv["cpu_limit"])
                    suspended = 1 if body.get("suspended", srv["suspended"]) else 0

                    settings = _get_panel_settings(self.db)
                    pub_domain = (settings.get("public_domain") or "").strip().lower().rstrip(".")
                    new_sub = srv.get("subdomain") or ""
                    if "subdomain" in body:
                        raw_sub = str(body.get("subdomain") or "").strip().lower().rstrip(".")
                        if pub_domain and raw_sub.endswith(f".{pub_domain}"):
                            raw_sub = raw_sub[: -(len(pub_domain) + 1)].strip(".")
                        if not raw_sub or not SUBDOMAIN_LABEL_RE.match(raw_sub):
                            return err("Subdomain must be 1-32 lowercase letters, numbers, or hyphens", 400)
                        new_sub = raw_sub

                    new_ext_port = int(srv.get("external_port") or 0)
                    if "external_port" in body:
                        raw_ep = str(body.get("external_port") or "").strip()
                        if not raw_ep or raw_ep == "0":
                            new_ext_port = 0
                        else:
                            try:
                                new_ext_port = int(raw_ep)
                            except ValueError:
                                return err("external_port must be 1-65535", 400)
                            if new_ext_port < 1 or new_ext_port > 65535:
                                return err("external_port must be between 1 and 65535", 400)

                    new_custom_addr = str(body.get("custom_address") if "custom_address" in body else (srv.get("custom_address") or "")).strip()

                    new_alloc_id = body.get("allocation_id")
                    with self.db.write() as conn:
                        if new_sub:
                            dup = conn.execute(
                                "SELECT id FROM servers WHERE LOWER(subdomain) = LOWER(?) AND id != ?",
                                (new_sub, sid),
                            ).fetchone()
                            if dup:
                                return err(f"Subdomain '{new_sub}' is already in use", 409)
                        if new_alloc_id:
                            target_alloc = conn.execute(
                                "SELECT id, server_id FROM allocations WHERE id = ? AND node_id = ?",
                                (int(new_alloc_id), srv["node_id"]),
                            ).fetchone()
                            if not target_alloc:
                                return err("Allocation does not belong to server's node", 400)
                            if target_alloc["server_id"] not in (None, sid):
                                return err("Selected allocation is already assigned to another server", 409)
                            conn.execute("UPDATE allocations SET server_id = NULL WHERE server_id = ?", (sid,))
                            conn.execute("UPDATE allocations SET server_id = ? WHERE id = ?", (sid, int(new_alloc_id)))

                        conn.execute(
                            """
                            UPDATE servers SET name=?, description=?, owner_id=?, memory_mb=?,
                                               disk_mb=?, cpu_limit=?, suspended=?, subdomain=?, external_port=?, custom_address=?, updated_at=?
                            WHERE id=?
                            """,
                            (name, desc, owner_id, memory_mb, disk_mb, cpu_limit, suspended, new_sub, new_ext_port, new_custom_addr, utc_now(), sid),
                        )
                    dns_sync = _sync_server_dns(self.db, sid)
                    updated_srv, _ = get_server_access(self.db, user, sid)
                    return ok({"server": _fetch_server_bundle(self.db, updated_srv, ["admin"], is_admin=True), "dns_sync": dns_sync})

                if len(parts) == 3 and parts[2] == "suspend" and method == "POST":
                    susp = 1 if body.get("suspended", True) else 0
                    with self.db.write() as conn:
                        conn.execute(
                            "UPDATE servers SET suspended = ?, updated_at = ? WHERE id = ?",
                            (susp, utc_now(), sid),
                        )
                    log_activity(
                        self.db,
                        "admin.server.suspend" if susp else "admin.server.unsuspend",
                        user_id=user["id"],
                        server_id=sid,
                        ip_address=client_ip,
                    )
                    return ok({"suspended": bool(susp)})

                if len(parts) == 2 and method == "DELETE":
                    settings = _get_panel_settings(self.db)
                    delete_cloudflare_srv(settings, srv.get("cf_srv_record_id") or "")
                    # Best-effort stop/cleanup on node before deleting
                    try:
                        call_node(srv, "DELETE", f"/api/servers/{srv['uuid']}", timeout=4.0)
                    except NodeClientError:
                        pass
                    with self.db.write() as conn:
                        conn.execute("UPDATE allocations SET server_id = NULL WHERE server_id = ?", (sid,))
                        conn.execute("DELETE FROM servers WHERE id = ?", (sid,))
                    log_activity(
                        self.db,
                        "admin.server.delete",
                        user_id=user["id"],
                        detail={"server_id": sid, "name": srv["name"]},
                        ip_address=client_ip,
                    )
                    return ok({"deleted": True})

        # ---- Domains & Base Domains ----
        if resource == "domains":
            if len(parts) == 1 and method == "GET":
                with self.db.read() as conn:
                    base_doms = [
                        dict(r)
                        for r in conn.execute("SELECT * FROM base_domains ORDER BY id DESC").fetchall()
                    ]
                    doms = [
                        dict(r)
                        for r in conn.execute(
                            """
                            SELECT d.*, s.name AS server_name, s.uuid AS server_uuid,
                                   n.fqdn AS node_fqdn, u.username AS owner_username
                            FROM domains d
                            JOIN servers s ON s.id = d.server_id
                            JOIN nodes n ON n.id = s.node_id
                            JOIN users u ON u.id = s.owner_id
                            ORDER BY d.created_at DESC
                            """
                        ).fetchall()
                    ]
                for b in base_doms:
                    b["enabled"] = bool(b["enabled"])
                for d in doms:
                    d["verified"] = bool(d["verified"])
                    d["ssl_enabled"] = bool(d["ssl_enabled"])
                    d["configs"] = generate_domain_configs(d, d["node_fqdn"])
                return ok({"base_domains": base_doms, "domains": doms})

            if len(parts) == 2 and parts[1].isdigit() and method == "PUT":
                eid = int(parts[1])
                with self.db.read() as conn:
                    existing = row_to_dict(conn.execute("SELECT * FROM eggs WHERE id = ?", (eid,)).fetchone())
                if not existing:
                    return err("Egg not found", 404)
                name = str(body.get("name") or existing["name"]).strip()
                category = str(body.get("category") or existing["category"]).strip()
                desc = str(body.get("description") if "description" in body else existing["description"]).strip()
                startup_cmd = str(body.get("startup_command") or existing["startup_command"]).strip()
                stop_cmd = str(body.get("stop_command") or existing["stop_command"]).strip()
                default_port = int(body.get("default_port") or existing["default_port"])
                env_schema = body.get("env_schema") if "env_schema" in body else json.loads(existing["env_schema_json"] or "[]")
                try:
                    with self.db.write() as conn:
                        conn.execute(
                            """
                            UPDATE eggs SET name=?, category=?, description=?, startup_command=?, stop_command=?, default_port=?, env_schema_json=?
                            WHERE id=?
                            """,
                            (name, category, desc, startup_cmd, stop_cmd, default_port, json.dumps(env_schema), eid),
                        )
                        egg = dict(conn.execute("SELECT * FROM eggs WHERE id = ?", (eid,)).fetchone())
                except sqlite3.IntegrityError:
                    return err("An egg with this name already exists", 409)
                egg["env_schema"] = json.loads(egg.pop("env_schema_json") or "[]")
                return ok({"egg": egg})

            if len(parts) == 2 and parts[1].isdigit() and method == "DELETE":
                with self.db.write() as conn:
                    cur = conn.execute("DELETE FROM domains WHERE id = ?", (int(parts[1]),))
                if cur.rowcount == 0:
                    return err("Domain not found", 404)
                return ok({"deleted": True})

        if resource == "base-domains":
            if len(parts) == 1 and method == "POST":
                domain = str(body.get("domain") or "").strip().lower().rstrip(".")
                target_ip = str(body.get("target_ip") or "").strip()
                record_type = str(body.get("record_type") or "A").upper()
                if not is_valid_domain(domain):
                    return err("Invalid base domain name", 400)
                if record_type not in ("A", "CNAME", "SRV"):
                    return err("record_type must be A, CNAME, or SRV", 400)
                try:
                    with self.db.write() as conn:
                        cur = conn.execute(
                            """
                            INSERT INTO base_domains (domain, target_ip, record_type, srv_service, enabled, created_at)
                            VALUES (?, ?, ?, ?, 1, ?)
                            """,
                            (
                                domain,
                                target_ip,
                                record_type,
                                str(body.get("srv_service") or "_minecraft._tcp"),
                                utc_now(),
                            ),
                        )
                        bd = dict(
                            conn.execute("SELECT * FROM base_domains WHERE id = ?", (cur.lastrowid,)).fetchone()
                        )
                except sqlite3.IntegrityError:
                    return err("Base domain already exists", 409)
                bd["enabled"] = bool(bd["enabled"])
                return ok({"base_domain": bd}, status=201)

            if len(parts) == 2 and parts[1].isdigit() and method == "DELETE":
                with self.db.write() as conn:
                    cur = conn.execute("DELETE FROM base_domains WHERE id = ?", (int(parts[1]),))
                if cur.rowcount == 0:
                    return err("Base domain not found", 404)
                return ok({"deleted": True})

        if resource == "cloudflare" and len(parts) == 2 and parts[1] == "sync-all" and method == "POST":
            settings = _get_panel_settings(self.db)
            if not (settings.get("cf_api_token") or "").strip() or not (settings.get("cf_zone_id") or "").strip():
                return err("Configure Cloudflare API Token and Zone ID in Panel Settings first", 400)
            with self.db.read() as conn:
                rows = conn.execute("SELECT id, name, subdomain FROM servers ORDER BY id ASC").fetchall()
            results = []
            synced_count = 0
            for r in rows:
                if not (r["subdomain"] or "").strip():
                    with self.db.write() as conn:
                        sub = allocate_unique_subdomain(conn, r["name"], exclude_server_id=r["id"])
                        conn.execute("UPDATE servers SET subdomain = ? WHERE id = ?", (sub, r["id"]))
                sync_res = _sync_server_dns(self.db, r["id"])
                if sync_res.get("synced"):
                    synced_count += 1
                results.append({"server_id": r["id"], "name": r["name"], **sync_res})
            log_activity(
                self.db,
                "admin.cloudflare.sync",
                user_id=user["id"],
                detail={"synced": synced_count, "total": len(rows)},
                ip_address=client_ip,
            )
            return ok({"synced": synced_count, "total": len(rows), "results": results})

        if resource == "settings":
            def _safe_admin_settings() -> dict[str, Any]:
                st = _get_panel_settings(self.db)
                st["cf_api_token_set"] = bool((st.get("cf_api_token") or "").strip())
                st["cf_api_token"] = ""
                return st

            if method == "GET":
                return ok({"settings": _safe_admin_settings()})
            if method == "PUT":
                allowed = {
                    "panel_name",
                    "announcement_text",
                    "announcement_type",
                    "allow_registration",
                    "default_theme",
                    "nebula_motion",
                    "nebula_blur",
                    "nebula_particles",
                    "nebula_wallpaper_url",
                    "nebula_wallpaper_dim",
                    "maintenance_message",
                    "public_domain",
                    "public_srv_target",
                    "mask_node_ip",
                    "cf_zone_id",
                }
                with self.db.write() as conn:
                    for k, v in body.items():
                        if k in allowed:
                            val = str(v).strip() if k in ("public_domain", "public_srv_target", "cf_zone_id") else str(v)
                            if k == "public_domain":
                                val = val.lower().rstrip(".")
                            conn.execute(
                                "INSERT OR REPLACE INTO panel_settings (key, value) VALUES (?, ?)",
                                (k, val),
                            )
                    if body.get("clear_cf_token"):
                        conn.execute("INSERT OR REPLACE INTO panel_settings (key, value) VALUES ('cf_api_token', '')")
                    elif str(body.get("cf_api_token") or "").strip():
                        conn.execute(
                            "INSERT OR REPLACE INTO panel_settings (key, value) VALUES ('cf_api_token', ?)",
                            (str(body.get("cf_api_token")).strip(),),
                        )
                log_activity(self.db, "admin.settings.update", user_id=user["id"], ip_address=client_ip)
                return ok({"settings": _safe_admin_settings()})

        if resource == "activity" and method == "GET":
            with self.db.read() as conn:
                logs = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT a.*, u.username FROM activity_logs a
                        LEFT JOIN users u ON u.id = a.user_id
                        ORDER BY a.created_at DESC LIMIT 100
                        """
                    ).fetchall()
                ]
            return ok({"activity": logs})

        return err("Not found", 404)

    def _build_node_link_bundle(self, node_row: dict[str, Any], base_url: str) -> dict[str, Any]:
        config = {
            "panel_url": base_url.rstrip("/"),
            "node_uuid": node_row["uuid"],
            "node_name": node_row["name"],
            "token_id": node_row["token_id"],
            "token_secret": node_row["token_secret"],
            "listen_host": "0.0.0.0",
            "listen_port": node_row["daemon_port"],
            "volumes_dir": "./volumes",
        }
        cli_cmd = (
            f"python3 node_agent.py --link {base_url.rstrip('/')} "
            f"--node-id {node_row['token_id']} "
            f"--token {node_row['token_secret']} "
            f"--port {node_row['daemon_port']}"
        )
        cli_cmd_win = (
            f"py node_agent.py --link {base_url.rstrip('/')} "
            f"--node-id {node_row['token_id']} "
            f"--token {node_row['token_secret']} "
            f"--port {node_row['daemon_port']}"
        )
        return {
            "config_json": config,
            "cli_command": cli_cmd,
            "cli_command_win": cli_cmd_win,
            "daemon_url": node_base_url(node_row),
        }

    # ------------------------------------------------------------------
    # Node Daemon Link Endpoints (/api/node/*)
    # ------------------------------------------------------------------
    def _handle_node_daemon(
        self, method: str, parts: list[str], headers: Any, body: dict[str, Any]
    ) -> ApiResponse:
        node = authenticate_node(self.db, headers)
        if not node:
            return err("Invalid node credentials", 401)

        action = parts[0] if parts else ""

        if action == "config" and method == "GET":
            with self.db.read() as conn:
                srvs = conn.execute(
                    """
                    SELECT s.*, e.name AS egg_name, e.stop_command AS egg_stop_command
                    FROM servers s
                    JOIN eggs e ON e.id = s.egg_id
                    WHERE s.node_id = ?
                    """,
                    (node["id"],),
                ).fetchall()
            runtime_servers = [_build_node_runtime_payload(self.db, dict(s)) for s in srvs]
            with self.db.write() as conn:
                conn.execute(
                    "UPDATE nodes SET status = 'online', last_seen_at = ? WHERE id = ?",
                    (utc_now(), node["id"]),
                )
            return ok(
                {
                    "node": _sanitize_node(node),
                    "servers": runtime_servers,
                }
            )

        if action == "heartbeat" and method == "POST":
            telemetry = body.get("telemetry") or {}
            server_states = body.get("servers") or {}
            now = utc_now()
            with self.db.write() as conn:
                conn.execute(
                    "UPDATE nodes SET status = 'online', last_seen_at = ?, telemetry_json = ? WHERE id = ?",
                    (now, json.dumps(telemetry), node["id"]),
                )
                for srv_uuid, info in server_states.items():
                    status = str(info.get("status") or "offline")
                    stats_json = json.dumps(info.get("stats") or {})
                    conn.execute(
                        "UPDATE servers SET status = ?, stats_json = ?, updated_at = ? WHERE uuid = ? AND node_id = ?",
                        (status, stats_json, now, str(srv_uuid), node["id"]),
                    )
            for srv_uuid, info in server_states.items():
                self.hub.publish(str(srv_uuid), "stats", info)
            return ok({"ack": True, "time": now})

        if action == "logs" and method == "POST":
            srv_uuid = str(body.get("server_uuid") or "")
            lines = body.get("lines") or []
            if not srv_uuid:
                return err("server_uuid required", 400)
            for line in lines:
                self.hub.publish(srv_uuid, "log", line)
            return ok({"received": len(lines)})

        return err("Not found", 404)


def run_schedule_task(
    db: Database,
    hub: ConsoleHub,
    srv: dict[str, Any],
    sched: dict[str, Any],
) -> None:
    """Execute a scheduled server action (`start`, `stop`, `restart`, or `command`)."""
    action = sched["action"]
    now = utc_now()
    if action in ("start", "stop", "restart"):
        runtime_payload = _build_node_runtime_payload(db, srv)
        res = call_node(
            srv,
            "POST",
            f"/api/servers/{srv['uuid']}/power",
            {"action": action, "server": runtime_payload},
        )
        new_status = res.get("status") or ("starting" if action in ("start", "restart") else "stopping")
        with db.write() as conn:
            conn.execute(
                "UPDATE servers SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now, srv["id"]),
            )
        hub.publish(srv["uuid"], "status", {"status": new_status})
    elif action == "command":
        cmd = str(sched.get("payload") or "").strip()
        if cmd:
            call_node(srv, "POST", f"/api/servers/{srv['uuid']}/command", {"command": cmd})
            hub.publish(srv["uuid"], "log", {"ts": now, "stream": "stdin", "text": f"[Schedule] > {cmd}"})

    with db.write() as conn:
        conn.execute(
            "UPDATE schedules SET last_run_at = ?, next_run_at = ? WHERE id = ?",
            (now, now + int(sched["interval_minutes"]) * 60, sched["id"]),
        )
