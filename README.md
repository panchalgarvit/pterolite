# Rainy Clouds

A lightweight, zero-dependency Pterodactyl-inspired server & node control panel featuring a **Rainy Clouds glassmorphic animated UI**, written in Python 3 + SQLite + vanilla HTML/CSS/ES6.

## Features

- **Glassmorphic UI & Animations**:
  - Live HTML5 Canvas rain & starlight particles, drifting gradient orbs, cursor-tracking radial spotlight hover glow, SVG radial gauges, live RAM sparklines, staggered card/row springs, button click ripples, **Command Palette (`Ctrl+K`)**, and an admin-controlled **Global Theme Studio** (5 color presets, blur slider, motion speed, custom wallpaper).
- **Client & Admin Accounts**:
  - Role-based access control (`admin` and `client`), PBKDF2-SHA256 passwords, `HttpOnly` session cookies, and `ptlc_` / `ptla_` API keys.
  - Subuser sharing per server, account suspension, bulk power controls, and global audit logs.
- **Node Linking (`node_agent.py`)**:
  - Link local or remote machines with a single command (`py node_agent.py --link ...`).
  - Live OS CPU/RAM/Disk telemetry heartbeats, per-process RAM tracking, port allocation management, isolated per-server volumes, real-time SSE console streaming, drag-and-drop File Manager, **Automated Schedules**, and **Zip Backups / Snapshots**.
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
