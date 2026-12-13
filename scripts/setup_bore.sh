#!/usr/bin/env bash
set -euo pipefail

# Rainy Clouds — Install `bore` v0.6.0 & configure auto-Cloudflare-SRV service
# Zero open VPS ports required; automatically syncs assigned bore.pub port into panel.db + Cloudflare.

BORE_VERSION="v0.6.0"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_PORT="${1:-25565}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Please run as root: sudo bash scripts/setup_bore.sh [local_port]"
  exit 1
fi

ARCH="$(uname -m)"
case "${ARCH}" in
  x86_64|amd64)
    ASSET="bore-${BORE_VERSION}-x86_64-unknown-linux-musl.tar.gz"
    ;;
  aarch64|arm64)
    ASSET="bore-${BORE_VERSION}-aarch64-unknown-linux-musl.tar.gz"
    ;;
  *)
    echo "Unsupported architecture: ${ARCH}"
    exit 1
    ;;
esac

URL="https://github.com/ekzhang/bore/releases/download/${BORE_VERSION}/${ASSET}"
echo "[1/4] Downloading ${URL}..."
TMP_DIR="$(mktemp -d)"
curl -fsSL "${URL}" -o "${TMP_DIR}/bore.tar.gz"
tar -xzf "${TMP_DIR}/bore.tar.gz" -C "${TMP_DIR}"
install -m 0755 "${TMP_DIR}/bore" /usr/local/bin/bore
rm -rf "${TMP_DIR}"
echo "Installed: $(/usr/local/bin/bore --version)"

RUN_USER="root"
if id -u rainyclouds >/dev/null 2>&1; then
  RUN_USER="rainyclouds"
fi

echo "[2/4] Creating systemd service rainyclouds-bore (User=${RUN_USER}, Local Port=${LOCAL_PORT})..."
cat > /etc/systemd/system/rainyclouds-bore.service <<EOF
[Unit]
Description=Rainy Clouds Bore Tunnel + Cloudflare SRV Auto-Sync
After=network-online.target pterolite-panel.service
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
Group=${RUN_USER}
WorkingDirectory=${APP_DIR}
ExecStart=/usr/bin/env python3 ${APP_DIR}/scripts/bore_tunnel.py --db ${APP_DIR}/data/panel.db --local-port ${LOCAL_PORT} --to bore.pub --bin /usr/local/bin/bore
Restart=always
RestartSec=4

[Install]
WantedBy=multi-user.target
EOF

echo "[3/4] Starting rainyclouds-bore.service..."
systemctl daemon-reload
systemctl enable --now rainyclouds-bore

echo "[4/4] Waiting 4 seconds to check live tunnel port..."
sleep 4
journalctl -u rainyclouds-bore -n 15 --no-pager || true
