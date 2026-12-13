"""Bore TCP tunnel runner + automatic Cloudflare SRV/A DNS sync for Rainy Clouds."""

from __future__ import annotations

import argparse
import os
import re
import signal
import socket
import subprocess
import sys
import time
from typing import Any

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.db import Database
from app.dns_utils import ensure_cloudflare_a_record, resolve_srv_target, sync_cloudflare_srv

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LISTENING_RE = re.compile(r"listening at\s+[^:\s]+:(\d+)", re.IGNORECASE)


def parse_bore_port(line: str) -> int | None:
    """Extract assigned remote port from a `bore` log line (stripping ANSI codes)."""
    clean = ANSI_RE.sub("", line or "")
    m = LISTENING_RE.search(clean)
    if not m:
        return None
    port = int(m.group(1))
    return port if 1 <= port <= 65535 else None


def sync_bore_port_to_panel(
    db_path: str, local_port: int, remote_port: int, relay_host: str = "bore.pub", server_id: int | None = None
) -> list[dict[str, Any]]:
    """Update panel.db `external_port` and sync Cloudflare A + SRV records for servers on `local_port`."""
    db = Database(db_path)
    with db.read() as conn:
        settings = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM panel_settings").fetchall()}
        if server_id:
            rows = conn.execute(
                "SELECT id, name, subdomain, cf_srv_record_id FROM servers WHERE id = ?",
                (server_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT s.id, s.name, s.subdomain, s.cf_srv_record_id
                FROM servers s
                JOIN allocations a ON a.server_id = s.id
                WHERE a.port = ?
                """,
                (local_port,),
            ).fetchall()
            if not rows:
                rows = conn.execute("SELECT id, name, subdomain, cf_srv_record_id FROM servers ORDER BY id ASC LIMIT 1").fetchall()

    try:
        relay_ip = socket.getaddrinfo(relay_host, 7835, socket.AF_INET)[0][4][0]
    except Exception:
        relay_ip = ""

    target_host = resolve_srv_target(settings)
    if relay_ip and target_host:
        a_res = ensure_cloudflare_a_record(settings, target_host, relay_ip, ttl=60)
        print(f"[BoreSync] Cloudflare A {target_host} -> {relay_ip}: {a_res}")

    results: list[dict[str, Any]] = []
    for r in rows:
        sid = int(r["id"])
        sub = (r["subdomain"] or "").strip().lower()
        with db.write() as conn:
            conn.execute("UPDATE servers SET external_port = ? WHERE id = ?", (remote_port, sid))
        cf_res = sync_cloudflare_srv(
            settings,
            sub,
            remote_port,
            existing_record_id=r["cf_srv_record_id"] or "",
        )
        if cf_res.get("synced") and cf_res.get("record_id"):
            with db.write() as conn:
                conn.execute(
                    "UPDATE servers SET cf_srv_record_id = ? WHERE id = ?",
                    (cf_res["record_id"], sid),
                )
        print(f"[BoreSync] Server '{r['name']}' ({sub}) -> port {remote_port}: {cf_res}")
        results.append({"server_id": sid, "name": r["name"], "remote_port": remote_port, **cf_res})
    return results


def run_bore_loop(
    db_path: str,
    local_port: int = 25565,
    relay_host: str = "bore.pub",
    bore_bin: str = "bore",
    server_id: int | None = None,
) -> None:
    stopping = False
    active_proc: subprocess.Popen[str] | None = None

    def _stop(_sig: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True
        if active_proc is not None and active_proc.poll() is None:
            try:
                active_proc.terminate()
            except Exception:
                pass

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _stop)
            except Exception:
                pass

    while not stopping:
        cmd = [bore_bin, "local", str(local_port), "--to", relay_host]
        print(f"[BoreSync] Launching: {' '.join(cmd)}", flush=True)
        try:
            active_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError:
            print(f"[BoreSync] ERROR: '{bore_bin}' binary not found. Run scripts/setup_bore.sh first.", flush=True)
            time.sleep(10)
            continue

        assert active_proc.stdout is not None
        last_port: int | None = None
        for raw_line in iter(active_proc.stdout.readline, ""):
            line = raw_line.rstrip("\r\n")
            print(f"[bore] {ANSI_RE.sub('', line)}", flush=True)
            port = parse_bore_port(line)
            if port and port != last_port:
                last_port = port
                try:
                    sync_bore_port_to_panel(db_path, local_port, port, relay_host=relay_host, server_id=server_id)
                except Exception as exc:
                    print(f"[BoreSync] DNS sync error: {exc}", flush=True)
        code = active_proc.wait()
        active_proc = None
        if not stopping:
            print(f"[BoreSync] bore exited with code {code}; reconnecting in 4s...", flush=True)
            time.sleep(4)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bore TCP tunnel runner with auto Cloudflare SRV sync")
    parser.add_argument("--db", default=os.path.join(ROOT_DIR, "data", "panel.db"), help="Path to panel.db")
    parser.add_argument("--local-port", type=int, default=25565, help="Local Minecraft server port")
    parser.add_argument("--to", default="bore.pub", help="Bore relay host")
    parser.add_argument("--bin", default="bore", help="Path to bore binary")
    parser.add_argument("--server-id", type=int, default=None, help="Optional explicit server ID")
    args = parser.parse_args()
    run_bore_loop(
        db_path=args.db,
        local_port=args.local_port,
        relay_host=args.to,
        bore_bin=args.bin,
        server_id=args.server_id,
    )


if __name__ == "__main__":
    main()
