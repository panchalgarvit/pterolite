"""SQLite database initialization, migrations, and seeding for PteroLite."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

SUBDOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")


def slugify_subdomain(name: str, fallback: str = "server") -> str:
    """Convert a server name into a valid lowercase DNS subdomain label (1-32 chars)."""
    raw = re.sub(r"[^a-z0-9-]+", "-", (name or "").strip().lower())
    raw = re.sub(r"-{2,}", "-", raw).strip("-")[:32].strip("-")
    if not raw:
        fb = re.sub(r"[^a-z0-9-]+", "-", (fallback or "server").strip().lower()).strip("-")
        return fb[:32].strip("-") or "server"
    return raw


def allocate_unique_subdomain(
    conn: sqlite3.Connection, desired: str, exclude_server_id: int | None = None
) -> str:
    """Return a unique subdomain label for `servers.subdomain`."""
    base = slugify_subdomain(desired, fallback=f"srv-{exclude_server_id or 1}")
    candidate = base
    suffix = 2
    while True:
        row = conn.execute(
            "SELECT id FROM servers WHERE LOWER(subdomain) = LOWER(?) AND (? IS NULL OR id != ?)",
            (candidate, exclude_server_id, exclude_server_id),
        ).fetchone()
        if not row:
            return candidate
        tail = f"-{suffix}"
        candidate = f"{base[: max(1, 32 - len(tail))].rstrip('-')}{tail}"
        suffix += 1


def utc_now() -> int:
    return int(time.time())


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a random 16-byte hex salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256$200000${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification against stored PBKDF2 hash."""
    try:
        scheme, iters_str, salt, hex_digest = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_str)
        )
        return secrets.compare_digest(dk.hex(), hex_digest)
    except Exception:
        return False


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'client')) DEFAULT 'client',
    suspended INTEGER NOT NULL DEFAULT 0,
    totp_secret TEXT NOT NULL DEFAULT '',
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_agent TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    expires_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS panel_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    role_scope TEXT NOT NULL CHECK (role_scope IN ('client', 'admin')) DEFAULT 'client',
    last_used_at INTEGER,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    fqdn TEXT NOT NULL,
    scheme TEXT NOT NULL CHECK (scheme IN ('http', 'https')) DEFAULT 'http',
    daemon_port INTEGER NOT NULL DEFAULT 8085,
    memory_mb INTEGER NOT NULL DEFAULT 8192,
    disk_mb INTEGER NOT NULL DEFAULT 51200,
    cpu_cores INTEGER NOT NULL DEFAULT 4,
    token_id TEXT NOT NULL UNIQUE,
    token_secret TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'online', 'offline')) DEFAULT 'pending',
    last_seen_at INTEGER,
    telemetry_json TEXT NOT NULL DEFAULT '{}',
    maintenance_mode INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS eggs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'Generic',
    description TEXT NOT NULL DEFAULT '',
    startup_command TEXT NOT NULL,
    stop_command TEXT NOT NULL DEFAULT '__SIGINT__',
    default_port INTEGER NOT NULL DEFAULT 8080,
    env_schema_json TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE RESTRICT,
    egg_id INTEGER NOT NULL REFERENCES eggs(id) ON DELETE RESTRICT,
    memory_mb INTEGER NOT NULL DEFAULT 512,
    disk_mb INTEGER NOT NULL DEFAULT 2048,
    cpu_limit INTEGER NOT NULL DEFAULT 100,
    startup_command TEXT NOT NULL,
    env_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'offline',
    suspended INTEGER NOT NULL DEFAULT 0,
    stats_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS allocations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    ip TEXT NOT NULL DEFAULT '0.0.0.0',
    port INTEGER NOT NULL,
    alias TEXT NOT NULL DEFAULT '',
    server_id INTEGER REFERENCES servers(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    UNIQUE(node_id, ip, port)
);

CREATE TABLE IF NOT EXISTS server_subusers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    permissions_json TEXT NOT NULL DEFAULT '["console","power","files","startup","domains"]',
    created_at INTEGER NOT NULL,
    UNIQUE(server_id, user_id)
);

CREATE TABLE IF NOT EXISTS base_domains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL UNIQUE COLLATE NOCASE,
    target_ip TEXT NOT NULL DEFAULT '',
    record_type TEXT NOT NULL CHECK (record_type IN ('A', 'CNAME', 'SRV')) DEFAULT 'A',
    srv_service TEXT NOT NULL DEFAULT '_minecraft._tcp',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS domains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    domain_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    base_domain_id INTEGER REFERENCES base_domains(id) ON DELETE SET NULL,
    link_type TEXT NOT NULL CHECK (link_type IN ('http_proxy', 'srv', 'cname', 'a_record')) DEFAULT 'http_proxy',
    target_port INTEGER NOT NULL DEFAULT 8080,
    verification_token TEXT NOT NULL,
    verified INTEGER NOT NULL DEFAULT 0,
    dns_status TEXT NOT NULL DEFAULT 'pending',
    dns_detail TEXT NOT NULL DEFAULT '',
    ssl_enabled INTEGER NOT NULL DEFAULT 0,
    last_checked_at INTEGER,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('start', 'stop', 'restart', 'command')) DEFAULT 'restart',
    payload TEXT NOT NULL DEFAULT '',
    interval_minutes INTEGER NOT NULL DEFAULT 60,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at INTEGER,
    next_run_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    uuid TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    locked INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'completed',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS server_databases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    db_type TEXT NOT NULL DEFAULT 'sqlite',
    created_at INTEGER NOT NULL,
    UNIQUE(server_id, name)
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    server_id INTEGER REFERENCES servers(id) ON DELETE CASCADE,
    node_id INTEGER REFERENCES nodes(id) ON DELETE CASCADE,
    event TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_servers_owner ON servers(owner_id);
CREATE INDEX IF NOT EXISTS idx_servers_node ON servers(node_id);
CREATE INDEX IF NOT EXISTS idx_allocations_server ON allocations(server_id);
CREATE INDEX IF NOT EXISTS idx_domains_server ON domains(server_id);
CREATE INDEX IF NOT EXISTS idx_schedules_due ON schedules(enabled, next_run_at);
CREATE INDEX IF NOT EXISTS idx_backups_server ON backups(server_id);
CREATE INDEX IF NOT EXISTS idx_activity_created ON activity_logs(created_at DESC);
"""


class Database:
    """Thread-safe SQLite database wrapper with schema setup and initial seeding."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._conns_lock = threading.Lock()
        self._all_conns: list[sqlite3.Connection] = []
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            self._local.conn = conn
            with self._conns_lock:
                self._all_conns.append(conn)
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        yield conn

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self._write_lock:
            conn = self._connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def close_thread_conn(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    def close_all(self) -> None:
        with self._conns_lock:
            for c in self._all_conns:
                try:
                    c.close()
                except Exception:
                    pass
            self._all_conns.clear()
        self._local.conn = None

    def _init_schema(self) -> None:
        with self.write() as conn:
            conn.executescript(SCHEMA_SQL)
            self._run_migrations(conn)
        self._seed_defaults()

    def _run_migrations(self, conn: sqlite3.Connection) -> None:
        """Safely migrate existing panel.db tables with new columns if missing."""
        alters = [
            ("users", "totp_secret", "TEXT NOT NULL DEFAULT ''"),
            ("users", "totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
            ("sessions", "user_agent", "TEXT NOT NULL DEFAULT ''"),
            ("sessions", "ip_address", "TEXT NOT NULL DEFAULT ''"),
            ("backups", "locked", "INTEGER NOT NULL DEFAULT 0"),
            ("allocations", "is_primary", "INTEGER NOT NULL DEFAULT 0"),
            ("servers", "subdomain", "TEXT NOT NULL DEFAULT ''"),
            ("servers", "cf_srv_record_id", "TEXT NOT NULL DEFAULT ''"),
            ("servers", "external_port", "INTEGER NOT NULL DEFAULT 0"),
            ("servers", "custom_address", "TEXT NOT NULL DEFAULT ''"),
        ]
        for table, col, col_def in alters:
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_servers_subdomain "
            "ON servers(LOWER(subdomain)) WHERE subdomain != ''"
        )
        missing_subs = conn.execute(
            "SELECT id, name FROM servers WHERE subdomain = '' ORDER BY id ASC"
        ).fetchall()
        for srv_row in missing_subs:
            sub = allocate_unique_subdomain(conn, srv_row["name"], exclude_server_id=srv_row["id"])
            conn.execute("UPDATE servers SET subdomain = ? WHERE id = ?", (sub, srv_row["id"]))

    def _seed_defaults(self) -> None:
        with self.write() as conn:
            default_settings = {
                "panel_name": "Rainy Clouds",
                "announcement_text": "",
                "announcement_type": "info",
                "allow_registration": "1",
                "default_theme": "cyan",
                "nebula_motion": "normal",
                "nebula_blur": "18",
                "nebula_particles": "1",
                "nebula_wallpaper_url": "",
                "nebula_wallpaper_dim": "0.45",
                "maintenance_message": "",
                "public_domain": "rainyclouds.sryze.cc",
                "public_srv_target": "",
                "mask_node_ip": "1",
                "cf_api_token": "",
                "cf_zone_id": "",
            }
            for k, v in default_settings.items():
                conn.execute(
                    "INSERT OR IGNORE INTO panel_settings (key, value) VALUES (?, ?)",
                    (k, v),
                )
            user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            now = utc_now()
            if user_count == 0:
                admin_pass = os.environ.get("PANEL_ADMIN_PASSWORD", "admin123")
                client_pass = os.environ.get("PANEL_CLIENT_PASSWORD", "client123")
                conn.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, suspended, created_at, updated_at)
                    VALUES (?, ?, ?, 'admin', 0, ?, ?)
                    """,
                    ("admin", "admin@pterolite.local", hash_password(admin_pass), now, now),
                )
                conn.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, suspended, created_at, updated_at)
                    VALUES (?, ?, ?, 'client', 0, ?, ?)
                    """,
                    ("client", "client@pterolite.local", hash_password(client_pass), now, now),
                )

            egg_count = conn.execute("SELECT COUNT(*) FROM eggs").fetchone()[0]
            if egg_count == 0:
                default_eggs = [
                    (
                        "Python App / Bot",
                        "Runtime",
                        "Lightweight Python process or HTTP/Discord bot runner.",
                        "py -u {{MAIN_FILE}}",
                        "__SIGINT__",
                        8090,
                        json.dumps(
                            [
                                {
                                    "name": "Entry File",
                                    "env_var": "MAIN_FILE",
                                    "default_value": "main.py",
                                    "description": "Python script to execute inside the server volume.",
                                    "editable": True,
                                },
                                {
                                    "name": "App Mode",
                                    "env_var": "APP_ENV",
                                    "default_value": "production",
                                    "description": "Environment mode exported as APP_ENV.",
                                    "editable": True,
                                },
                            ]
                        ),
                    ),
                    (
                        "Node.js Service",
                        "Runtime",
                        "Node.js server, API, or automation worker.",
                        "node {{MAIN_FILE}}",
                        "__SIGINT__",
                        3000,
                        json.dumps(
                            [
                                {
                                    "name": "Entry File",
                                    "env_var": "MAIN_FILE",
                                    "default_value": "index.js",
                                    "description": "JavaScript entrypoint file.",
                                    "editable": True,
                                },
                                {
                                    "name": "Node Env",
                                    "env_var": "NODE_ENV",
                                    "default_value": "production",
                                    "description": "NODE_ENV environment variable.",
                                    "editable": True,
                                },
                            ]
                        ),
                    ),
                    (
                        "Minecraft Paper",
                        "Game Server",
                        "High-performance Minecraft Java server (PaperMC) supporting Bukkit/Spigot/Paper plugins.",
                        "java -Xms128M -Xmx{{SERVER_MEMORY}}M -jar {{SERVER_JARFILE}} nogui",
                        "stop",
                        25565,
                        json.dumps(
                            [
                                {
                                    "name": "Server Jar",
                                    "env_var": "SERVER_JARFILE",
                                    "default_value": "server.jar",
                                    "description": "Name of the Paper/Spigot JAR file.",
                                    "editable": True,
                                },
                                {
                                    "name": "Minecraft Version",
                                    "env_var": "MINECRAFT_VERSION",
                                    "default_value": "26.3",
                                    "description": "Target Minecraft version (default 26.3).",
                                    "editable": True,
                                },
                                {
                                    "name": "Loader",
                                    "env_var": "SERVER_LOADER",
                                    "default_value": "paper",
                                    "description": "Plugin/Mod loader (paper).",
                                    "editable": True,
                                },
                            ]
                        ),
                    ),
                    (
                        "Minecraft Fabric",
                        "Game Server",
                        "Lightweight modular Minecraft server (FabricMC) supporting Fabric mods.",
                        "java -Xms128M -Xmx{{SERVER_MEMORY}}M -jar {{SERVER_JARFILE}} nogui",
                        "stop",
                        25565,
                        json.dumps(
                            [
                                {
                                    "name": "Server Jar",
                                    "env_var": "SERVER_JARFILE",
                                    "default_value": "fabric-server-launch.jar",
                                    "description": "Name of the Fabric server launcher JAR file.",
                                    "editable": True,
                                },
                                {
                                    "name": "Minecraft Version",
                                    "env_var": "MINECRAFT_VERSION",
                                    "default_value": "26.3",
                                    "description": "Target Minecraft version (default 26.3).",
                                    "editable": True,
                                },
                                {
                                    "name": "Loader",
                                    "env_var": "SERVER_LOADER",
                                    "default_value": "fabric",
                                    "description": "Plugin/Mod loader (fabric).",
                                    "editable": True,
                                },
                            ]
                        ),
                    ),
                    (
                        "Generic Shell / Custom",
                        "Generic",
                        "Run any custom binary or shell command inside the isolated volume.",
                        "{{STARTUP_CMD}}",
                        "__SIGINT__",
                        8088,
                        json.dumps(
                            [
                                {
                                    "name": "Startup Command",
                                    "env_var": "STARTUP_CMD",
                                    "default_value": "py -u -m http.server {{SERVER_PORT}}",
                                    "description": "Full command executed when the server starts.",
                                    "editable": True,
                                }
                            ]
                        ),
                    ),
                ]
                for name, cat, desc, start_cmd, stop_cmd, port, env_schema in default_eggs:
                    conn.execute(
                        """
                        INSERT INTO eggs (name, category, description, startup_command, stop_command, default_port, env_schema_json, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (name, cat, desc, start_cmd, stop_cmd, port, env_schema, now),
                    )
            else:
                # Ensure Minecraft Fabric egg exists on upgraded databases & update Paper default MC version to 26.3
                conn.execute(
                    """
                    INSERT OR IGNORE INTO eggs (name, category, description, startup_command, stop_command, default_port, env_schema_json, created_at)
                    VALUES (?, 'Game Server', ?, ?, 'stop', 25565, ?, ?)
                    """,
                    (
                        "Minecraft Fabric",
                        "Lightweight modular Minecraft server (FabricMC) supporting Fabric mods.",
                        "java -Xms128M -Xmx{{SERVER_MEMORY}}M -jar {{SERVER_JARFILE}} nogui",
                        json.dumps(
                            [
                                {
                                    "name": "Server Jar",
                                    "env_var": "SERVER_JARFILE",
                                    "default_value": "fabric-server-launch.jar",
                                    "description": "Name of the Fabric server launcher JAR file.",
                                    "editable": True,
                                },
                                {
                                    "name": "Minecraft Version",
                                    "env_var": "MINECRAFT_VERSION",
                                    "default_value": "26.3",
                                    "description": "Target Minecraft version (default 26.3).",
                                    "editable": True,
                                },
                                {
                                    "name": "Loader",
                                    "env_var": "SERVER_LOADER",
                                    "default_value": "fabric",
                                    "description": "Plugin/Mod loader (fabric).",
                                    "editable": True,
                                },
                            ]
                        ),
                        now,
                    ),
                )
                paper_row = conn.execute(
                    "SELECT id, env_schema_json FROM eggs WHERE name = 'Minecraft Paper'"
                ).fetchone()
                if paper_row and "1.21.4" in (paper_row["env_schema_json"] or ""):
                    conn.execute(
                        "UPDATE eggs SET env_schema_json = ? WHERE id = ?",
                        (paper_row["env_schema_json"].replace("1.21.4", "26.3"), paper_row["id"]),
                    )

            node_count = conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
            if node_count == 0:
                node_uuid = str(uuid.uuid4())
                token_id = secrets.token_hex(8)
                token_secret = secrets.token_urlsafe(32)
                conn.execute(
                    """
                    INSERT INTO nodes (
                        uuid, name, description, fqdn, scheme, daemon_port,
                        memory_mb, disk_mb, cpu_cores, token_id, token_secret,
                        status, created_at
                    )
                    VALUES (?, ?, ?, ?, 'http', 8085, 8192, 51200, 4, ?, ?, 'pending', ?)
                    """,
                    (
                        node_uuid,
                        "Local Node-01",
                        "Default local daemon node. Run node_agent.py to bring online.",
                        "127.0.0.1",
                        token_id,
                        token_secret,
                        now,
                    ),
                )
                node_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                for port, notes in [
                    (8090, "Default Python/Web allocation"),
                    (8091, "Secondary Web allocation"),
                    (3000, "Node.js allocation"),
                    (25565, "Minecraft primary allocation"),
                    (25566, "Minecraft secondary allocation"),
                ]:
                    conn.execute(
                        """
                        INSERT INTO allocations (node_id, ip, port, alias, notes, created_at)
                        VALUES (?, '127.0.0.1', ?, 'localhost', ?, ?)
                        """,
                        (node_id, port, notes, now),
                    )

                # Seed a sample demo server for the client user
                client_row = conn.execute(
                    "SELECT id FROM users WHERE username = 'client'"
                ).fetchone()
                egg_row = conn.execute(
                    "SELECT id, startup_command, env_schema_json FROM eggs WHERE name = 'Python App / Bot'"
                ).fetchone()
                alloc_row = conn.execute(
                    "SELECT id FROM allocations WHERE node_id = ? AND port = 8090",
                    (node_id,),
                ).fetchone()
                if client_row and egg_row and alloc_row:
                    srv_uuid = str(uuid.uuid4())
                    default_env = {
                        item["env_var"]: item["default_value"]
                        for item in json.loads(egg_row["env_schema_json"])
                    }
                    conn.execute(
                        """
                        INSERT INTO servers (
                            uuid, name, description, owner_id, node_id, egg_id,
                            memory_mb, disk_mb, cpu_limit, startup_command, env_json,
                            status, suspended, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, 512, 2048, 100, ?, ?, 'offline', 0, ?, ?)
                        """,
                        (
                            srv_uuid,
                            "Demo Python Worker",
                            "Sample client server ready to boot once Local Node-01 is linked.",
                            client_row["id"],
                            node_id,
                            egg_row["id"],
                            egg_row["startup_command"],
                            json.dumps(default_env),
                            now,
                            now,
                        ),
                    )
                    srv_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                    conn.execute(
                        "UPDATE allocations SET server_id = ? WHERE id = ?",
                        (srv_id, alloc_row["id"]),
                    )

            base_domain_count = conn.execute("SELECT COUNT(*) FROM base_domains").fetchone()[0]
            if base_domain_count == 0:
                conn.execute(
                    """
                    INSERT INTO base_domains (domain, target_ip, record_type, srv_service, enabled, created_at)
                    VALUES (?, ?, 'SRV', '_minecraft._tcp', 1, ?)
                    """,
                    ("rainyclouds.sryze.cc", "", now),
                )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def log_activity(
    db: Database,
    event: str,
    *,
    user_id: int | None = None,
    server_id: int | None = None,
    node_id: int | None = None,
    detail: dict[str, Any] | None = None,
    ip_address: str = "",
) -> None:
    with db.write() as conn:
        conn.execute(
            """
            INSERT INTO activity_logs (user_id, server_id, node_id, event, detail_json, ip_address, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                server_id,
                node_id,
                event,
                json.dumps(detail or {}),
                ip_address,
                utc_now(),
            ),
        )
