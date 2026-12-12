"""Domain linking, DNS verification, and reverse proxy / SRV config generators."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.parse
import urllib.request
from typing import Any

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
