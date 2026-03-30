# Unifibre GPS JSON Importer

This project imports the JSON file in this folder into a new MariaDB database using a streaming Python importer. The importer runs in Docker and connects to a MariaDB server already installed on the Ubuntu host. Each run creates a fresh database named `unifibregps_yyyymmddhhmmss`.

## What it does

- Streams the top-level JSON array with `ijson`.
- Imports the top-level ticket fields into SQL columns in a relational table.
- Imports nested arrays into separate child tables instead of storing raw JSON.
- Creates a fresh destination database on each run using a timestamp suffix.
- Creates the destination table automatically inside that database.
- Preserves ticket histories in dedicated SQL tables.

## Files

- `app/import_json.py`: streaming importer
- `docker-compose.yml`: one-shot importer service
- `.env.example`: environment template for database credentials and runtime settings
- `scripts/run_import.sh`: wrapper that is suitable for cron
- `scripts/deploy_ubuntu.sh`: Ubuntu bootstrap script for deployment
- `docs/ARCHITECTURE.md`: system architecture and data flow
- `docs/IMPLEMENTATION.md`: code walkthrough and runtime behavior
- `docs/DECISIONS.md`: implementation decisions and tradeoffs
- `docs/TECHNOLOGIES.md`: technologies used and why they were chosen
- `docs/SCHEMA.md`: database schema and query examples
- `docs/OPERATIONS.md`: Ubuntu deployment, cron, and troubleshooting
- `docs/DEPLOYMENT.md`: step-by-step Ubuntu deployment procedure

## Ubuntu setup

1. Install Docker Engine and Docker Compose plugin.
2. Copy the env template:

```bash
cp .env.example .env
```

3. Edit `.env` and set strong values for:

```dotenv
MARIADB_ROOT_PASSWORD=...
MARIADB_PASSWORD=...
MARIADB_HOST=host.docker.internal
MARIADB_DATABASE_PREFIX=unifibregps
JSON_SOURCE_DIR=/home/ora/depot/gps
JSON_FILE=/json-source/PT5_bdf_tickets_20260308_20260308020002.json
```

4. Make the runner executable:

```bash
chmod +x scripts/run_import.sh
```

Bootstrap script:

```bash
./scripts/deploy_ubuntu.sh --root-password 'strong_root_password' --app-password 'strong_app_password'
```

## First run

```bash
docker compose build importer
./scripts/run_import.sh
```

## Query the imported data

```bash
mariadb -h"$MARIADB_HOST" -uroot -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

## Cron example

This example runs every day at 02:30 on Ubuntu:

```cron
30 2 * * * cd /path/to/unifibregps && /usr/bin/docker compose run --rm importer >> /var/log/unifibregps-import.log 2>&1
```

If you prefer to keep cron simpler, use the wrapper script:

```cron
30 2 * * * cd /path/to/unifibregps && /path/to/unifibregps/scripts/run_import.sh >> /var/log/unifibregps-import.log 2>&1
```

## Notes

- The importer container reads the project from `/work` and the source JSON directory from `JSON_SOURCE_DIR` mounted as `/json-source`.
- `JSON_FILE` in `.env` must point to the file path as seen inside the container.
- `MARIADB_HOST` should point to the MariaDB server reachable from the importer container. On Ubuntu with MariaDB on the same host, `host.docker.internal` works through Docker's `host-gateway` mapping.
- The importer uses root-level MariaDB credentials to create a new database and then grants the app user access to it.
- The importer creates a new database on every run using `MARIADB_DATABASE_PREFIX` plus the current timestamp.
- The current schema uses a relational model: `tickets`, `ticket_phase_history`, `ticket_demande_history`, and `ticket_propositions`.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md)
- [docs/DECISIONS.md](docs/DECISIONS.md)
- [docs/TECHNOLOGIES.md](docs/TECHNOLOGIES.md)
- [docs/SCHEMA.md](docs/SCHEMA.md)
- [docs/OPERATIONS.md](docs/OPERATIONS.md)
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
