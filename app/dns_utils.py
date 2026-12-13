"""Domain linking, DNS verification, and reverse proxy / SRV config generators."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

CF_API_BASE = "https://api.cloudflare.com/client/v4"

DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$"
)


def is_valid_domain(domain: str) -> bool:
    d = domain.strip().lower().rstrip(".")
    # Allow *.local / *.test for local development testing alongside real TLDs
    if DOMAIN_RE.match(d):
        return True
    if re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.(local|localhost|internal|test)$", d):
        return True
    return False


def _query_doh_txt(name: str) -> list[str]:
    """Query DNS-over-HTTPS (Cloudflare) for TXT records; returns [] if offline."""
    url = f"https://cloudflare-dns.com/dns-query?name={urllib.parse.quote(name)}&type=TXT"
    req = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            answers = data.get("Answer", [])
            return [a.get("data", "").strip('"') for a in answers]
    except Exception:
        return []


def verify_domain_dns(
    domain_name: str,
    expected_host: str,
    verification_token: str,
    is_base_subdomain: bool = False,
) -> dict[str, Any]:
    """Check whether a domain resolves to the expected node IP/host or carries TXT verification."""
    clean_domain = domain_name.strip().lower().rstrip(".")
    if is_base_subdomain:
        return {
            "verified": True,
            "dns_status": "verified",
            "dns_detail": f"Auto-provisioned under panel base domain -> {expected_host}",
            "resolved_ips": [expected_host] if expected_host else [],
        }

    resolved_ips: list[str] = []
    expected_ips: list[str] = []

    try:
        for info in socket.getaddrinfo(clean_domain, None):
            ip = info[4][0]
            if ip not in resolved_ips:
                resolved_ips.append(ip)
    except OSError:
        pass

    if expected_host:
        try:
            ipaddress.ip_address(expected_host)
            expected_ips = [expected_host]
        except ValueError:
            try:
                expected_ips = list(
                    {info[4][0] for info in socket.getaddrinfo(expected_host, None)}
                )
            except OSError:
                expected_ips = []

    txt_records = _query_doh_txt(f"_pterolite.{clean_domain}")
    txt_match = any(verification_token in txt for txt in txt_records)
    ip_match = bool(resolved_ips and expected_ips and set(resolved_ips) & set(expected_ips))

    if ip_match or txt_match:
        reasons = []
        if ip_match:
            reasons.append(f"A/AAAA matches node ({', '.join(set(resolved_ips) & set(expected_ips))})")
        if txt_match:
            reasons.append("TXT verification record matched")
        return {
            "verified": True,
            "dns_status": "verified",
            "dns_detail": "; ".join(reasons),
            "resolved_ips": resolved_ips,
        }

    if resolved_ips:
        return {
            "verified": False,
            "dns_status": "mismatch",
            "dns_detail": (
                f"Resolves to {', '.join(resolved_ips)}, expected {expected_ips or expected_host}. "
                f"Point A/CNAME to {expected_host} or add TXT _pterolite.{clean_domain}."
            ),
            "resolved_ips": resolved_ips,
        }

    return {
        "verified": False,
        "dns_status": "unresolved",
        "dns_detail": (
            f"Domain does not resolve yet. Create an A/CNAME record to {expected_host} "
            f"or TXT _pterolite.{clean_domain} = {verification_token}."
        ),
        "resolved_ips": [],
    }


def generate_domain_configs(domain: dict[str, Any], node_fqdn: str) -> dict[str, str]:
    """Generate ready-to-paste DNS records, Nginx, and Caddy reverse proxy configs."""
    dname = domain["domain_name"]
    port = int(domain["target_port"])
    upstream = f"{node_fqdn}:{port}"

    nginx_conf = (
        f"server {{\n"
        f"    listen 80;\n"
        f"    server_name {dname};\n\n"
        f"    location / {{\n"
        f"        proxy_pass http://{upstream};\n"
        f"        proxy_http_version 1.1;\n"
        f"        proxy_set_header Upgrade $http_upgrade;\n"
        f"        proxy_set_header Connection \"upgrade\";\n"
        f"        proxy_set_header Host $host;\n"
        f"        proxy_set_header X-Real-IP $remote_addr;\n"
        f"        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
        f"        proxy_set_header X-Forwarded-Proto $scheme;\n"
        f"    }}\n"
        f"}}"
    )

    caddy_conf = (
        f"{dname} {{\n"
        f"    reverse_proxy {upstream}\n"
        f"}}"
    )

    dns_records = (
        f"; Option A — HTTP / Web / Direct A Record\n"
        f"{dname}.   IN  A     {node_fqdn}\n\n"
        f"; Option B — Game Server SRV Record (e.g. Minecraft)\n"
        f"_minecraft._tcp.{dname}.  IN  SRV  0 5 {port} {node_fqdn}.\n\n"
        f"; Ownership Verification (optional TXT)\n"
        f"_pterolite.{dname}.  IN  TXT  \"{domain['verification_token']}\""
    )

    return {
        "nginx": nginx_conf,
        "caddy": caddy_conf,
        "dns": dns_records,
    }


def _is_ip_literal(value: str) -> bool:
    try:
        ipaddress.ip_address((value or "").strip())
        return True
    except ValueError:
        return False


def resolve_srv_target(settings: dict[str, str], node_fqdn: str = "") -> str:
    """Resolve the A/AAAA hostname target for Cloudflare SRV records."""
    explicit = (settings.get("public_srv_target") or "").strip().rstrip(".")
    if explicit and not _is_ip_literal(explicit):
        return explicit
    nf = (node_fqdn or "").strip().rstrip(".")
    if nf and nf not in ("localhost", "127.0.0.1", "::1") and not _is_ip_literal(nf):
        return nf
    pub = (settings.get("public_domain") or "rainyclouds.sryze.cc").strip().rstrip(".")
    return f"play.{pub}" if pub else "play.localhost"


def _cf_request(token: str, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{CF_API_BASE}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_raw = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(err_raw)
            msgs = "; ".join(e.get("message", "") for e in err_json.get("errors", [])) or err_raw
        except Exception:
            msgs = err_raw
        raise RuntimeError(f"Cloudflare API {exc.code}: {msgs}") from exc
    if not parsed.get("success", False):
        msgs = "; ".join(e.get("message", "") for e in parsed.get("errors", [])) or "Unknown Cloudflare error"
        raise RuntimeError(f"Cloudflare API error: {msgs}")
    return parsed


def sync_cloudflare_srv(
    settings: dict[str, str],
    subdomain: str,
    port: int | None,
    existing_record_id: str = "",
    node_fqdn: str = "",
) -> dict[str, Any]:
    """Create or update `_minecraft._tcp.<subdomain>.<public_domain>` SRV record in Cloudflare."""
    token = (settings.get("cf_api_token") or "").strip()
    zone_id = (settings.get("cf_zone_id") or "").strip()
    pub_domain = (settings.get("public_domain") or "").strip().rstrip(".")
    label = (subdomain or "").strip().lower()

    if not token or not zone_id:
        return {"configured": False, "synced": False, "record_id": existing_record_id, "detail": "Cloudflare credentials not set"}
    if not pub_domain or not label or not port:
        return {"configured": True, "synced": False, "record_id": existing_record_id, "detail": "Missing subdomain, public domain, or server port"}

    fqdn = f"{label}.{pub_domain}"
    srv_name = f"_minecraft._tcp.{fqdn}"
    target = resolve_srv_target(settings, node_fqdn)
    payload = {
        "type": "SRV",
        "name": srv_name,
        "ttl": 60,
        "data": {
            "priority": 0,
            "weight": 5,
            "port": int(port),
            "target": target,
        },
    }

    try:
        rec_id = (existing_record_id or "").strip()
        if rec_id:
            try:
                res = _cf_request(token, "PUT", f"/zones/{zone_id}/dns_records/{rec_id}", payload)
                new_id = res["result"]["id"]
                return {"configured": True, "synced": True, "record_id": new_id, "fqdn": fqdn, "srv": srv_name, "target": target, "port": int(port)}
            except RuntimeError:
                rec_id = ""

        # Check if a matching SRV record already exists before creating
        q = urllib.parse.urlencode({"type": "SRV", "name": srv_name})
        existing = _cf_request(token, "GET", f"/zones/{zone_id}/dns_records?{q}")
        matches = existing.get("result") or []
        if matches:
            match_id = matches[0]["id"]
            res = _cf_request(token, "PUT", f"/zones/{zone_id}/dns_records/{match_id}", payload)
            return {"configured": True, "synced": True, "record_id": res["result"]["id"], "fqdn": fqdn, "srv": srv_name, "target": target, "port": int(port)}

        res = _cf_request(token, "POST", f"/zones/{zone_id}/dns_records", payload)
        return {"configured": True, "synced": True, "record_id": res["result"]["id"], "fqdn": fqdn, "srv": srv_name, "target": target, "port": int(port)}
    except Exception as exc:
        return {"configured": True, "synced": False, "record_id": existing_record_id, "detail": str(exc)}


def ensure_cloudflare_a_record(
    settings: dict[str, str], host_fqdn: str, ip_addr: str, ttl: int = 60
) -> dict[str, Any]:
    """Create or update a DNS-only (unproxied) A record in Cloudflare."""
    token = (settings.get("cf_api_token") or "").strip()
    zone_id = (settings.get("cf_zone_id") or "").strip()
    fqdn = (host_fqdn or "").strip().lower().rstrip(".")
    ip = (ip_addr or "").strip()
    if not token or not zone_id or not fqdn or not ip:
        return {"synced": False, "detail": "Missing Cloudflare credentials, host, or IP"}
    payload = {
        "type": "A",
        "name": fqdn,
        "content": ip,
        "ttl": int(ttl),
        "proxied": False,
    }
    try:
        q = urllib.parse.urlencode({"type": "A", "name": fqdn})
        existing = _cf_request(token, "GET", f"/zones/{zone_id}/dns_records?{q}")
        matches = existing.get("result") or []
        if matches:
            rec = matches[0]
            if rec.get("content") == ip and not rec.get("proxied", False):
                return {"synced": True, "record_id": rec["id"], "fqdn": fqdn, "ip": ip, "unchanged": True}
            res = _cf_request(token, "PUT", f"/zones/{zone_id}/dns_records/{rec['id']}", payload)
            return {"synced": True, "record_id": res["result"]["id"], "fqdn": fqdn, "ip": ip}
        res = _cf_request(token, "POST", f"/zones/{zone_id}/dns_records", payload)
        return {"synced": True, "record_id": res["result"]["id"], "fqdn": fqdn, "ip": ip}
    except Exception as exc:
        return {"synced": False, "detail": str(exc)}


def delete_cloudflare_srv(settings: dict[str, str], record_id: str) -> bool:
    """Best-effort delete a Cloudflare SRV record by ID."""
    token = (settings.get("cf_api_token") or "").strip()
    zone_id = (settings.get("cf_zone_id") or "").strip()
    rid = (record_id or "").strip()
    if not token or not zone_id or not rid:
        return False
    try:
        _cf_request(token, "DELETE", f"/zones/{zone_id}/dns_records/{rid}")
        return True
    except Exception:
        return False
