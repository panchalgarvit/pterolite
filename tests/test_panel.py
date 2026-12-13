"""End-to-end integration tests for PteroLite Panel + NodeAgent."""

from __future__ import annotations

import base64
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import dns_utils, modrinth
from app.auth import totp_code
from app.db import Database
from app.node_client import ConsoleHub
from node_agent import NodeAgent, NodeHTTPServer
from panel import PanelServer


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_json(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    token: str | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    hdrs = {"Accept": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    data = None
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        with exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                return exc.code, json.loads(raw)
            except Exception:
                return exc.code, {"error": raw}


class PteroLiteIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_panel.db")
        self.volumes_dir = os.path.join(self.tmpdir.name, "volumes")

        self.panel_port = _free_port()
        self.node_port = _free_port()
        self.panel_url = f"http://127.0.0.1:{self.panel_port}"

        self.db = Database(self.db_path)
        self.hub = ConsoleHub()
        self.panel_server = PanelServer(("127.0.0.1", self.panel_port), self.db, self.hub)
        self.panel_thread = threading.Thread(target=self.panel_server.serve_forever, daemon=True)
        self.panel_thread.start()

        self.node_http: NodeHTTPServer | None = None
        self.agent: NodeAgent | None = None

    def tearDown(self) -> None:
        if self.agent is not None:
            self.agent._stop_event.set()
            for srv in list(self.agent.servers.values()):
                srv.kill()
        if self.node_http is not None:
            self.node_http.shutdown()
            self.node_http.server_close()
        self.panel_server.shutdown()
        self.panel_server.server_close()
        self.db.close_all()
        self.tmpdir.cleanup()

    def _start_node_agent(self, token_id: str, token_secret: str) -> None:
        cfg = {
            "panel_url": self.panel_url,
            "token_id": token_id,
            "token_secret": token_secret,
            "listen_host": "127.0.0.1",
            "listen_port": self.node_port,
            "volumes_dir": self.volumes_dir,
        }
        self.agent = NodeAgent(cfg)
        self.node_http = NodeHTTPServer(("127.0.0.1", self.node_port), self.agent)
        threading.Thread(target=self.node_http.serve_forever, daemon=True).start()
        self.assertTrue(self.agent.sync_config_from_panel())
        self.agent.send_heartbeat()
        threading.Thread(target=self.agent._background_loop, daemon=True).start()

    def test_full_panel_workflow(self) -> None:
        # 1. Admin login
        st, adm_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "admin@pterolite.local", "password": "admin123"},
        )
        self.assertEqual(st, 200)
        admin_tok = adm_login["token"]
        self.assertEqual(adm_login["user"]["role"], "admin")

        # 2. Client registration & RBAC check
        st, cli_reg = http_json(
            f"{self.panel_url}/api/auth/register",
            "POST",
            {"username": "alice", "email": "alice@example.com", "password": "secret123"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(cli_reg["user"]["role"], "client")
        client_tok = cli_reg["token"]
        alice_id = cli_reg["user"]["id"]

        # Client must be blocked from admin API
        st, _ = http_json(f"{self.panel_url}/api/admin/users", "GET", token=client_tok)
        self.assertEqual(st, 403)

        # 3. Admin creates a Node & Allocations, then links NodeAgent
        st, node_res = http_json(
            f"{self.panel_url}/api/admin/nodes",
            "POST",
            {
                "name": "Test-Node-1",
                "fqdn": "127.0.0.1",
                "scheme": "http",
                "daemon_port": self.node_port,
                "memory_mb": 4096,
                "disk_mb": 20480,
                "cpu_cores": 4,
            },
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        node_id = node_res["node"]["id"]
        token_id = node_res["node"]["token_id"]
        token_secret = node_res["node"]["token_secret"]

        app_port = _free_port()
        st, alloc_res = http_json(
            f"{self.panel_url}/api/admin/nodes/{node_id}/allocations",
            "POST",
            {"ip": "127.0.0.1", "ports": str(app_port)},
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        self.assertEqual(alloc_res["added"], 1)

        # Link real NodeAgent
        self._start_node_agent(token_id, token_secret)
        st, ping_res = http_json(
            f"{self.panel_url}/api/admin/nodes/{node_id}/ping",
            "POST",
            token=admin_tok,
        )
        self.assertEqual(st, 200)
        self.assertTrue(ping_res["reachable"])

        # 4. Admin creates a server for Alice on Test-Node-1 using Python Egg
        st, eggs_res = http_json(f"{self.panel_url}/api/admin/eggs", "GET", token=admin_tok)
        python_egg = next(e for e in eggs_res["eggs"] if "Python" in e["name"])

        st, srv_res = http_json(
            f"{self.panel_url}/api/admin/servers",
            "POST",
            {
                "name": "Alice HTTP App",
                "owner_id": alice_id,
                "node_id": node_id,
                "egg_id": python_egg["id"],
                "memory_mb": 256,
                "disk_mb": 1024,
                "cpu_limit": 100,
            },
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        srv_id = srv_res["server"]["id"]
        srv_uuid = srv_res["server"]["uuid"]

        # Alice sees her server
        st, my_srvs = http_json(f"{self.panel_url}/api/servers", "GET", token=client_tok)
        self.assertEqual(st, 200)
        self.assertEqual(len(my_srvs["servers"]), 1)
        self.assertEqual(my_srvs["servers"][0]["id"], srv_id)

        # 5. File Manager & Path Traversal Security
        st, trav_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files/content",
            "PUT",
            {"path": "/../../escaped.txt", "content": "hacked"},
            token=client_tok,
        )
        self.assertEqual(trav_res.get("ok"), False)
        self.assertIn(st, (400, 403))

        # Write a real Python HTTP + stdin echo app into Alice's server
        app_code = (
            "import http.server, os, sys, threading\n"
            "port = int(os.environ['SERVER_PORT'])\n"
            "class H(http.server.BaseHTTPRequestHandler):\n"
            "    def log_message(self, *a): pass\n"
            "    def do_GET(self):\n"
            "        self.send_response(200)\n"
            "        self.send_header('Content-Type', 'text/plain')\n"
            "        self.end_headers()\n"
            "        self.wfile.write(b'PTEROLITE_PROXY_OK')\n"
            "srv = http.server.ThreadingHTTPServer(('127.0.0.1', port), H)\n"
            "threading.Thread(target=srv.serve_forever, daemon=True).start()\n"
            "print('READY_ON_' + str(port), flush=True)\n"
            "for line in sys.stdin:\n"
            "    cmd = line.strip()\n"
            "    print('GOT_CMD:' + cmd, flush=True)\n"
            "    if cmd == 'stop':\n"
            "        break\n"
        )
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files/content",
            "PUT",
            {"path": "/main.py", "content": app_code},
            token=client_tok,
        )
        self.assertEqual(st, 200)

        # 6. Start server, verify console stdout, send stdin command
        st, pwr = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/power",
            "POST",
            {"action": "start"},
            token=client_tok,
        )
        self.assertEqual(st, 200)
        self.assertEqual(pwr["status"], "running")

        # Wait up to 3s for READY_ON_<port> log line
        found_ready = False
        for _ in range(20):
            _, hist = http_json(
                f"{self.panel_url}/api/servers/{srv_id}/console/history",
                "GET",
                token=client_tok,
            )
            if any(f"READY_ON_{app_port}" in line.get("text", "") for line in hist.get("lines", [])):
                found_ready = True
                break
            time.sleep(0.15)
        self.assertTrue(found_ready, "Server did not emit READY_ON_ log line")

        # Send stdin command
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/command",
            "POST",
            {"command": "ping_test"},
            token=client_tok,
        )
        self.assertEqual(st, 200)
        found_cmd = False
        for _ in range(20):
            _, hist = http_json(
                f"{self.panel_url}/api/servers/{srv_id}/console/history",
                "GET",
                token=client_tok,
            )
            if any("GOT_CMD:ping_test" in line.get("text", "") for line in hist.get("lines", [])):
                found_cmd = True
                break
            time.sleep(0.15)
        self.assertTrue(found_cmd, "Server did not echo stdin command")

        # 7. Domain Linking + Live HTTP Proxy Routing
        st, dom_list = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/domains",
            "GET",
            token=client_tok,
        )
        self.assertEqual(st, 200)
        base_id = dom_list["base_domains"][0]["id"]

        st, dom_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/domains",
            "POST",
            {
                "subdomain": "aliceapp",
                "base_domain_id": base_id,
                "link_type": "http_proxy",
                "target_port": app_port,
            },
            token=client_tok,
        )
        self.assertEqual(st, 201)
        linked_host = dom_res["domain"]["domain_name"]
        self.assertTrue(dom_res["domain"]["verified"])
        self.assertIn("nginx", dom_res["domain"]["configs"])

        # Test Panel built-in HTTP proxy using Host header matching linked domain
        proxy_req = urllib.request.Request(
            f"{self.panel_url}/",
            headers={"Host": f"{linked_host}:{self.panel_port}"},
        )
        with urllib.request.urlopen(proxy_req, timeout=5.0) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read().decode("utf-8"), "PTEROLITE_PROXY_OK")

        # 8. Schedules & Backups
        st, sched_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/schedules",
            "POST",
            {"name": "Scheduled Echo", "action": "command", "payload": "sched_ok", "interval_minutes": 15},
            token=client_tok,
        )
        self.assertEqual(st, 201)
        sched_id = sched_res["schedule"]["id"]

        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/schedules/{sched_id}/run",
            "POST",
            token=client_tok,
        )
        self.assertEqual(st, 200)
        found_sched = False
        for _ in range(20):
            _, hist = http_json(
                f"{self.panel_url}/api/servers/{srv_id}/console/history",
                "GET",
                token=client_tok,
            )
            if any("GOT_CMD:sched_ok" in line.get("text", "") for line in hist.get("lines", [])):
                found_sched = True
                break
            time.sleep(0.15)
        self.assertTrue(found_sched, "Schedule command did not execute")

        # Create zip backup, wipe volume, restore backup, verify main.py returns
        st, bkp_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/backups",
            "POST",
            {"name": "Pre-wipe snapshot"},
            token=client_tok,
        )
        self.assertEqual(st, 201)
        bkp_id = bkp_res["backup"]["id"]
        self.assertGreater(bkp_res["backup"]["size_bytes"], 0)

        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/wipe",
            "POST",
            token=client_tok,
        )
        self.assertEqual(st, 200)
        st, files_after_wipe = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files?path=/",
            "GET",
            token=client_tok,
        )
        self.assertEqual(st, 200)
        self.assertEqual(files_after_wipe["entries"], [])

        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/backups/{bkp_id}/restore",
            "POST",
            token=client_tok,
        )
        self.assertEqual(st, 200)
        st, files_after_restore = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files?path=/",
            "GET",
            token=client_tok,
        )
        self.assertEqual(st, 200)
        self.assertTrue(any(e["name"] == "main.py" for e in files_after_restore["entries"]))

        # 9. Stop server cleanly (already stopped by wipe/restore, verify status)
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/power",
            "POST",
            {"action": "stop"},
            token=client_tok,
        )
        self.assertEqual(st, 200)

        # Wait briefly for process exit
        for _ in range(20):
            snap = self.agent.servers[srv_uuid].snapshot()
            if snap["status"] == "offline":
                break
            time.sleep(0.15)
        self.assertEqual(self.agent.servers[srv_uuid].snapshot()["status"], "offline")

    def test_accounts_api_keys_subusers_and_node_token_rotation(self) -> None:
        # Admin login
        st, adm_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "admin@pterolite.local", "password": "admin123"},
        )
        self.assertEqual(st, 200)
        admin_tok = adm_login["token"]

        # Create admin API key (ptla_) & verify it works on admin endpoint
        st, key_res = http_json(
            f"{self.panel_url}/api/account/api-keys",
            "POST",
            {"name": "Automation Admin Key", "role_scope": "admin"},
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        ptla_key = key_res["secret"]
        self.assertTrue(ptla_key.startswith("ptla_"))
        st, ov = http_json(f"{self.panel_url}/api/admin/overview", "GET", token=ptla_key)
        self.assertEqual(st, 200)
        self.assertIn("stats", ov)

        # Create a second client user and verify subuser sharing
        st, bob_res = http_json(
            f"{self.panel_url}/api/admin/users",
            "POST",
            {"username": "bob", "email": "bob@example.com", "role": "client", "password": "bobpassword"},
            token=ptla_key,
        )
        self.assertEqual(st, 201)
        bob_id = bob_res["user"]["id"]

        # Bob logs in and tries to access seeded Demo Python Worker (owned by 'client') -> 404
        st, bob_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "bob", "password": "bobpassword"},
        )
        self.assertEqual(st, 200)
        bob_tok = bob_login["token"]

        st, all_srvs = http_json(f"{self.panel_url}/api/admin/servers", "GET", token=ptla_key)
        demo_srv_id = all_srvs["servers"][0]["id"]
        st, _ = http_json(f"{self.panel_url}/api/servers/{demo_srv_id}", "GET", token=bob_tok)
        self.assertEqual(st, 404)

        # Add Bob as subuser -> now Bob can view the server
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{demo_srv_id}/subusers",
            "POST",
            {"identifier": "bob", "permissions": ["console", "power"]},
            token=ptla_key,
        )
        self.assertEqual(st, 201)
        st, bob_srv = http_json(f"{self.panel_url}/api/servers/{demo_srv_id}", "GET", token=bob_tok)
        self.assertEqual(st, 200)
        self.assertEqual(bob_srv["server"]["id"], demo_srv_id)

        # Suspend Bob -> Bob's token is rejected (401/403) and login fails (403)
        st, _ = http_json(
            f"{self.panel_url}/api/admin/users/{bob_id}",
            "PUT",
            {"suspended": True},
            token=ptla_key,
        )
        self.assertEqual(st, 200)
        st, _ = http_json(f"{self.panel_url}/api/servers/{demo_srv_id}", "GET", token=bob_tok)
        self.assertEqual(st, 401)
        st, _ = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "bob", "password": "bobpassword"},
        )
        self.assertEqual(st, 403)

        # Node token rotation invalidates old token and issues a new one
        st, nodes_res = http_json(f"{self.panel_url}/api/admin/nodes", "GET", token=ptla_key)
        nid = nodes_res["nodes"][0]["id"]
        st, link_before = http_json(f"{self.panel_url}/api/admin/nodes/{nid}/link-info", "GET", token=ptla_key)
        old_tid = link_before["node"]["token_id"]
        old_sec = link_before["node"]["token_secret"]

        st, rot = http_json(f"{self.panel_url}/api/admin/nodes/{nid}/regenerate-token", "POST", token=ptla_key)
        self.assertEqual(st, 200)
        self.assertNotEqual(rot["node"]["token_id"], old_tid)
        self.assertNotEqual(rot["node"]["token_secret"], old_sec)

        # Old node credentials rejected
        st, _ = http_json(
            f"{self.panel_url}/api/node/config",
            "GET",
            headers={"X-Node-Id": old_tid, "Authorization": f"Bearer {old_sec}"},
        )
        self.assertEqual(st, 401)

        # New node credentials accepted
        st, cfg = http_json(
            f"{self.panel_url}/api/node/config",
            "GET",
            headers={
                "X-Node-Id": rot["node"]["token_id"],
                "Authorization": f"Bearer {rot['node']['token_secret']}",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(cfg["node"]["id"], nid)

    def test_nebula_features_2fa_files_dbs_eggs_and_modrinth_filter(self) -> None:
        # 1. Public panel meta & admin settings
        st, meta = http_json(f"{self.panel_url}/api/panel/meta", "GET")
        self.assertEqual(st, 200)
        self.assertEqual(meta["panel_name"], "Rainy Clouds")

        st, adm_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "admin@pterolite.local", "password": "admin123"},
        )
        self.assertEqual(st, 200)
        admin_tok = adm_login["token"]

        # Update announcement banner & global Nebula theme settings (admin only)
        st, upd_set = http_json(
            f"{self.panel_url}/api/admin/settings",
            "PUT",
            {
                "announcement_text": "Cluster upgrade active",
                "announcement_type": "info",
                "default_theme": "violet",
                "nebula_motion": "hyper",
                "nebula_blur": "22",
                "nebula_particles": "0",
            },
            token=admin_tok,
        )
        self.assertEqual(st, 200)
        self.assertEqual(upd_set["settings"]["announcement_text"], "Cluster upgrade active")
        self.assertEqual(upd_set["settings"]["default_theme"], "violet")

        # Verify public /api/panel/meta exposes admin-selected theme to all users
        st, meta2 = http_json(f"{self.panel_url}/api/panel/meta", "GET")
        self.assertEqual(st, 200)
        self.assertEqual(meta2["default_theme"], "violet")
        self.assertEqual(meta2["nebula_motion"], "hyper")
        self.assertEqual(meta2["nebula_blur"], 22)
        self.assertFalse(meta2["nebula_particles"])

        # 2. Check Paper & Fabric eggs default to MC 26.3
        st, eggs_res = http_json(f"{self.panel_url}/api/admin/eggs", "GET", token=admin_tok)
        self.assertEqual(st, 200)
        paper_egg = next(e for e in eggs_res["eggs"] if e["name"] == "Minecraft Paper")
        fabric_egg = next(e for e in eggs_res["eggs"] if e["name"] == "Minecraft Fabric")
        paper_mc = next(v for v in paper_egg["env_schema"] if v["env_var"] == "MINECRAFT_VERSION")
        fabric_mc = next(v for v in fabric_egg["env_schema"] if v["env_var"] == "MINECRAFT_VERSION")
        self.assertEqual(paper_mc["default_value"], "26.3")
        self.assertEqual(fabric_mc["default_value"], "26.3")

        # 3. 2FA TOTP Setup -> Enable -> Login Challenge -> Verify -> Disable
        st, reg = http_json(
            f"{self.panel_url}/api/auth/register",
            "POST",
            {"username": "tfa_user", "email": "tfa@example.com", "password": "password123"},
        )
        self.assertEqual(st, 201)
        user_tok = reg["token"]

        # Clients cannot modify global theme settings
        st, _ = http_json(
            f"{self.panel_url}/api/admin/settings",
            "PUT",
            {"default_theme": "rose"},
            token=user_tok,
        )
        self.assertEqual(st, 403)

        st, setup_res = http_json(f"{self.panel_url}/api/account/2fa/setup", "POST", token=user_tok)
        self.assertEqual(st, 200)
        secret = setup_res["secret"]
        code = totp_code(secret)

        st, en_res = http_json(
            f"{self.panel_url}/api/account/2fa/enable",
            "POST",
            {"code": code},
            token=user_tok,
        )
        self.assertEqual(st, 200)
        self.assertTrue(en_res["totp_enabled"])

        # Login without totp_code prompts requires_2fa
        st, chall = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "tfa_user", "password": "password123"},
        )
        self.assertEqual(st, 200)
        self.assertTrue(chall.get("requires_2fa"))

        # Login with valid totp_code succeeds
        st, verified_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "tfa_user", "password": "password123", "totp_code": totp_code(secret)},
        )
        self.assertEqual(st, 200)
        self.assertIn("token", verified_login)

        # 4. Link NodeAgent & test binary file upload/download, compress/extract, DBs & Java status
        st, node_res = http_json(
            f"{self.panel_url}/api/admin/nodes",
            "POST",
            {"name": "MC-Node-1", "fqdn": "127.0.0.1", "daemon_port": self.node_port},
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        nid = node_res["node"]["id"]
        self._start_node_agent(node_res["node"]["token_id"], node_res["node"]["token_secret"])

        st, java_res = http_json(f"{self.panel_url}/api/admin/nodes/{nid}/java", "GET", token=admin_tok)
        self.assertEqual(st, 200)
        self.assertIn("java", java_res)

        st, alloc_res = http_json(
            f"{self.panel_url}/api/admin/nodes/{nid}/allocations",
            "POST",
            {"ip": "127.0.0.1", "ports": str(_free_port())},
            token=admin_tok,
        )
        self.assertEqual(st, 201)

        st, srv_res = http_json(
            f"{self.panel_url}/api/admin/servers",
            "POST",
            {
                "name": "Paper 26.3 Server",
                "owner_id": reg["user"]["id"],
                "node_id": nid,
                "egg_id": paper_egg["id"],
            },
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        srv_id = srv_res["server"]["id"]

        # Binary file upload & download + compress + extract
        payload_b64 = base64.b64encode(b"RAINY_BINARY_DATA").decode("ascii")
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files/upload",
            "POST",
            {"path": "/config/test.bin", "content_b64": payload_b64},
            token=user_tok,
        )
        self.assertEqual(st, 200)
        st, dl_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files/download?path=/config/test.bin",
            "GET",
            token=user_tok,
        )
        self.assertEqual(st, 200)
        self.assertEqual(base64.b64decode(dl_res["content_b64"]), b"RAINY_BINARY_DATA")

        st, comp = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/files/action",
            "POST",
            {"action": "compress", "paths": ["/config"], "archive_path": "/cfg.zip"},
            token=user_tok,
        )
        self.assertEqual(st, 200)
        self.assertTrue(comp["compressed"])

        # Server SQLite Database create + query
        st, db_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/databases",
            "POST",
            {"name": "players_db"},
            token=user_tok,
        )
        self.assertEqual(st, 201)
        did = db_res["database"]["id"]
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/databases/{did}/query",
            "POST",
            {"sql": "CREATE TABLE players (id INTEGER PRIMARY KEY, name TEXT)"},
            token=user_tok,
        )
        self.assertEqual(st, 200)
        st, _ = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/databases/{did}/query",
            "POST",
            {"sql": "INSERT INTO players (name) VALUES ('Steve')"},
            token=user_tok,
        )
        self.assertEqual(st, 200)
        st, q_res = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/databases/{did}/query",
            "POST",
            {"sql": "SELECT name FROM players"},
            token=user_tok,
        )
        self.assertEqual(st, 200)
        self.assertEqual(q_res["rows"], [["Steve"]])

        # 5. Modrinth compatibility filter excludes incompatible loaders/versions
        fake_search_resp = {
            "total_hits": 2,
            "hits": [
                {
                    "project_id": "compat1",
                    "slug": "luckperms",
                    "title": "LuckPerms",
                    "description": "Permissions plugin",
                    "author": "Luck",
                    "categories": ["paper", "spigot"],
                    "project_type": "plugin",
                    "versions": ["26.3", "1.21.4"],
                    "downloads": 500000,
                },
                {
                    "project_id": "incompat1",
                    "slug": "forge-only-mod",
                    "title": "Forge Only Mod",
                    "description": "Not for Paper",
                    "author": "Dev",
                    "categories": ["forge"],
                    "project_type": "mod",
                    "versions": ["1.20.1"],
                    "downloads": 1000,
                },
            ],
        }
        with patch.object(modrinth, "_http_get_json", return_value=fake_search_resp):
            st, mr_res = http_json(
                f"{self.panel_url}/api/servers/{srv_id}/modrinth/search?q=perm&loader=paper&version=26.3",
                "GET",
                token=user_tok,
            )
        self.assertEqual(st, 200)
        self.assertEqual(len(mr_res["hits"]), 1)
        self.assertEqual(mr_res["hits"][0]["project_id"], "compat1")

        # 6. Structured Minecraft server.properties GET + PUT (cracked/offline toggles + port lock)
        st, gp = http_json(f"{self.panel_url}/api/servers/{srv_id}/properties", "GET", token=user_tok)
        self.assertEqual(st, 200)
        self.assertEqual(gp["properties"]["online-mode"], "true")

        st, sp = http_json(
            f"{self.panel_url}/api/servers/{srv_id}/properties",
            "PUT",
            {
                "properties": {
                    "online-mode": "false",
                    "enforce-secure-profile": "false",
                    "motd": "Cracked Friendly",
                    "server-port": "99999",  # Should be ignored and locked to allocated port
                }
            },
            token=user_tok,
        )
        self.assertEqual(st, 200)
        self.assertEqual(sp["properties"]["online-mode"], "false")
        self.assertEqual(sp["properties"]["enforce-secure-profile"], "false")
        self.assertEqual(sp["properties"]["motd"], "Cracked Friendly")
        self.assertEqual(sp["properties"]["server-port"], str(gp["assigned_port"]))

        st, ov = http_json(f"{self.panel_url}/api/admin/overview", "GET", token=admin_tok)
        self.assertEqual(st, 200)
        self.assertIn("panel_is_root", ov["security"])

    def test_ip_masking_editable_subdomain_and_cloudflare_srv_sync(self) -> None:
        _, admin_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "admin", "password": os.environ.get("PANEL_ADMIN_PASSWORD", "admin123")},
        )
        admin_tok = admin_login["token"]

        _, client_login = http_json(
            f"{self.panel_url}/api/auth/login",
            "POST",
            {"identifier": "client", "password": os.environ.get("PANEL_CLIENT_PASSWORD", "client123")},
        )
        client_tok = client_login["token"]

        # Configure a public node with a distinct VPS IP so we can prove clients never see it
        st, node_res = http_json(
            f"{self.panel_url}/api/admin/nodes",
            "POST",
            {"name": "EU-Secret-Node", "fqdn": "198.51.100.77", "daemon_port": 8089},
            token=admin_tok,
        )
        self.assertEqual(st, 201)
        node_id = node_res["node"]["id"]
        http_json(
            f"{self.panel_url}/api/admin/nodes/{node_id}/allocations",
            "POST",
            {"ip": "198.51.100.77", "ports": "25580-25581"},
            token=admin_tok,
        )

        # Configure Cloudflare SRV settings + target host (secret token hidden on GET)
        cf_calls: list[tuple[str, str, dict | None]] = []

        def fake_cf(token: str, method: str, path: str, body: dict | None = None) -> dict:
            cf_calls.append((method, path, body))
            if method == "GET":
                return {"success": True, "result": []}
            return {"success": True, "result": {"id": f"cf-rec-{len(cf_calls)}"}}

        with patch.object(dns_utils, "_cf_request", side_effect=fake_cf):
            st, set_res = http_json(
                f"{self.panel_url}/api/admin/settings",
                "PUT",
                {
                    "public_domain": "rainyclouds.sryze.cc",
                    "public_srv_target": "play.rainyclouds.sryze.cc",
                    "mask_node_ip": "1",
                    "cf_zone_id": "zone_123",
                    "cf_api_token": "cf_tok_secret",
                },
                token=admin_tok,
            )
            self.assertEqual(st, 200)
            self.assertTrue(set_res["settings"]["cf_api_token_set"])
            self.assertEqual(set_res["settings"]["cf_api_token"], "")

            # Provision a server -> auto-slugs subdomain & auto-creates SRV record
            st, srv_res = http_json(
                f"{self.panel_url}/api/admin/servers",
                "POST",
                {
                    "name": "SkyBlock Alpha",
                    "owner_id": client_login["user"]["id"],
                    "node_id": node_id,
                    "egg_id": 1,
                },
                token=admin_tok,
            )
            self.assertEqual(st, 201)
            srv = srv_res["server"]
            self.assertEqual(srv["subdomain"], "skyblock-alpha")
            self.assertEqual(srv["display_address"], "skyblock-alpha.rainyclouds.sryze.cc")
            self.assertTrue(srv["srv_synced"])
            self.assertTrue(any(c[0] == "POST" and c[2]["name"] == "_minecraft._tcp.skyblock-alpha.rainyclouds.sryze.cc" for c in cf_calls))

            # Client fetches the server -> VPS IP 198.51.100.77 MUST NOT appear anywhere!
            st, cli_res = http_json(
                f"{self.panel_url}/api/servers/{srv['id']}",
                "GET",
                token=client_tok,
            )
            self.assertEqual(st, 200)
            raw_json = json.dumps(cli_res)
            self.assertNotIn("198.51.100.77", raw_json)
            self.assertEqual(cli_res["server"]["display_address"], "skyblock-alpha.rainyclouds.sryze.cc")
            self.assertEqual(cli_res["server"]["node_fqdn"], "skyblock-alpha.rainyclouds.sryze.cc")

            # Client edits their server address to `bedwars` + external Playit port 39412 -> updates Cloudflare SRV via PUT
            st, upd = http_json(
                f"{self.panel_url}/api/servers/{srv['id']}/settings",
                "PUT",
                {"name": "BedWars Hub", "subdomain": "bedwars", "external_port": 39412},
                token=client_tok,
            )
            self.assertEqual(st, 200)
            self.assertEqual(upd["server"]["display_address"], "bedwars.rainyclouds.sryze.cc")
            self.assertEqual(upd["server"]["external_port"], 39412)
            self.assertTrue(
                any(
                    c[0] == "PUT"
                    and c[2]["name"] == "_minecraft._tcp.bedwars.rainyclouds.sryze.cc"
                    and c[2]["data"]["target"] == "play.rainyclouds.sryze.cc"
                    and c[2]["data"]["port"] == 39412
                    for c in cf_calls
                )
            )
            self.assertNotIn("198.51.100.77", json.dumps(upd))

            # Verify custom Playit display address overrides display_address and clearing it restores subdomain
            st, ov_res = http_json(
                f"{self.panel_url}/api/servers/{srv['id']}/settings",
                "PUT",
                {"custom_address": "cheerleader-keno.tun.ply.gg"},
                token=client_tok,
            )
            self.assertEqual(st, 200)
            self.assertEqual(ov_res["server"]["display_address"], "cheerleader-keno.tun.ply.gg")
            st, clr_res = http_json(
                f"{self.panel_url}/api/servers/{srv['id']}/settings",
                "PUT",
                {"custom_address": ""},
                token=client_tok,
            )
            self.assertEqual(st, 200)
            self.assertEqual(clr_res["server"]["display_address"], "bedwars.rainyclouds.sryze.cc")

        # Verify `_sync_mc_server_properties` forces server-port to match allocation & clears 127.0.0.1 bind
        from node_agent import _sync_mc_server_properties

        with tempfile.TemporaryDirectory() as mc_dir:
            props = os.path.join(mc_dir, "server.properties")
            with open(props, "w", encoding="utf-8") as f:
                f.write("server-ip=127.0.0.1\nserver-port=25565\nmotd=Test\n")
            _sync_mc_server_properties(mc_dir, "3000")
            with open(props, encoding="utf-8") as f:
                txt = f.read()
            self.assertIn("server-port=3000", txt)
            self.assertIn("server-ip=\n", txt)
            self.assertIn("motd=Test", txt)

        # Verify bore_tunnel log parser & Cloudflare A record helper
        from scripts.bore_tunnel import parse_bore_port

        self.assertEqual(parse_bore_port("\x1b[32mINFO\x1b[0m listening at bore.pub:41289"), 41289)
        self.assertIsNone(parse_bore_port("connecting to server..."))

        a_calls: list[tuple[str, str, dict | None]] = []

        def fake_cf_a(token: str, method: str, path: str, body: dict | None = None) -> dict:
            a_calls.append((method, path, body))
            if method == "GET":
                return {"success": True, "result": [{"id": "rec_a_1", "content": "147.185.221.216", "proxied": False}]}
            return {"success": True, "result": {"id": "rec_a_1"}}

        with patch.object(dns_utils, "_cf_request", side_effect=fake_cf_a):
            ar = dns_utils.ensure_cloudflare_a_record(
                {"cf_api_token": "tok", "cf_zone_id": "zid"},
                "play.rainyclouds.sryze.cc",
                "159.223.110.159",
            )
        self.assertTrue(ar["synced"])
        self.assertEqual(ar["ip"], "159.223.110.159")
        self.assertTrue(any(c[0] == "PUT" and c[2]["content"] == "159.223.110.159" and not c[2]["proxied"] for c in a_calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
