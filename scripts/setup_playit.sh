#!/usr/bin/env bash
set -euo pipefail

# Rainy Clouds — Official Playit.gg Agent Installer (Debian / Ubuntu)
# Allows hosting Minecraft behind shared NAT with zero open VPS ports.

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Please run as root: sudo bash scripts/setup_playit.sh"
  exit 1
fi

echo "[1/3] Adding Playit.gg APT repository..."
apt-get update -qq
apt-get install -y -qq curl gnupg ca-certificates
curl -SsL https://packages.playit.gg/keys/playit.gpg | gpg --dearmor --yes -o /usr/share/keyrings/playit.gpg
chmod 0644 /usr/share/keyrings/playit.gpg
curl -fsSL -o /etc/apt/sources.list.d/playit.list https://packages.playit.gg/repo-files/playit-debian.list

echo "[2/3] Installing playit..."
apt-get update -qq
apt-get install -y playit

echo ""
echo "[3/3] Done! Now run 'playit' once to claim your agent link in the browser:"
echo "  1) Run:  playit"
echo "  2) Open the claim URL printed in your terminal and log into Playit.gg."
echo "  3) Click 'Add Tunnel' -> Type: Minecraft Java -> Local Address: 127.0.0.1:25565"
echo "  4) Copy the Playit public IPv4 (e.g. 147.185.221.X) + Port (e.g. 39412)."
echo "     - In Cloudflare A record 'play.rainyclouds': set IPv4 = Playit IP (Grey cloud)."
echo "     - In Rainy Clouds -> Edit Server -> set External Tunnel Port = Playit Port -> Save & Sync DNS."
echo "  5) Press Ctrl+C once linked, then keep Playit running permanently with:"
echo "       sudo systemctl enable --now playit"
