#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

usage() {
  cat <<'EOF'
Usage:
  scripts/deploy_ubuntu.sh --root-password <password> --app-password <password> [options]

Options:
  --root-password <value>         Required. MariaDB root password.
  --app-password <value>          Required. MariaDB application user password.
  --db-host <value>               Default: host.docker.internal
  --app-user <value>              Default: unifibre
  --db-prefix <value>             Default: unifibregps
  --json-file <value>             Container path. Default: /work/PT5_bdf_tickets_20260308_20260308020002.json
  --batch-size <value>            Default: 500
  --mariadb-port <value>          Default: 3306
  --log-level <value>             Default: INFO
  --skip-install                  Skip Docker package installation.
  --skip-start                    Skip starting MariaDB and skip first import.
  --help                          Show this help.

Examples:
  scripts/deploy_ubuntu.sh \
    --root-password 'strong_root_password' \
    --app-password 'strong_app_password'

  scripts/deploy_ubuntu.sh \
    --root-password 'strong_root_password' \
    --app-password 'strong_app_password' \
    --json-file /work/my_export.json \
    --db-prefix unifibregps
EOF
}

require_command() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Required command not found: $cmd" >&2
    exit 1
  fi
}

upsert_env() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" .env; then
    sed -i.bak "s|^${key}=.*|${key}=${value}|" .env
  else
    printf '%s=%s\n' "$key" "$value" >> .env
  fi
}

ROOT_PASSWORD=""
APP_PASSWORD=""
DB_HOST="host.docker.internal"
APP_USER="unifibre"
DB_PREFIX="unifibregps"
JSON_FILE="/work/PT5_bdf_tickets_20260308_20260308020002.json"
BATCH_SIZE="500"
MARIADB_PORT="3306"
LOG_LEVEL="INFO"
SKIP_INSTALL="0"
SKIP_START="0"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --root-password)
      ROOT_PASSWORD="${2:-}"
      shift 2
      ;;
    --app-password)
      APP_PASSWORD="${2:-}"
      shift 2
      ;;
    --db-host)
      DB_HOST="${2:-}"
      shift 2
      ;;
    --app-user)
      APP_USER="${2:-}"
      shift 2
      ;;
    --db-prefix)
      DB_PREFIX="${2:-}"
      shift 2
      ;;
    --json-file)
      JSON_FILE="${2:-}"
      shift 2
      ;;
    --batch-size)
      BATCH_SIZE="${2:-}"
      shift 2
      ;;
    --mariadb-port)
      MARIADB_PORT="${2:-}"
      shift 2
      ;;
    --log-level)
      LOG_LEVEL="${2:-}"
      shift 2
      ;;
    --skip-install)
      SKIP_INSTALL="1"
      shift
      ;;
    --skip-start)
      SKIP_START="1"
      shift
      ;;
    --help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ -z "$ROOT_PASSWORD" || -z "$APP_PASSWORD" ]]; then
  echo "--root-password and --app-password are required." >&2
  usage >&2
  exit 1
fi

cd "$PROJECT_DIR"

if [[ ! -f ".env.example" ]]; then
  echo "Missing .env.example in $PROJECT_DIR" >&2
  exit 1
fi

if [[ ! -f "$PROJECT_DIR/${JSON_FILE#/work/}" && "$JSON_FILE" == /work/* ]]; then
  echo "Warning: JSON file not found at expected host path: $PROJECT_DIR/${JSON_FILE#/work/}" >&2
  echo "Continuing, but you should verify --json-file matches a file in the project directory." >&2
fi

if [[ "$SKIP_INSTALL" != "1" ]]; then
  if ! command -v docker >/dev/null 2>&1; then
    require_command sudo
    require_command apt
    require_command systemctl
    sudo apt update
    sudo apt install -y docker.io docker-compose-plugin
    sudo systemctl enable docker
    sudo systemctl start docker
  fi
fi

require_command docker

if [[ ! -f ".env" ]]; then
  cp .env.example .env
fi

upsert_env "MARIADB_ROOT_PASSWORD" "$ROOT_PASSWORD"
upsert_env "MARIADB_HOST" "$DB_HOST"
upsert_env "MARIADB_ROOT_USER" "root"
upsert_env "MARIADB_DATABASE_PREFIX" "$DB_PREFIX"
upsert_env "MARIADB_USER" "$APP_USER"
upsert_env "MARIADB_PASSWORD" "$APP_PASSWORD"
upsert_env "MARIADB_PORT" "$MARIADB_PORT"
upsert_env "JSON_FILE" "$JSON_FILE"
upsert_env "BATCH_SIZE" "$BATCH_SIZE"
upsert_env "LOG_LEVEL" "$LOG_LEVEL"

chmod 600 .env
chmod +x scripts/run_import.sh

docker compose config >/dev/null
docker compose build importer

if [[ "$SKIP_START" != "1" ]]; then
  ./scripts/run_import.sh
fi

rm -f .env.bak

cat <<EOF
Deployment bootstrap completed.

Project directory: $PROJECT_DIR
JSON file: $JSON_FILE
Database host: $DB_HOST
Database prefix: $DB_PREFIX

Next useful commands:
  mariadb -h "$DB_HOST" -uroot -p"\$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE '${DB_PREFIX}_%';"
  tail -n 100 /var/log/unifibregps-import.log
EOF
