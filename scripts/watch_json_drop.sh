#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

cd "${PROJECT_DIR}"

if [[ ! -f ".env" ]]; then
  echo ".env not found in ${PROJECT_DIR}" >&2
  exit 1
fi

set -a
source .env
set +a

DROP_DIR="${JSON_SOURCE_DIR:-}"
if [[ -z "${DROP_DIR}" ]]; then
  echo "JSON_SOURCE_DIR is not set in .env" >&2
  exit 1
fi

if [[ ! -d "${DROP_DIR}" ]]; then
  echo "JSON_SOURCE_DIR does not exist: ${DROP_DIR}" >&2
  exit 1
fi

if ! command -v inotifywait >/dev/null 2>&1; then
  echo "inotifywait not found. Install inotify-tools." >&2
  exit 1
fi

echo "Watching ${DROP_DIR} for close_write and moved_to events"

while true; do
  inotifywait -q -e close_write -e moved_to "${DROP_DIR}"
  "${PROJECT_DIR}/scripts/run_import.sh"
done
