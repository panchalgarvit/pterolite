"""Panel-to-Node HTTP client and real-time SSE console/telemetry hub."""

from __future__ import annotations

import json
import queue
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from typing import Any


class ConsoleHub:
    """In-memory ring buffer + SSE pub/sub broker keyed by server UUID."""

    def __init__(self, max_lines: int = 500) -> None:
        self._max_lines = max_lines
        self._lock = threading.RLock()
        self._buffers: dict[str, deque[dict[str, Any]]] = {}
        self._subscribers: dict[str, set[queue.Queue[dict[str, Any]]]] = {}

    def publish(self, server_uuid: str, event_type: str, payload: Any) -> None:
        msg = {"type": event_type, "data": payload}
        with self._lock:
            if event_type == "log":
                buf = self._buffers.setdefault(server_uuid, deque(maxlen=self._max_lines))
                buf.append(payload)
            subs = list(self._subscribers.get(server_uuid, ()))
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                except Exception:
                    pass

    def subscribe(self, server_uuid: str) -> tuple[list[dict[str, Any]], queue.Queue[dict[str, Any]]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=250)
        with self._lock:
            history = list(self._buffers.get(server_uuid, ()))
            self._subscribers.setdefault(server_uuid, set()).add(q)
        return history, q

    def unsubscribe(self, server_uuid: str, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(server_uuid)
            if subs:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(server_uuid, None)

    def get_history(self, server_uuid: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._buffers.get(server_uuid, ()))


class NodeClientError(Exception):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def node_base_url(node: dict[str, Any]) -> str:
    scheme = node.get("scheme") or node.get("node_scheme") or "http"
    fqdn = node.get("fqdn") or node.get("node_fqdn")
    port = node.get("daemon_port") or node.get("node_daemon_port") or 8085
    return f"{scheme}://{fqdn}:{int(port)}"


def call_node(
    node: dict[str, Any],
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send an authenticated JSON request from the Panel to a linked Node daemon."""
    base = node_base_url(node)
    url = f"{base}{path}"
    token_id = node.get("token_id") or node.get("node_token_id")
    token_secret = node.get("token_secret") or node.get("node_token_secret")

    data_bytes = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {token_secret}",
        "X-Node-Id": str(token_id),
        "Accept": "application/json",
    }
    if data_bytes is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {"ok": True}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(raw)
            msg = err_json.get("error", raw)
        except Exception:
            msg = raw or str(exc)
        raise NodeClientError(f"Node returned HTTP {exc.code}: {msg}", status_code=exc.code) from exc
    except urllib.error.URLError as exc:
        raise NodeClientError(
            f"Node unreachable at {base} ({exc.reason}). Ensure node_agent.py is running and linked.",
            status_code=503,
        ) from exc
    except Exception as exc:
        raise NodeClientError(f"Node communication error: {exc}", status_code=502) from exc
