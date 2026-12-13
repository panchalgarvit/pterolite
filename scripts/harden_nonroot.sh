#!/usr/bin/env bash
set -euo pipefail

# Rainy Clouds — Non-Root VPS Security Hardening Script
# Moves installation out of /root (if placed there), creates locked user `rainyclouds`,
# fixes ownership, and configures systemd services to run without root privileges.

APP_USER="rainyclouds"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="/opt/rainyclouds"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Please run this hardening script once as root (sudo bash scripts/harden_nonroot.sh)."
  exit 1
fi

echo "[1/5] Creating dedicated unprivileged system user '${APP_USER}'..."
if ! id -u "${APP_USER}" >/dev/null 2>&1; then
  useradd --system --home-dir "${TARGET_DIR}" --shell /usr/sbin/nologin --user-group "${APP_USER}"
fi

echo "[2/5] Stopping active services cleanly before migration..."
systemctl stop pterolite-node pterolite-panel 2>/dev/null || true

if [[ "${SRC_DIR}" == /root/* && "${SRC_DIR}" != "${TARGET_DIR}" ]]; then
  echo "[3/5] Relocating ${SRC_DIR} -> ${TARGET_DIR} (so ${APP_USER} does not need access inside /root)..."
  mkdir -p "${TARGET_DIR}"
  cp -a "${SRC_DIR}/." "${TARGET_DIR}/"
  if [[ -L /root/pterolite ]]; then
    rm -f /root/pterolite
  fi
else
  TARGET_DIR="${SRC_DIR}"
  echo "[3/5] Keeping installation directory at ${TARGET_DIR}..."
fi

PANEL_PORT="8080"
if [[ -f /etc/systemd/system/pterolite-panel.service ]]; then
  PARSED_PORT="$(grep -oE -- '--port[= ]+[0-9]+' /etc/systemd/system/pterolite-panel.service | grep -oE '[0-9]+' | head -n1 || true)"
  if [[ -n "${PARSED_PORT}" ]]; then
    PANEL_PORT="${PARSED_PORT}"
  fi
fi

echo "[4/5] Applying non-root ownership and tight file permissions..."
mkdir -p "${TARGET_DIR}/data" "${TARGET_DIR}/volumes"
chown -R "${APP_USER}:${APP_USER}" "${TARGET_DIR}"
chmod 750 "${TARGET_DIR}" "${TARGET_DIR}/data" "${TARGET_DIR}/volumes"
if [[ -f "${TARGET_DIR}/node_config.json" ]]; then
  chmod 640 "${TARGET_DIR}/node_config.json"
fi
git config --global --add safe.directory "${TARGET_DIR}" 2>/dev/null || true

# Update any legacy root-owned systemd unit files for pterolite-panel / pterolite-node
echo "[5/5] Hardening systemd units..."
cat > /etc/systemd/system/pterolite-panel.service <<EOF
[Unit]
Description=Rainy Clouds Control Panel (Non-Root)
After=network.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${TARGET_DIR}
ExecStart=/usr/bin/env python3 ${TARGET_DIR}/panel.py --host 127.0.0.1 --port ${PANEL_PORT}
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true

[Install]
WantedBy=multi-user.target
EOF

if [[ -f "${TARGET_DIR}/node_config.json" ]]; then
cat > /etc/systemd/system/pterolite-node.service <<EOF
[Unit]
Description=Rainy Clouds Node Daemon (Non-Root)
After=network.target pterolite-panel.service

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${TARGET_DIR}
ExecStart=/usr/bin/env python3 ${TARGET_DIR}/node_agent.py --config ${TARGET_DIR}/node_config.json
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectHome=true

[Install]
WantedBy=multi-user.target
EOF
fi

systemctl daemon-reload
systemctl enable --now pterolite-panel
if [[ -f /etc/systemd/system/pterolite-node.service ]]; then
  systemctl enable --now pterolite-node
fi

echo ""
echo "Done! Rainy Clouds is now running as non-root user '${APP_USER}' at ${TARGET_DIR}."
ps -eo user:16,pid,cmd | grep -E "panel.py|node_agent.py" | grep -v grep || true
