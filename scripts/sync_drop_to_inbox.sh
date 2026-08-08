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

# Track which drop-folder files have already been copied into the inbox,
# using durable marker files that are independent of the inbox itself.
# The importer archives (moves) files out of the inbox after import, so
# comparing against the live inbox contents would cause every already
# processed file to be endlessly re-copied and re-imported.
STATE_DIR="${PROJECT_DIR}/var/synced-markers"

mkdir -p "${INBOX_DIR}" "${STATE_DIR}"

if ! command -v inotifywait >/dev/null 2>&1; then
  echo "inotifywait not found. Install inotify-tools." >&2
  exit 1
fi

sync_new_files() {
  local file name marker
  shopt -s nullglob
  for file in "${DROP_DIR}"/${FILE_PATTERN}; do
    [[ -f "${file}" ]] || continue
    name="$(basename "${file}")"
    marker="${STATE_DIR}/${name}.synced"
    if [[ -e "${marker}" ]]; then
      continue
    fi
    cp -p "${file}" "${INBOX_DIR}/${name}.part"
    mv "${INBOX_DIR}/${name}.part" "${INBOX_DIR}/${name}"
    touch "${marker}"
    echo "Copied ${name} into inbox ${INBOX_DIR}"
  done
  shopt -u nullglob
}

echo "Watching ${DROP_DIR} for close_write and moved_to events"
echo "New files are copied (never moved) into inbox ${INBOX_DIR}"

# Pick up anything already sitting in the drop folder at startup.
sync_new_files

while true; do
  inotifywait -q -e close_write -e moved_to "${DROP_DIR}"
  sync_new_files
done
