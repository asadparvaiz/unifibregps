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
  --staging-prefix <value>        Default: unifibregps_staging
  --prod-db <value>               Default: unifibregps_prod
  --json-source-dir <value>       Host path. Default: /home/ora/depot/gps
  --json-pattern <value>          Default: *.json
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
    --json-source-dir /home/ora/depot/gps \
    --staging-prefix unifibregps_staging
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
STAGING_PREFIX="unifibregps_staging"
PROD_DB="unifibregps_prod"
JSON_SOURCE_DIR="/home/ora/depot/gps"
JSON_PATTERN="*.json"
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
    --staging-prefix)
      STAGING_PREFIX="${2:-}"
      shift 2
      ;;
    --prod-db)
      PROD_DB="${2:-}"
      shift 2
      ;;
    --json-source-dir)
      JSON_SOURCE_DIR="${2:-}"
      shift 2
      ;;
    --json-pattern)
      JSON_PATTERN="${2:-}"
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

if [[ ! -d "${JSON_SOURCE_DIR}" ]]; then
  echo "Warning: JSON source directory not found: ${JSON_SOURCE_DIR}" >&2
  echo "Continuing, but you should verify --json-source-dir points to the SFTP drop folder." >&2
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
upsert_env "MARIADB_ROOT_USER" "$APP_USER"
upsert_env "MARIADB_STAGING_PREFIX" "$STAGING_PREFIX"
upsert_env "MARIADB_PROD_DATABASE" "$PROD_DB"
upsert_env "MARIADB_USER" "$APP_USER"
upsert_env "MARIADB_PASSWORD" "$APP_PASSWORD"
upsert_env "MARIADB_PORT" "$MARIADB_PORT"
upsert_env "JSON_SOURCE_DIR" "$JSON_SOURCE_DIR"
upsert_env "JSON_INPUT_DIR" "/json-source"
upsert_env "JSON_ARCHIVE_DIR" "/json-source/archive"
upsert_env "JSON_FILE_PATTERN" "$JSON_PATTERN"
upsert_env "FILE_STABLE_SECONDS" "60"
upsert_env "FILE_STABILITY_CHECK_INTERVAL" "15"
upsert_env "KEEP_STAGING_DB" "false"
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
JSON source dir: $JSON_SOURCE_DIR
Database host: $DB_HOST
Staging prefix: $STAGING_PREFIX
Production database: $PROD_DB

Next useful commands:
  mariadb -h "$DB_HOST" -u"$APP_USER" -p"\$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE '${STAGING_PREFIX}_%';"
  tail -n 100 /var/log/unifibregps-import.log
EOF
