#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SYSTEMD_DIR="${PROJECT_DIR}/systemd"

SERVICE_USER="${SERVICE_USER:-$(id -un)}"
SERVICE_GROUP="${SERVICE_GROUP:-$(id -gn)}"
PROJECT_PATH="${PROJECT_PATH:-${PROJECT_DIR}}"

require_command() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Required command not found: $cmd" >&2
    exit 1
  fi
}

require_command sudo
require_command sed
require_command systemctl

tmp_service="$(mktemp)"
trap 'rm -f "$tmp_service"' EXIT

sed \
  -e "s|/opt/unifibregps|${PROJECT_PATH}|g" \
  -e "s|User=ath|User=${SERVICE_USER}|g" \
  -e "s|Group=ath|Group=${SERVICE_GROUP}|g" \
  "${SYSTEMD_DIR}/unifibregps-watch.service" > "${tmp_service}"

sudo cp "${tmp_service}" /etc/systemd/system/unifibregps-watch.service
sudo systemctl daemon-reload
sudo systemctl enable --now unifibregps-watch.service

cat <<EOF
Installed systemd watcher service.

Service user: ${SERVICE_USER}
Service group: ${SERVICE_GROUP}
Project path: ${PROJECT_PATH}

Useful commands:
  sudo systemctl status unifibregps-watch.service
  sudo journalctl -u unifibregps-watch.service -f
EOF
