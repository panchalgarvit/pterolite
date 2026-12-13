"""PteroLite Node Agent (Wings-style lightweight daemon).

Runs on any machine (local or remote), connects to the PteroLite Panel with a
node token, reports live OS telemetry, streams server console output, and
manages isolated server processes and file volumes.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import glob
import hmac
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

try:
    from app.privdrop import drop_root_privileges, get_process_identity
except ImportError:
    def get_process_identity() -> dict[str, Any]:
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        return {"is_root": is_root, "username": "root" if is_root else os.environ.get("USER", "user")}

    def drop_root_privileges(target_user: str | None = None, writable_paths: Any = ()) -> dict[str, Any]:
        return get_process_identity()


def utc_now() -> int:
    return int(time.time())


# ----------------------------------------------------------------------
# Zero-dependency Cross-platform Telemetry (Windows & Linux)
# ----------------------------------------------------------------------
def _get_memory_mb() -> tuple[int, int]:
    """Return (used_mb, total_mb) on Windows or Linux."""
    if os.name == "nt":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total = int(stat.ullTotalPhys // (1024 * 1024))
                avail = int(stat.ullAvailPhys // (1024 * 1024))
                return max(0, total - avail), total
        except Exception:
            pass
    else:
        try:
            meminfo: dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        val = parts[1].strip().split()[0]
                        meminfo[parts[0]] = int(val)
            total = meminfo.get("MemTotal", 0) // 1024
            avail = meminfo.get("MemAvailable", meminfo.get("MemFree", 0)) // 1024
            if total > 0:
                return max(0, total - avail), total
        except Exception:
            pass
    return 0, 0


class CpuSampler:
    """Computes host CPU % across intervals without external packages."""

    def __init__(self) -> None:
        self._prev: tuple[int, int] | None = None

    def sample(self) -> float:
        cur = self._read_times()
        if cur is None:
            return 0.0
        if self._prev is None:
            self._prev = cur
            return 0.0
        idle_delta = cur[0] - self._prev[0]
        total_delta = cur[1] - self._prev[1]
        self._prev = cur
        if total_delta <= 0:
            return 0.0
        busy = max(0.0, (total_delta - idle_delta) / total_delta * 100.0)
        return round(min(100.0, busy), 1)

    @staticmethod
    def _read_times() -> tuple[int, int] | None:
        if os.name == "nt":
            try:
                class FILETIME(ctypes.Structure):
                    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

                idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
                if ctypes.windll.kernel32.GetSystemTimes(
                    ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
                ):
                    def to_int(ft: FILETIME) -> int:
                        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

                    i = to_int(idle)
                    k = to_int(kernel)
                    u = to_int(user)
                    return i, k + u
            except Exception:
                return None
        else:
            try:
                with open("/proc/stat", "r", encoding="utf-8") as f:
                    first = f.readline().split()
                if first and first[0] == "cpu":
                    nums = [int(x) for x in first[1:]]
                    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
                    return idle, sum(nums)
            except Exception:
                return None
        return None


def _parse_java_major(ver_line: str) -> int:
    m = re.search(r'"(\d+)(?:\.(\d+))?', ver_line)
    if not m:
        return 0
    first = int(m.group(1))
    if first == 1 and m.group(2):
        return int(m.group(2))
    return first


def _detect_java(volumes_dir: str | None = None) -> dict[str, Any]:
    """Locate the highest-version working Java runtime and parse its major version."""
    candidates: list[str] = []
    exe_name = "java.exe" if os.name == "nt" else "java"

    if volumes_dir:
        candidates.extend(sorted(glob.glob(os.path.join(volumes_dir, "_java", "*", "bin", exe_name)), reverse=True))
    candidates.extend(sorted(glob.glob(os.path.join("/opt/rainy-java", "*", "bin", exe_name)), reverse=True))

    which_java = shutil.which("java")
    if which_java:
        candidates.append(which_java)

    if os.name == "nt":
        for pat in (
            r"C:\Program Files\Java\*\bin\java.exe",
            r"C:\Program Files\Eclipse Adoptium\*\bin\java.exe",
            r"C:\Program Files\Microsoft\*\bin\java.exe",
            r"C:\Program Files\Zulu\*\bin\java.exe",
        ):
            candidates.extend(sorted(glob.glob(pat), reverse=True))
    else:
        for pat in (
            "/usr/lib/jvm/*/bin/java",
            "/usr/lib/jvm/default-java/bin/java",
            "/opt/java/*/bin/java",
        ):
            candidates.extend(sorted(glob.glob(pat), reverse=True))

    seen: set[str] = set()
    best: dict[str, Any] | None = None
    for cand in candidates:
        real = os.path.realpath(cand)
        if real in seen or not os.path.isfile(real):
            continue
        seen.add(real)
        try:
            proc = subprocess.run(
                [real, "-version"],
                capture_output=True,
                text=True,
                timeout=4.0,
            )
            if proc.returncode == 0:
                out = (proc.stderr or proc.stdout or "").strip().splitlines()
                ver_line = out[0] if out else "Java detected"
                major = _parse_java_major(ver_line)
                info = {"installed": True, "path": real, "version": ver_line, "major": major}
                if best is None or major > best["major"]:
                    best = info
        except Exception:
            continue
    return best if best else {"installed": False, "path": "", "version": "", "major": 0}


def _install_java(volumes_dir: str = "./volumes", target_major: int = 25) -> tuple[bool, str]:
    """Download and extract Eclipse Temurin Java 25 JRE via Adoptium API."""
    existing = _detect_java(volumes_dir)
    if existing["installed"] and existing["major"] >= target_major:
        return True, f"Java {existing['major']} is already installed: {existing['version']} ({existing['path']})"

    mach = platform.machine().lower()
    arch = "aarch64" if mach in ("aarch64", "arm64") else "x64"
    if os.name == "nt":
        os_name = "windows"
    elif os.path.isfile("/etc/alpine-release"):
        os_name = "alpine-linux"
    else:
        os_name = "linux"

    api_url = (
        f"https://api.adoptium.net/v3/assets/latest/{target_major}/hotspot"
        f"?architecture={arch}&image_type=jre&os={os_name}"
    )
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": "RainyCloudsNodeAgent/2.0"})
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            assets = json.loads(resp.read().decode("utf-8"))
        if not assets:
            return False, f"No Temurin Java {target_major} JRE asset found for {os_name}/{arch}."
        pkg = assets[0]["binary"]["package"]
        dl_url = pkg["link"]
        pkg_name = pkg["name"]
    except Exception as exc:
        return False, f"Adoptium lookup failed: {exc}"

    java_root = os.path.abspath(os.path.join(volumes_dir, "_java"))
    os.makedirs(java_root, exist_ok=True)
    archive_path = os.path.join(java_root, pkg_name)
    extract_tmp = os.path.join(java_root, f"_tmp_{target_major}")
    target_dir = os.path.join(java_root, f"temurin-{target_major}")

    try:
        dl_req = urllib.request.Request(dl_url, headers={"User-Agent": "RainyCloudsNodeAgent/2.0"})
        with urllib.request.urlopen(dl_req, timeout=180.0) as resp, open(archive_path, "wb") as out_f:
            shutil.copyfileobj(resp, out_f)

        if os.path.isdir(extract_tmp):
            shutil.rmtree(extract_tmp, ignore_errors=True)
        os.makedirs(extract_tmp, exist_ok=True)

        if pkg_name.endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zf:
                zf.extractall(extract_tmp)
        else:
            with tarfile.open(archive_path, "r:gz") as tf:
                tf.extractall(extract_tmp)

        subdirs = [os.path.join(extract_tmp, d) for d in os.listdir(extract_tmp) if os.path.isdir(os.path.join(extract_tmp, d))]
        src_dir = subdirs[0] if len(subdirs) == 1 else extract_tmp

        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir, ignore_errors=True)
        shutil.move(src_dir, target_dir)
        if os.path.isdir(extract_tmp):
            shutil.rmtree(extract_tmp, ignore_errors=True)
        if os.path.isfile(archive_path):
            os.remove(archive_path)

        exe_name = "java.exe" if os.name == "nt" else "java"
        java_bin = os.path.join(target_dir, "bin", exe_name)
        if os.name != "nt" and os.path.isfile(java_bin):
            os.chmod(java_bin, 0o755)
        # Also refresh /usr/local/bin/java symlink on Linux if writable so `java` works in shell too
        if os.name != "nt" and os.path.isfile(java_bin):
            try:
                if os.path.islink("/usr/local/bin/java") or not os.path.exists("/usr/local/bin/java"):
                    if os.path.islink("/usr/local/bin/java"):
                        os.unlink("/usr/local/bin/java")
                    os.symlink(java_bin, "/usr/local/bin/java")
            except Exception:
                pass
    except Exception as exc:
        return False, f"Temurin Java {target_major} install failed: {exc}"

    after = _detect_java(volumes_dir)
    if after["installed"] and after["major"] >= target_major:
        return True, f"Installed {after['version']} at {after['path']}"
    return False, f"Extracted Java {target_major} but verification failed ({after})."


def _sync_mc_server_properties(volume_dir: str, port_str: str) -> None:
    """Ensure Minecraft `server.properties` binds `0.0.0.0` on its assigned `SERVER_PORT`."""
    try:
        port = int(str(port_str).strip())
    except ValueError:
        return
    if port < 1 or port > 65535:
        return
    props_path = os.path.join(volume_dir, "server.properties")
    lines: list[str] = []
    if os.path.isfile(props_path):
        with open(props_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    out: list[str] = []
    saw_port = False
    saw_ip = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("server-port="):
            out.append(f"server-port={port}")
            saw_port = True
        elif stripped.startswith("server-ip="):
            out.append("server-ip=")
            saw_ip = True
        else:
            out.append(line)
    if not saw_ip:
        out.append("server-ip=")
    if not saw_port:
        out.append(f"server-port={port}")
    with open(props_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")


# ----------------------------------------------------------------------
# Managed Server Process Instance
# ----------------------------------------------------------------------
class ManagedServer:
    def __init__(self, uuid: str, volume_dir: str, agent: NodeAgent) -> None:
        self.uuid = uuid
        self.volume_dir = volume_dir
        self.agent = agent
        self.lock = threading.RLock()
        self.proc: subprocess.Popen[str] | None = None
        self.status: str = "offline"
        self.started_at: int | None = None
        self.stop_command: str = "__SIGINT__"
        self.config: dict[str, Any] = {}
        self._last_cpu_sample: tuple[float, float] | None = None
        os.makedirs(self.volume_dir, exist_ok=True)

    def start(self, server_cfg: dict[str, Any]) -> str:
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                return "running"
            self.config = server_cfg
            self.stop_command = str(server_cfg.get("stop_command") or "__SIGINT__")
            cmd_str = str(server_cfg.get("startup_command") or "").strip()
            if not cmd_str:
                raise ValueError("Startup command is empty")

            os.makedirs(self.volume_dir, exist_ok=True)
            child_env = {
                "PATH": os.environ.get("PATH", ""),
                "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                "COMSPEC": os.environ.get("COMSPEC", ""),
                "TEMP": os.environ.get("TEMP", ""),
                "TMP": os.environ.get("TMP", ""),
                "HOME": self.volume_dir,
            }
            for k, v in (server_cfg.get("env") or {}).items():
                child_env[str(k)] = str(v)

            args = shlex.split(cmd_str, posix=(os.name != "nt"))
            if os.name == "nt":
                # Strip outer quotes if shlex preserved them on Windows
                args = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a for a in args]

            if args and os.path.basename(args[0]).lower() in ("java", "java.exe"):
                java_info = _detect_java(self.agent.volumes_dir)
                if not java_info["installed"]:
                    raise RuntimeError(
                        "Java is not installed on this node. Use 'Fix / Install Java 25' in the panel first."
                    )
                java_bin = os.path.dirname(java_info["path"])
                child_env["PATH"] = java_bin + os.pathsep + child_env["PATH"]
                args[0] = java_info["path"]
                if child_env.get("SERVER_PORT"):
                    _sync_mc_server_properties(self.volume_dir, child_env["SERVER_PORT"])

            self.status = "starting"
            self.started_at = utc_now()
            self.agent.push_log(
                self.uuid,
                {"ts": utc_now(), "stream": "daemon", "text": f"[Daemon] Starting: {cmd_str}"},
            )

            try:
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
                self.proc = subprocess.Popen(
                    args,
                    cwd=self.volume_dir,
                    env=child_env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creationflags,
                    start_new_session=(os.name != "nt"),
                )
            except Exception as exc:
                self.proc = None
                self.status = "offline"
                self.started_at = None
                self.agent.push_log(
                    self.uuid,
                    {"ts": utc_now(), "stream": "stderr", "text": f"[Daemon] Launch failed: {exc}"},
                )
                raise

            self.status = "running"
            threading.Thread(
                target=self._stream_output,
                args=(self.proc,),
                name=f"srv-io-{self.uuid[:8]}",
                daemon=True,
            ).start()
            return self.status

    def _stream_output(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for line in iter(proc.stdout.readline, ""):
                text = line.rstrip("\r\n")
                self.agent.push_log(
                    self.uuid,
                    {"ts": utc_now(), "stream": "stdout", "text": text},
                )
        except Exception:
            pass
        finally:
            code = proc.wait()
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            with self.lock:
                if self.proc is proc:
                    self.proc = None
                    self.status = "offline"
                    self.started_at = None
            self.agent.push_log(
                self.uuid,
                {"ts": utc_now(), "stream": "daemon", "text": f"[Daemon] Process exited with code {code}."},
            )
            self.agent.send_heartbeat_async()

    def send_command(self, command: str) -> None:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None or self.proc.stdin is None:
                raise RuntimeError("Server is not running")
            self.proc.stdin.write(command.rstrip("\r\n") + "\n")
            self.proc.stdin.flush()

    def stop(self) -> str:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self.status = "offline"
                self.proc = None
                return "offline"
            proc = self.proc
            self.status = "stopping"
            stop_cmd = self.stop_command

        self.agent.push_log(
            self.uuid,
            {"ts": utc_now(), "stream": "daemon", "text": "[Daemon] Stopping server gracefully..."},
        )
        try:
            if stop_cmd and stop_cmd != "__SIGINT__" and proc.stdin is not None:
                proc.stdin.write(stop_cmd + "\n")
                proc.stdin.flush()
            else:
                if os.name == "nt":
                    proc.terminate()
                else:
                    proc.send_signal(signal.SIGINT)
        except Exception:
            pass

        def _wait_then_kill() -> None:
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass

        threading.Thread(target=_wait_then_kill, daemon=True).start()
        return "stopping"

    def kill(self) -> str:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self.status = "offline"
                self.proc = None
                return "offline"
            proc = self.proc
        self.agent.push_log(
            self.uuid,
            {"ts": utc_now(), "stream": "daemon", "text": "[Daemon] Force killing process."},
        )
        try:
            if os.name != "nt" and hasattr(os, "killpg"):
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        with self.lock:
            self.proc = None
            self.status = "offline"
            self.started_at = None
        return "offline"

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            alive = self.proc is not None and self.proc.poll() is None
            if not alive and self.status == "running":
                self.status = "offline"
                self.proc = None
                self.started_at = None
            uptime = (utc_now() - self.started_at) if (alive and self.started_at) else 0
            mem_mb = _get_proc_memory_mb(self.proc.pid) if (alive and self.proc) else 0.0
            cpu_pct = 0.0
            if alive and self.proc:
                now_t = time.monotonic()
                proc_t = _get_proc_cpu_seconds(self.proc.pid)
                if proc_t is not None and self._last_cpu_sample is not None:
                    prev_t, prev_proc_t = self._last_cpu_sample
                    dt = now_t - prev_t
                    if dt > 0.05:
                        cpu_pct = round(max(0.0, min(100.0 * (os.cpu_count() or 1), ((proc_t - prev_proc_t) / dt) * 100.0)), 1)
                if proc_t is not None:
                    self._last_cpu_sample = (now_t, proc_t)
            else:
                self._last_cpu_sample = None
            return {
                "status": self.status,
                "stats": {
                    "pid": self.proc.pid if alive and self.proc else None,
                    "uptime_seconds": uptime,
                    "memory_mb": mem_mb,
                    "cpu_percent": cpu_pct,
                },
            }


def _get_proc_cpu_seconds(pid: int) -> float | None:
    """Return total user+kernel CPU seconds used by PID."""
    if os.name == "nt":
        try:
            class FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

            h = ctypes.windll.kernel32.OpenProcess(0x0400, False, pid)
            if h:
                try:
                    c, e, k, u = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                    if ctypes.windll.kernel32.GetProcessTimes(
                        h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)
                    ):
                        ks = ((k.dwHighDateTime << 32) | k.dwLowDateTime) / 10_000_000.0
                        us = ((u.dwHighDateTime << 32) | u.dwLowDateTime) / 10_000_000.0
                        return ks + us
                finally:
                    ctypes.windll.kernel32.CloseHandle(h)
        except Exception:
            pass
    else:
        try:
            with open(f"/proc/{pid}/stat", "r", encoding="utf-8") as f:
                raw = f.read()
            rparen = raw.rfind(")")
            fields = raw[rparen + 2 :].split()
            utime = int(fields[11])
            stime = int(fields[12])
            ticks = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
            return (utime + stime) / float(ticks)
        except Exception:
            pass
    return None


def _get_proc_memory_mb(pid: int) -> float:
    """Return resident memory in MB for a given PID (zero dependencies)."""
    if os.name == "nt":
        try:
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            h = ctypes.windll.kernel32.OpenProcess(0x0400 | 0x0010, False, pid)
            if h:
                try:
                    pmc = PROCESS_MEMORY_COUNTERS()
                    pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                    if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                        return round(pmc.WorkingSetSize / (1024 * 1024), 1)
                finally:
                    ctypes.windll.kernel32.CloseHandle(h)
        except Exception:
            pass
    else:
        try:
            with open(f"/proc/{pid}/status", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        kb = int(line.split()[1])
                        return round(kb / 1024.0, 1)
        except Exception:
            pass
    return 0.0


# ----------------------------------------------------------------------
# Safe Volume File Manager
# ----------------------------------------------------------------------
def _resolve_safe_path(base_dir: str, rel_path: str) -> str:
    base_real = os.path.realpath(base_dir)
    cleaned = rel_path.replace("\\", "/").lstrip("/")
    target = os.path.realpath(os.path.join(base_real, cleaned))
    if os.path.commonpath([base_real, target]) != base_real:
        raise PermissionError("Path traversal outside server volume is forbidden")
    return target


# ----------------------------------------------------------------------
# Node Agent Core
# ----------------------------------------------------------------------
class NodeAgent:
    def __init__(self, config: dict[str, Any]) -> None:
        self.panel_url = str(config["panel_url"]).rstrip("/")
        self.token_id = str(config["token_id"])
        self.token_secret = str(config["token_secret"])
        self.listen_host = str(config.get("listen_host") or "0.0.0.0")
        self.listen_port = int(config.get("listen_port") or 8085)
        self.volumes_dir = os.path.abspath(str(config.get("volumes_dir") or "./volumes"))
        os.makedirs(self.volumes_dir, exist_ok=True)

        self.cpu_sampler = CpuSampler()
        self._servers_lock = threading.RLock()
        self.servers: dict[str, ManagedServer] = {}
        self._log_lock = threading.Lock()
        self._pending_logs: dict[str, list[dict[str, Any]]] = {}
        self._stop_event = threading.Event()

    def get_or_create_server(self, srv_uuid: str) -> ManagedServer:
        with self._servers_lock:
            srv = self.servers.get(srv_uuid)
            if srv is None:
                srv_dir = os.path.join(self.volumes_dir, srv_uuid)
                srv = ManagedServer(srv_uuid, srv_dir, self)
                self.servers[srv_uuid] = srv
            return srv

    def _panel_request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.panel_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "X-Node-Id": self.token_id,
            "Authorization": f"Bearer {self.token_secret}",
            "Accept": "application/json",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    def sync_config_from_panel(self) -> bool:
        try:
            res = self._panel_request("GET", "/api/node/config")
            for srv_cfg in res.get("servers", []):
                srv = self.get_or_create_server(srv_cfg["uuid"])
                srv.config = srv_cfg
            node_info = res.get("node", {})
            print(
                f"[NodeAgent] Linked to Panel as '{node_info.get('name', self.token_id)}' "
                f"({len(res.get('servers', []))} servers synced)"
            )
            return True
        except Exception as exc:
            print(f"[NodeAgent] Panel sync failed ({self.panel_url}): {exc}")
            return False

    def collect_telemetry(self) -> dict[str, Any]:
        used_mb, total_mb = _get_memory_mb()
        disk = shutil.disk_usage(self.volumes_dir)
        ident = get_process_identity()
        return {
            "cpu_percent": self.cpu_sampler.sample(),
            "memory_used_mb": used_mb,
            "memory_total_mb": total_mb,
            "disk_used_mb": int(disk.used // (1024 * 1024)),
            "disk_total_mb": int(disk.total // (1024 * 1024)),
            "os": f"{platform.system()} {platform.release()}",
            "hostname": socket.gethostname(),
            "python": platform.python_version(),
            "java": _detect_java(self.volumes_dir),
            "process_user": ident.get("username"),
            "is_root": bool(ident.get("is_root")),
        }

    def send_heartbeat(self) -> None:
        with self._servers_lock:
            srv_snapshot = {uuid: srv.snapshot() for uuid, srv in self.servers.items()}
        payload = {
            "telemetry": self.collect_telemetry(),
            "servers": srv_snapshot,
        }
        try:
            self._panel_request("POST", "/api/node/heartbeat", payload)
        except Exception:
            pass

    def send_heartbeat_async(self) -> None:
        threading.Thread(target=self.send_heartbeat, daemon=True).start()

    def push_log(self, srv_uuid: str, entry: dict[str, Any]) -> None:
        with self._log_lock:
            self._pending_logs.setdefault(srv_uuid, []).append(entry)

    def flush_logs(self) -> None:
        with self._log_lock:
            if not self._pending_logs:
                return
            batch = self._pending_logs
            self._pending_logs = {}
        for srv_uuid, lines in batch.items():
            try:
                self._panel_request("POST", "/api/node/logs", {"server_uuid": srv_uuid, "lines": lines})
            except Exception:
                pass

    def _background_loop(self) -> None:
        tick = 0
        while not self._stop_event.wait(0.25):
            self.flush_logs()
            tick += 1
            if tick >= 20:  # every 5 seconds
                tick = 0
                self.send_heartbeat()

    def run(self) -> None:
        self.sync_config_from_panel()
        self.send_heartbeat()
        bg = threading.Thread(target=self._background_loop, name="node-heartbeat", daemon=True)
        bg.start()

        server = NodeHTTPServer((self.listen_host, self.listen_port), self)
        print(f"[NodeAgent] Control API listening on http://{self.listen_host}:{self.listen_port}")
        print(f"[NodeAgent] Volumes directory: {self.volumes_dir}")

        def _handle_signal(signum: int, _frame: Any) -> None:
            print(f"\n[NodeAgent] Received signal {signum}; shutting down child servers...")
            self._stop_event.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

        for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
            if sig is not None:
                try:
                    signal.signal(sig, _handle_signal)
                except Exception:
                    pass

        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n[NodeAgent] Stopping all running servers...")
        finally:
            self._stop_event.set()
            with self._servers_lock:
                for srv in self.servers.values():
                    srv.kill()
            server.shutdown()
            server.server_close()


class NodeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], agent: NodeAgent) -> None:
        self.agent = agent
        super().__init__(addr, NodeRequestHandler)


class NodeRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self) -> bool:
        node_id = self.headers.get("X-Node-Id", "").strip()
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return False
        secret = auth[7:].strip()
        return (
            hmac.compare_digest(node_id, self.server.agent.token_id)
            and hmac.compare_digest(secret, self.server.agent.token_secret)
        )

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _handle(self, method: str) -> None:
        if not self._authorized():
            self._send_json(401, {"error": "Unauthorized node token"})
            return

        path = self.path.split("?", 1)[0]
        parts = [p for p in path.split("/") if p]

        if path == "/api/health" and method == "GET":
            self._send_json(200, {"ok": True, "telemetry": self.server.agent.collect_telemetry()})
            return

        if path == "/api/java/status" and method == "GET":
            self._send_json(200, {"ok": True, "java": _detect_java(self.server.agent.volumes_dir)})
            return

        if path == "/api/java/install" and method == "POST":
            ok_flag, output = _install_java(self.server.agent.volumes_dir, target_major=25)
            status_code = 200 if ok_flag else 500
            self._send_json(
                status_code,
                {"ok": ok_flag, "output": output, "java": _detect_java(self.server.agent.volumes_dir)},
            )
            return

        # /api/servers/<uuid>/...
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "servers":
            srv_uuid = parts[2]
            srv = self.server.agent.get_or_create_server(srv_uuid)

            if len(parts) == 3 and method == "DELETE":
                srv.kill()
                if os.path.isdir(srv.volume_dir):
                    shutil.rmtree(srv.volume_dir, ignore_errors=True)
                self._send_json(200, {"deleted": True})
                return

            try:
                body = self._read_json() if method in ("POST", "PUT") else {}
            except Exception:
                self._send_json(400, {"error": "Invalid JSON body"})
                return

            action = parts[3] if len(parts) >= 4 else ""

            if action == "power" and method == "POST":
                power_act = str(body.get("action") or "")
                srv_cfg = body.get("server") or srv.config
                try:
                    if power_act == "start":
                        st = srv.start(srv_cfg)
                    elif power_act == "stop":
                        st = srv.stop()
                    elif power_act == "kill":
                        st = srv.kill()
                    elif power_act == "restart":
                        srv.kill()
                        st = srv.start(srv_cfg)
                    else:
                        self._send_json(400, {"error": "Invalid power action"})
                        return
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})
                    return
                self._send_json(200, {"status": st})
                return

            if action == "command" and method == "POST":
                cmd = str(body.get("command") or "")
                try:
                    srv.send_command(cmd)
                except Exception as exc:
                    self._send_json(409, {"error": str(exc)})
                    return
                self._send_json(200, {"sent": True})
                return

            if action == "files" and len(parts) == 5 and method == "POST":
                op = parts[4]
                try:
                    if op == "list":
                        rel = str(body.get("path") or "/")
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        if not os.path.isdir(target):
                            self._send_json(404, {"error": "Directory not found"})
                            return
                        entries = []
                        for name in sorted(os.listdir(target), key=lambda x: (not os.path.isdir(os.path.join(target, x)), x.lower())):
                            full = os.path.join(target, name)
                            st = os.stat(full)
                            entries.append(
                                {
                                    "name": name,
                                    "is_dir": os.path.isdir(full),
                                    "size": st.st_size,
                                    "modified_at": int(st.st_mtime),
                                }
                            )
                        self._send_json(200, {"path": rel, "entries": entries})
                        return

                    if op == "read":
                        rel = str(body.get("path") or "")
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        if not os.path.isfile(target):
                            self._send_json(404, {"error": "File not found"})
                            return
                        if os.path.getsize(target) > 2 * 1024 * 1024:
                            self._send_json(413, {"error": "File too large to edit in browser (>2 MB)"})
                            return
                        with open(target, "r", encoding="utf-8", errors="replace") as f:
                            content = f.read()
                        self._send_json(200, {"path": rel, "content": content})
                        return

                    if op == "write":
                        rel = str(body.get("path") or "")
                        if not rel.strip("/\\"):
                            self._send_json(400, {"error": "Invalid file path"})
                            return
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with open(target, "w", encoding="utf-8", newline="\n") as f:
                            f.write(str(body.get("content") or ""))
                        self._send_json(200, {"saved": True, "path": rel})
                        return

                    if op == "action":
                        act = str(body.get("action") or "")
                        rel = str(body.get("path") or "")
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        if act == "mkdir":
                            os.makedirs(target, exist_ok=True)
                            self._send_json(200, {"created": True})
                            return
                        if act == "delete":
                            if os.path.realpath(target) == os.path.realpath(srv.volume_dir):
                                self._send_json(400, {"error": "Cannot delete volume root"})
                                return
                            if os.path.isdir(target):
                                shutil.rmtree(target)
                            elif os.path.exists(target):
                                os.remove(target)
                            self._send_json(200, {"deleted": True})
                            return
                        if act == "rename":
                            new_rel = str(body.get("new_path") or "")
                            new_target = _resolve_safe_path(srv.volume_dir, new_rel)
                            os.makedirs(os.path.dirname(new_target), exist_ok=True)
                            os.rename(target, new_target)
                            self._send_json(200, {"renamed": True})
                            return
                        if act == "copy":
                            new_rel = str(body.get("new_path") or "")
                            new_target = _resolve_safe_path(srv.volume_dir, new_rel)
                            os.makedirs(os.path.dirname(new_target), exist_ok=True)
                            if os.path.isdir(target):
                                shutil.copytree(target, new_target, dirs_exist_ok=True)
                            else:
                                shutil.copy2(target, new_target)
                            self._send_json(200, {"copied": True})
                            return
                        if act == "bulk_delete":
                            paths_list = body.get("paths") or []
                            deleted_cnt = 0
                            for rp in paths_list:
                                t = _resolve_safe_path(srv.volume_dir, str(rp))
                                if os.path.realpath(t) == os.path.realpath(srv.volume_dir):
                                    continue
                                if os.path.isdir(t):
                                    shutil.rmtree(t)
                                    deleted_cnt += 1
                                elif os.path.exists(t):
                                    os.remove(t)
                                    deleted_cnt += 1
                            self._send_json(200, {"deleted": deleted_cnt})
                            return
                        if act == "compress":
                            paths_list = body.get("paths") or [rel]
                            dest_rel = str(body.get("archive_path") or f"/archive-{utc_now()}.zip")
                            dest_zip = _resolve_safe_path(srv.volume_dir, dest_rel)
                            os.makedirs(os.path.dirname(dest_zip), exist_ok=True)
                            with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                                for rp in paths_list:
                                    t = _resolve_safe_path(srv.volume_dir, str(rp))
                                    if os.path.isdir(t):
                                        for r, _, files in os.walk(t):
                                            for fn in files:
                                                fp = os.path.join(r, fn)
                                                if os.path.realpath(fp) == os.path.realpath(dest_zip):
                                                    continue
                                                zf.write(fp, os.path.relpath(fp, srv.volume_dir))
                                    elif os.path.isfile(t):
                                        zf.write(t, os.path.relpath(t, srv.volume_dir))
                            self._send_json(200, {"compressed": True, "archive_path": dest_rel})
                            return
                        if act == "extract":
                            dest_rel = str(body.get("dest_path") or "/")
                            dest_dir = _resolve_safe_path(srv.volume_dir, dest_rel)
                            os.makedirs(dest_dir, exist_ok=True)
                            with zipfile.ZipFile(target, "r") as zf:
                                for member in zf.infolist():
                                    out_p = _resolve_safe_path(dest_dir, member.filename)
                                    if member.is_dir():
                                        os.makedirs(out_p, exist_ok=True)
                                    else:
                                        os.makedirs(os.path.dirname(out_p), exist_ok=True)
                                        with zf.open(member) as src, open(out_p, "wb") as dst:
                                            shutil.copyfileobj(src, dst)
                            self._send_json(200, {"extracted": True})
                            return
                        self._send_json(400, {"error": "Unknown file action"})
                        return
                    if op == "upload_b64":
                        rel = str(body.get("path") or "")
                        b64 = str(body.get("content_b64") or "")
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with open(target, "wb") as f:
                            f.write(base64.b64decode(b64))
                        self._send_json(200, {"uploaded": True, "path": rel})
                        return
                    if op == "download_b64":
                        rel = str(body.get("path") or "")
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        if not os.path.isfile(target):
                            self._send_json(404, {"error": "File not found"})
                            return
                        if os.path.getsize(target) > 10 * 1024 * 1024:
                            self._send_json(413, {"error": "File > 10 MB"})
                            return
                        with open(target, "rb") as f:
                            raw_b64 = base64.b64encode(f.read()).decode("ascii")
                        self._send_json(200, {"path": rel, "content_b64": raw_b64})
                        return
                    if op == "fetch_url":
                        url = str(body.get("url") or "").strip()
                        rel = str(body.get("path") or "").strip()
                        parsed = urllib.parse.urlparse(url)
                        allowed_hosts = {
                            "cdn.modrinth.com",
                            "api.modrinth.com",
                            "api.papermc.io",
                            "fill.papermc.io",
                            "fill-data.papermc.io",
                            "meta.fabricmc.net",
                            "maven.fabricmc.net",
                            "github.com",
                            "objects.githubusercontent.com",
                        }
                        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed_hosts:
                            self._send_json(400, {"error": f"URL host '{parsed.hostname}' is not in the trusted download allowlist."})
                            return
                        target = _resolve_safe_path(srv.volume_dir, rel)
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        req = urllib.request.Request(
                            url,
                            headers={"User-Agent": "RainyCloudsNodeAgent/2.0"},
                        )
                        with urllib.request.urlopen(req, timeout=60.0) as resp:
                            data = resp.read()
                        with open(target, "wb") as f:
                            f.write(data)
                        self._send_json(200, {"downloaded": True, "path": rel, "size_bytes": len(data)})
                        return
                except PermissionError as exc:
                    self._send_json(403, {"error": str(exc)})
                    return
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

            if action == "backups" and len(parts) == 5 and method == "POST":
                op = parts[4]
                backup_uuid = str(body.get("backup_uuid") or "").strip()
                if not backup_uuid or any(c in backup_uuid for c in "/\\.."):
                    self._send_json(400, {"error": "Invalid backup_uuid"})
                    return
                backups_root = os.path.join(self.server.agent.volumes_dir, "_backups", srv_uuid)
                os.makedirs(backups_root, exist_ok=True)
                zip_path = os.path.join(backups_root, f"{backup_uuid}.zip")
                try:
                    if op == "create":
                        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                            for root, _, files in os.walk(srv.volume_dir):
                                for fname in files:
                                    full = os.path.join(root, fname)
                                    arc = os.path.relpath(full, srv.volume_dir)
                                    zf.write(full, arc)
                        size_bytes = os.path.getsize(zip_path) if os.path.isfile(zip_path) else 0
                        self._send_json(200, {"created": True, "size_bytes": size_bytes})
                        return
                    if op == "restore":
                        if not os.path.isfile(zip_path):
                            self._send_json(404, {"error": "Backup archive not found on node"})
                            return
                        srv.kill()
                        if os.path.isdir(srv.volume_dir):
                            shutil.rmtree(srv.volume_dir, ignore_errors=True)
                        os.makedirs(srv.volume_dir, exist_ok=True)
                        with zipfile.ZipFile(zip_path, "r") as zf:
                            for member in zf.infolist():
                                target = _resolve_safe_path(srv.volume_dir, member.filename)
                                if member.is_dir():
                                    os.makedirs(target, exist_ok=True)
                                else:
                                    os.makedirs(os.path.dirname(target), exist_ok=True)
                                    with zf.open(member) as src, open(target, "wb") as dst:
                                        shutil.copyfileobj(src, dst)
                        self._send_json(200, {"restored": True})
                        return
                    if op == "delete":
                        if os.path.isfile(zip_path):
                            os.remove(zip_path)
                        self._send_json(200, {"deleted": True})
                        return
                    if op == "download":
                        if not os.path.isfile(zip_path):
                            self._send_json(404, {"error": "Backup archive not found"})
                            return
                        with open(zip_path, "rb") as f:
                            raw_b64 = base64.b64encode(f.read()).decode("ascii")
                        self._send_json(200, {"content_b64": raw_b64})
                        return
                except PermissionError as exc:
                    self._send_json(403, {"error": str(exc)})
                    return
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})
                    return

            if action == "databases" and len(parts) == 5 and method == "POST":
                op = parts[4]
                db_name = str(body.get("name") or "").strip()
                if not db_name or not all(c.isalnum() or c in "_-" for c in db_name):
                    self._send_json(400, {"error": "Database name must be alphanumeric/underscore/hyphen"})
                    return
                db_dir = os.path.join(self.server.agent.volumes_dir, "_databases", srv_uuid)
                os.makedirs(db_dir, exist_ok=True)
                db_file = os.path.join(db_dir, f"{db_name}.db")
                try:
                    if op == "create":
                        conn = sqlite3.connect(db_file)
                        conn.close()
                        self._send_json(200, {"created": True, "path": db_file})
                        return
                    if op == "delete":
                        if os.path.isfile(db_file):
                            os.remove(db_file)
                        self._send_json(200, {"deleted": True})
                        return
                    if op == "inspect":
                        conn = sqlite3.connect(db_file)
                        tables = [
                            r[0]
                            for r in conn.execute(
                                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                            ).fetchall()
                        ]
                        conn.close()
                        size_bytes = os.path.getsize(db_file) if os.path.isfile(db_file) else 0
                        self._send_json(200, {"tables": tables, "size_bytes": size_bytes, "path": db_file})
                        return
                    if op == "query":
                        sql = str(body.get("sql") or "").strip()
                        if not sql:
                            self._send_json(400, {"error": "SQL query cannot be empty"})
                            return
                        conn = sqlite3.connect(db_file)
                        conn.row_factory = sqlite3.Row
                        try:
                            cur = conn.execute(sql)
                            if cur.description:
                                cols = [d[0] for d in cur.description]
                                rows = [list(r) for r in cur.fetchmany(200)]
                                self._send_json(200, {"columns": cols, "rows": rows, "rowcount": len(rows)})
                            else:
                                conn.commit()
                                self._send_json(200, {"columns": [], "rows": [], "rowcount": cur.rowcount})
                        finally:
                            conn.close()
                        return
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

            if action == "wipe" and method == "POST":
                srv.kill()
                if os.path.isdir(srv.volume_dir):
                    shutil.rmtree(srv.volume_dir, ignore_errors=True)
                os.makedirs(srv.volume_dir, exist_ok=True)
                self._send_json(200, {"wiped": True})
                return

        self._send_json(404, {"error": "Not found"})

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")


def main() -> None:
    parser = argparse.ArgumentParser(description="PteroLite Node Agent Daemon")
    parser.add_argument("--config", default="node_config.json", help="Path to node_config.json")
    parser.add_argument("--link", help="Panel URL to link against (e.g. http://127.0.0.1:8080)")
    parser.add_argument("--node-id", help="Node Token ID from Panel")
    parser.add_argument("--token", help="Node Token Secret from Panel")
    parser.add_argument("--port", type=int, default=8085, help="Local daemon listen port")
    parser.add_argument("--volumes", default="./volumes", help="Directory for server volumes")
    parser.add_argument("--user", default=os.environ.get("NODE_RUN_AS", None), help="Drop root to this POSIX user")
    args = parser.parse_args()

    if args.link and args.node_id and args.token:
        cfg = {
            "panel_url": args.link.rstrip("/"),
            "token_id": args.node_id,
            "token_secret": args.token,
            "listen_host": "0.0.0.0",
            "listen_port": args.port,
            "volumes_dir": args.volumes,
        }
        with open(args.config, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        print(f"[NodeAgent] Saved link configuration to {args.config}")
    elif os.path.isfile(args.config):
        with open(args.config, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    else:
        raise SystemExit(
            "No node_config.json found. Link this node using:\n"
            "  py node_agent.py --link http://127.0.0.1:8080 --node-id <ID> --token <SECRET>"
        )

    ident = drop_root_privileges(
        args.user,
        writable_paths=[args.config, cfg.get("volumes_dir", "./volumes")],
    )
    if ident.get("is_root"):
        print(
            "[Security Warning] NodeAgent is running as root (UID 0). "
            "Run `sudo bash scripts/harden_nonroot.sh` or pass `--user rainyclouds`."
        )
    else:
        print(f"[NodeAgent] Running unprivileged as '{ident.get('username')}'")

    agent = NodeAgent(cfg)
    agent.run()


if __name__ == "__main__":
    main()
