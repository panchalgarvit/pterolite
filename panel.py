"""PteroLite Panel Entrypoint — lightweight HTTP server, SSE console streamer, and domain proxy."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from app.auth import authenticate_request, get_server_access
from app.db import Database, log_activity, utc_now
from app.node_client import ConsoleHub, NodeClientError
from app.privdrop import drop_root_privileges, get_process_identity
from app.routes import ApiRouter, run_schedule_task

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(ROOT_DIR, "static")


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], db: Database, hub: ConsoleHub) -> None:
        self.db = db
        self.hub = hub
        self.router = ApiRouter(db, hub)
        super().__init__(server_address, PanelRequestHandler)


class PanelRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy static asset access logs; errors still print via log_error
        pass

    def _base_url(self) -> str:
        host = self.headers.get("Host") or f"127.0.0.1:{self.server.server_port}"
        scheme = "https" if self.headers.get("X-Forwarded-Proto") == "https" else "http"
        return f"{scheme}://{host}"

    def _read_body_bytes(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        if length > 10 * 1024 * 1024:
            raise ValueError("Payload too large (max 10 MB)")
        return self.rfile.read(length)

    def _send_json(self, status: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _try_domain_proxy(self, method: str, path: str, raw_body: bytes) -> bool:
        """If request Host matches a linked http_proxy domain, proxy it to the target server."""
        host_header = (self.headers.get("Host") or "").split(":")[0].strip().lower()
        if not host_header or host_header in ("127.0.0.1", "localhost", "::1"):
            return False

        with self.server.db.read() as conn:
            row = conn.execute(
                """
                SELECT d.target_port, d.link_type, n.fqdn AS node_fqdn, s.suspended
                FROM domains d
                JOIN servers s ON s.id = d.server_id
                JOIN nodes n ON n.id = s.node_id
                WHERE d.domain_name = ? AND d.link_type = 'http_proxy'
                """,
                (host_header,),
            ).fetchone()

        if not row:
            return False
        if row["suspended"]:
            self._send_json(503, {"error": "Linked server is suspended"})
            return True

        target_url = f"http://{row['node_fqdn']}:{int(row['target_port'])}{self.path}"
        fwd_headers = {
            k: v
            for k, v in self.headers.items()
            if k.lower() not in ("host", "content-length", "connection")
        }
        fwd_headers["X-Forwarded-Host"] = self.headers.get("Host", host_header)
        req = urllib.request.Request(
            target_url,
            data=raw_body if method in ("POST", "PUT", "PATCH") else None,
            headers=fwd_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except urllib.error.HTTPError as exc:
            data = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as exc:
            self._send_json(
                502,
                {"error": f"Linked domain '{host_header}' backend unreachable: {exc}"},
            )
        return True

    def _handle_sse_console(self, server_ident: str) -> None:
        user = authenticate_request(self.server.db, self.headers)
        if not user:
            # Also allow ?token= query param for EventSource clients if needed
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            tok = qs.get("token", [""])[0]
            if tok:
                fake_headers = {"Authorization": f"Bearer {tok}"}
                user = authenticate_request(self.server.db, fake_headers)
        if not user:
            self._send_json(401, {"error": "Authentication required"})
            return

        srv, perms = get_server_access(self.server.db, user, server_ident)
        if not srv or "console" not in perms:
            self._send_json(404, {"error": "Server not found or access denied"})
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        history, q = self.server.hub.subscribe(srv["uuid"])
        try:
            init_payload = json.dumps({"status": srv["status"], "lines": history})
            self.wfile.write(f"event: init\ndata: {init_payload}\n\n".encode("utf-8"))
            self.wfile.flush()

            while True:
                try:
                    msg = q.get(timeout=15.0)
                    data = json.dumps(msg["data"])
                    self.wfile.write(f"event: {msg['type']}\ndata: {data}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            self.server.hub.unsubscribe(srv["uuid"], q)

    def _serve_static(self, url_path: str) -> None:
        clean = urllib.parse.unquote(url_path.split("?", 1)[0]).lstrip("/")
        if not clean:
            clean = "index.html"
        target = os.path.realpath(os.path.join(STATIC_DIR, clean))
        static_root = os.path.realpath(STATIC_DIR)
        if os.path.commonpath([static_root, target]) != static_root or not os.path.isfile(target):
            # SPA fallback to index.html for non-API routes
            target = os.path.join(static_root, "index.html")
        if not os.path.isfile(target):
            self._send_json(404, {"error": "Static file not found"})
            return

        ctype, _ = mimetypes.guess_type(target)
        with open(target, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _dispatch(self, method: str) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        try:
            raw_body = self._read_body_bytes() if method in ("POST", "PUT", "PATCH") else b""
        except ValueError as exc:
            self._send_json(413, {"ok": False, "error": str(exc)})
            return

        if not path.startswith("/api/"):
            if self._try_domain_proxy(method, path, raw_body):
                return
            if method == "GET":
                self._serve_static(path)
            else:
                self._send_json(405, {"ok": False, "error": "Method not allowed"})
            return

        # Special SSE streaming route
        parts = [p for p in path.split("/") if p]
        if (
            method == "GET"
            and len(parts) == 5
            and parts[0] == "api"
            and parts[1] == "servers"
            and parts[3] == "console"
            and parts[4] == "stream"
        ):
            self._handle_sse_console(parts[2])
            return

        body: dict[str, Any] = {}
        if raw_body:
            try:
                body = json.loads(raw_body.decode("utf-8"))
                if not isinstance(body, dict):
                    body = {"data": body}
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return

        res = self.server.router.handle(
            method=method,
            path=path,
            query=query,
            headers=self.headers,
            body=body,
            client_ip=self.client_address[0] if self.client_address else "",
            base_url=self._base_url(),
        )
        self._send_json(res.status, res.body, res.headers)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")


def start_node_watchdog(db: Database, stop_event: threading.Event, stale_seconds: int = 35) -> threading.Thread:
    """Marks nodes offline if they haven't sent a heartbeat within `stale_seconds`."""

    def _loop() -> None:
        while not stop_event.wait(10.0):
            cutoff = utc_now() - stale_seconds
            with db.write() as conn:
                conn.execute(
                    """
                    UPDATE nodes SET status = 'offline'
                    WHERE status = 'online' AND (last_seen_at IS NULL OR last_seen_at < ?)
                    """,
                    (cutoff,),
                )

    t = threading.Thread(target=_loop, name="node-watchdog", daemon=True)
    t.start()
    return t


def start_schedule_runner(db: Database, hub: ConsoleHub, stop_event: threading.Event) -> threading.Thread:
    """Periodically executes due server schedules."""

    def _loop() -> None:
        while not stop_event.wait(15.0):
            now = utc_now()
            with db.read() as conn:
                due = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT sc.*, s.uuid, s.name AS srv_name, s.node_id, s.egg_id, s.memory_mb,
                               s.disk_mb, s.cpu_limit, s.startup_command, s.env_json, s.suspended,
                               n.fqdn AS node_fqdn, n.scheme AS node_scheme, n.daemon_port AS node_daemon_port,
                               n.token_id AS node_token_id, n.token_secret AS node_token_secret,
                               e.name AS egg_name, e.stop_command AS egg_stop_command
                        FROM schedules sc
                        JOIN servers s ON s.id = sc.server_id
                        JOIN nodes n ON n.id = s.node_id
                        JOIN eggs e ON e.id = s.egg_id
                        WHERE sc.enabled = 1 AND sc.next_run_at <= ? AND s.suspended = 0
                        """,
                        (now,),
                    ).fetchall()
                ]
            for row in due:
                srv = {
                    "id": row["server_id"],
                    "uuid": row["uuid"],
                    "name": row["srv_name"],
                    "memory_mb": row["memory_mb"],
                    "disk_mb": row["disk_mb"],
                    "cpu_limit": row["cpu_limit"],
                    "startup_command": row["startup_command"],
                    "env_json": row["env_json"],
                    "node_fqdn": row["node_fqdn"],
                    "node_scheme": row["node_scheme"],
                    "node_daemon_port": row["node_daemon_port"],
                    "node_token_id": row["node_token_id"],
                    "node_token_secret": row["node_token_secret"],
                    "egg_name": row["egg_name"],
                    "egg_stop_command": row["egg_stop_command"],
                }
                try:
                    run_schedule_task(db, hub, srv, row)
                    log_activity(db, "server.schedule.auto", server_id=row["server_id"], detail={"name": row["name"]})
                except NodeClientError:
                    with db.write() as conn:
                        conn.execute(
                            "UPDATE schedules SET next_run_at = ? WHERE id = ?",
                            (now + int(row["interval_minutes"]) * 60, row["id"]),
                        )

    t = threading.Thread(target=_loop, name="schedule-runner", daemon=True)
    t.start()
    return t


def run_panel(
    host: str = "0.0.0.0",
    port: int = 8080,
    db_path: str | None = None,
    run_as: str | None = None,
) -> None:
    resolved_db = db_path or os.path.join(ROOT_DIR, "data", "panel.db")
    ident = drop_root_privileges(run_as, writable_paths=[os.path.dirname(resolved_db), resolved_db])
    if ident.get("is_root"):
        print(
            "[Security Warning] Rainy Clouds Panel is running as root (UID 0). "
            "Run `sudo bash scripts/harden_nonroot.sh` or pass `--user rainyclouds`."
        )
    else:
        print(f"[Rainy Clouds] Running unprivileged as '{ident.get('username')}'")
    db = Database(resolved_db)
    hub = ConsoleHub()
    server = PanelServer((host, port), db, hub)
    stop_event = threading.Event()
    start_node_watchdog(db, stop_event)
    start_schedule_runner(db, hub, stop_event)

    print(f"[Rainy Clouds] Listening on http://{host}:{port}")
    print(f"[Rainy Clouds] Database: {resolved_db}")
    print("[Rainy Clouds] Default Admin : admin@pterolite.local / admin123")
    print("[Rainy Clouds] Default Client: client@pterolite.local / client123")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[PteroLite Panel] Shutting down...")
    finally:
        stop_event.set()
        server.shutdown()
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="PteroLite Lightweight Server Control Panel")
    parser.add_argument("--host", default=os.environ.get("PANEL_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PANEL_PORT", "8080")))
    parser.add_argument("--db", default=os.environ.get("PANEL_DB", None))
    parser.add_argument("--user", default=os.environ.get("PANEL_RUN_AS", None), help="Drop root to this POSIX user")
    args = parser.parse_args()
    run_panel(host=args.host, port=args.port, db_path=args.db, run_as=args.user)


if __name__ == "__main__":
    main()
