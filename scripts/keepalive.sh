#!/usr/bin/env bash
set -u

# Rainy Clouds — Terminal Keep-Alive & Cloudflare Tunnel Watchdog
# Clears and reprints the banner every 3 seconds and ensures `cloudflared` stays connected.
# Usage:
#   CF_TUNNEL_TOKEN="<token>" bash scripts/keepalive.sh
#   bash scripts/keepalive.sh --token "<token>" --url "https://panel.rainyclouds.sryze.cc/api/health"

TUNNEL_TOKEN="${CF_TUNNEL_TOKEN:-}"
HEALTH_URL="${CF_HEALTH_URL:-https://panel.rainyclouds.sryze.cc/api/health}"
LOCAL_URL="${PANEL_LOCAL_URL:-http://127.0.0.1:8080/api/health}"
TOKEN_FILE="${HOME}/.rainyclouds_cf_token"
LOG_FILE="/tmp/cloudflared-rainyclouds.log"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --token)
      TUNNEL_TOKEN="${2:-}"
      shift 2
      ;;
    --url)
      HEALTH_URL="${2:-}"
      shift 2
      ;;
    *)
      shift
      ;;
  esac
done

if [[ -n "${TUNNEL_TOKEN}" ]]; then
  printf '%s' "${TUNNEL_TOKEN}" > "${TOKEN_FILE}"
  chmod 600 "${TOKEN_FILE}"
elif [[ -f "${TOKEN_FILE}" ]]; then
  TUNNEL_TOKEN="$(cat "${TOKEN_FILE}")"
fi

FAIL_COUNT=0
LAST_ACTION="Initialized"

start_tunnel() {
  if [[ -z "${TUNNEL_TOKEN}" ]]; then
    LAST_ACTION="ERROR: No CF_TUNNEL_TOKEN set"
    return 1
  fi
  if ! command -v cloudflared >/dev/null 2>&1; then
    LAST_ACTION="ERROR: cloudflared not installed"
    return 1
  fi
  systemctl stop cloudflared >/dev/null 2>&1 || true
  pkill -x cloudflared >/dev/null 2>&1 || true
  sleep 1
  nohup cloudflared tunnel run --token "${TUNNEL_TOKEN}" > "${LOG_FILE}" 2>&1 &
  LAST_ACTION="Reconnected tunnel at $(date '+%H:%M:%S')"
  FAIL_COUNT=0
}

check_tunnel() {
  local proc_ok=0
  if pgrep -x cloudflared >/dev/null 2>&1; then
    proc_ok=1
  fi

  local local_ok=0
  if command -v curl >/dev/null 2>&1 && curl -fsS --max-time 2 "${LOCAL_URL}" >/dev/null 2>&1; then
    local_ok=1
  fi

  local public_ok=0
  if [[ -n "${HEALTH_URL}" ]] && command -v curl >/dev/null 2>&1; then
    if curl -fsS --max-time 3 "${HEALTH_URL}" >/dev/null 2>&1; then
      public_ok=1
      FAIL_COUNT=0
    elif [[ ${local_ok} -eq 1 ]]; then
      FAIL_COUNT=$((FAIL_COUNT + 1))
    fi
  elif [[ ${proc_ok} -eq 1 ]]; then
    public_ok=1
  fi

  if [[ ${proc_ok} -eq 0 ]] || [[ ${FAIL_COUNT} -ge 3 ]]; then
    start_tunnel || true
  fi

  if [[ ${proc_ok} -eq 1 && ${public_ok} -eq 1 ]]; then
    TUNNEL_STATE="ONLINE"
  elif [[ ${proc_ok} -eq 1 ]]; then
    TUNNEL_STATE="CONNECTING (fails=${FAIL_COUNT})"
  else
    TUNNEL_STATE="DOWN"
  fi

  if [[ ${local_ok} -eq 1 ]]; then
    PANEL_STATE="ONLINE"
  else
    PANEL_STATE="OFFLINE"
  fi
}

trap 'echo ""; echo "Keep-alive stopped."; exit 0' INT TERM

while true; do
  check_tunnel
  clear
  cat << 'EOF'
  ======================================================================
           _____            _____ _   _ __     __
          |  __ \     /\   |_   _| \ | |\ \   / /
          | |__) |   /  \    | | |  \| | \ \_/ / 
          |  _  /   / /\ \   | | | . ` |  \   /  
          | | \ \  / ____ \ _| |_| |\  |   | |   
          |_|  \_\/_/    \_\_____|_| \_|   |_|   
                                                        RAINY CLOUDS
  ======================================================================
EOF
  printf "  Time: %s  |  Panel: %s  |  Tunnel: %s\n" "$(date '+%Y-%m-%d %H:%M:%S')" "${PANEL_STATE}" "${TUNNEL_STATE}"
  printf "  Status: %s\n" "${LAST_ACTION}"
  sleep 3
done
