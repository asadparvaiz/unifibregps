#!/usr/bin/env bash
set -euo pipefail

# Watches the real SFTP drop folder (JSON_DROP_DIR) and copies newly arrived
# files into our own working inbox (JSON_SOURCE_DIR). Files in the drop
# folder are only ever read/copied, never moved or deleted, since that
# folder is shared SFTP-delivered storage. The importer container watches
# the inbox directory separately and archives files there once imported.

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

DROP_DIR="${JSON_DROP_DIR:-}"
if [[ -z "${DROP_DIR}" ]]; then
  echo "JSON_DROP_DIR is not set in .env" >&2
  exit 1
fi

if [[ ! -d "${DROP_DIR}" ]]; then
  echo "JSON_DROP_DIR does not exist: ${DROP_DIR}" >&2
  exit 1
fi

INBOX_DIR="${JSON_SOURCE_DIR:-}"
if [[ -z "${INBOX_DIR}" ]]; then
  echo "JSON_SOURCE_DIR (inbox) is not set in .env" >&2
  exit 1
fi

FILE_PATTERN="${JSON_FILE_PATTERN:-*.json}"

mkdir -p "${INBOX_DIR}"

if ! command -v inotifywait >/dev/null 2>&1; then
  echo "inotifywait not found. Install inotify-tools." >&2
  exit 1
fi

if ! command -v rsync >/dev/null 2>&1; then
  echo "rsync not found. Install rsync." >&2
  exit 1
fi

sync_new_files() {
  rsync -a --ignore-existing --include="${FILE_PATTERN}" --exclude='*' \
    "${DROP_DIR}/" "${INBOX_DIR}/"
}

echo "Watching ${DROP_DIR} for close_write and moved_to events"
echo "New files are copied (never moved) into inbox ${INBOX_DIR}"

# Pick up anything already sitting in the drop folder at startup.
sync_new_files

while true; do
  inotifywait -q -e close_write -e moved_to "${DROP_DIR}"
  sync_new_files
done
