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

install_unit() {
  local unit_name="$1"
  local tmp_service
  tmp_service="$(mktemp)"
  sed \
    -e "s|/opt/unifibregps|${PROJECT_PATH}|g" \
    -e "s|User=ath|User=${SERVICE_USER}|g" \
    -e "s|Group=ath|Group=${SERVICE_GROUP}|g" \
    "${SYSTEMD_DIR}/${unit_name}" > "${tmp_service}"
  sudo cp "${tmp_service}" "/etc/systemd/system/${unit_name}"
  rm -f "${tmp_service}"
}

install_unit "unifibregps-sync.service"
install_unit "unifibregps-watch.service"

sudo systemctl daemon-reload
sudo systemctl enable --now unifibregps-sync.service
sudo systemctl enable --now unifibregps-watch.service

cat <<EOF
Installed systemd services.

Service user: ${SERVICE_USER}
Service group: ${SERVICE_GROUP}
Project path: ${PROJECT_PATH}

unifibregps-sync.service copies new files from JSON_DROP_DIR into the JSON_SOURCE_DIR inbox.
unifibregps-watch.service runs the importer container watching the inbox and archiving processed files.

Useful commands:
  sudo systemctl status unifibregps-sync.service unifibregps-watch.service
  sudo journalctl -u unifibregps-sync.service -f
  sudo journalctl -u unifibregps-watch.service -f
EOF
