# PteroLite

A lightweight, zero-dependency Pterodactyl-inspired server & node control panel written in Python 3 + SQLite + vanilla HTML/CSS/ES6.

## Features

- **Ultra-lightweight**: Zero third-party Python or Node dependencies (`~25 MB` RAM).
- **Client & Admin Accounts**:
  - Role-based access control (`admin` and `client`), PBKDF2-SHA256 passwords, `HttpOnly` session cookies, and `ptlc_` / `ptla_` API keys.
  - Subuser sharing per server, account suspension, and global audit logs.
- **Node Linking (`node_agent.py`)**:
  - Link local or remote machines with a single command (`py node_agent.py --link ...`).
  - Live OS CPU/RAM/Disk telemetry heartbeats, port allocation management, isolated per-server volumes, real-time SSE console streaming, and browser File Manager.
- **Domain Linking**:
  - Link custom domains (`http_proxy`, `srv`, `a_record`, `cname`) or claim 1-click subdomains under admin-configured wildcard base domains.
  - DNS verification checks, instant Nginx/Caddy/DNS-SRV config generation, and built-in HTTP `Host`-based reverse proxy routing.

## Quick Start

1. **Start the Panel**:
   ```powershell
   py panel.py --port 8080
   ```
   Open [http://127.0.0.1:8080](http://127.0.0.1:8080) in your browser.
   - Default Admin: `admin@pterolite.local` / `admin123`
   - Default Client: `client@pterolite.local` / `client123`

2. **Link Local Node-01 (or any remote machine)**:
   Sign in as Admin → **Nodes & Linking** → click **Link / Token** on `Local Node-01`, copy the CLI command, and run it in a second terminal:
   ```powershell
   py node_agent.py --link http://127.0.0.1:8080 --node-id <TOKEN_ID> --token <TOKEN_SECRET> --port 8085
   ```
   Once connected, the node status turns **Online** and you can boot servers, edit files, and use the live console.
