"""End-to-end integration tests for PteroLite Panel + NodeAgent."""

from __future__ import annotations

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

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
