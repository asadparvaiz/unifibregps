# Unifibre GPS JSON Importer

This project imports incoming JSON files into MariaDB using a streaming Python importer. New files delivered to the SFTP drop folder are copied into a local inbox (the drop folder itself is never modified). The importer runs in Docker, watches the inbox for new files, loads each file into a fresh staging database, verifies the load, promotes it into a fixed production database, then archives the processed file as a .tar.gz.

## What it does

- Streams the top-level JSON array with `ijson`.
- Imports the top-level ticket fields into SQL columns in a relational table.
- Imports nested arrays into separate child tables instead of storing raw JSON.
- Can watch the JSON drop folder for new files using filesystem events.
- Loads each file into a fresh staging database using a timestamp suffix.
- Promotes a verified staging load into a fixed production database.
- Preserves ticket histories in dedicated SQL tables.
- Compresses successfully imported JSON files as .tar.gz and moves them into an archive folder.

## Files

- `app/import_json.py`: streaming importer
- `docker-compose.yml`: one-shot importer service
- `.env.example`: environment template for database credentials and runtime settings
- `scripts/run_import.sh`: wrapper that is suitable for cron
- `scripts/deploy_ubuntu.sh`: Ubuntu bootstrap script for deployment
- `scripts/watch_json_drop.sh`: inotify watcher for SFTP-delivered files
- `scripts/sync_drop_to_inbox.sh`: inotify watcher that copies new files from the SFTP drop folder into the inbox
- `scripts/install_systemd_units.sh`: installs the systemd sync and watcher services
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
MARIADB_STAGING_PREFIX=unifibregps_staging
MARIADB_PROD_DATABASE=unifibregps_prod
JSON_DROP_DIR=/home/ora/depot/gps
JSON_SOURCE_DIR=/home/ora/depot/gps-inbox
JSON_INPUT_DIR=/json-source
JSON_ARCHIVE_DIR=/json-source/archive
JSON_FILE_PATTERN=*.json
FILE_STABLE_SECONDS=60
FILE_STABILITY_CHECK_INTERVAL=15
KEEP_STAGING_DB=false
```

4. Make the runner executable:

```bash
chmod +x scripts/run_import.sh
```

Bootstrap script:

```bash
./scripts/deploy_ubuntu.sh --root-password 'strong_root_password' --app-password 'strong_app_password'
```

Automatic invocation on file arrival:

```bash
./scripts/install_systemd_units.sh
```

## First run

```bash
docker compose build importer
./scripts/run_import.sh
```

Watch mode:

```bash
./scripts/watch_json_drop.sh
```

## Query the imported data

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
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

If you want imports to start when SFTP finishes writing a file into the drop folder, install the `unifibregps-sync` and `unifibregps-watch` systemd services instead of cron. `unifibregps-sync` copies new files from `JSON_DROP_DIR` into the `JSON_SOURCE_DIR` inbox, and `unifibregps-watch` runs the importer container watching the inbox.

## Notes

- The importer container reads the project from `/work` and the inbox JSON directory from `JSON_SOURCE_DIR` mounted as `/json-source`.
- `JSON_DROP_DIR` is the real SFTP drop folder. It is only ever read from; files are copied (never moved or deleted) into the `JSON_SOURCE_DIR` inbox by `scripts/sync_drop_to_inbox.sh`.
- If Docker is installed via snap, bind mounts outside `$HOME` (e.g. under `/data`) silently mount as empty directories. Make sure `JSON_SOURCE_DIR` (the inbox) lives under your home directory in that case.
- The importer scans `JSON_INPUT_DIR` for matching files from `JSON_FILE_PATTERN`.
- `FILE_STABLE_SECONDS` and `FILE_STABILITY_CHECK_INTERVAL` control when a newly delivered SFTP file is considered safe to process.
- Each file is loaded into a staging database named from `MARIADB_STAGING_PREFIX`.
- Successful staging loads are promoted into `MARIADB_PROD_DATABASE`.
- By default the staging database is dropped after promotion; set `KEEP_STAGING_DB=true` if you want to keep it.
- After a successful import, the inbox copy of the file is compressed as `.tar.gz` and moved into `JSON_ARCHIVE_DIR`.
- `MARIADB_HOST` should point to the MariaDB server reachable from the importer container. On Ubuntu with MariaDB on the same host, `host.docker.internal` works through Docker's `host-gateway` mapping.
- The importer uses the configured admin credentials to create staging and production databases and then grants the app user access to them.
- The current schema uses a relational model: `import_batch`, `tickets`, `ticket_phase_history`, `ticket_demande_history`, and `ticket_propositions`.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md)
- [docs/DECISIONS.md](docs/DECISIONS.md)
- [docs/TECHNOLOGIES.md](docs/TECHNOLOGIES.md)
- [docs/SCHEMA.md](docs/SCHEMA.md)
- [docs/OPERATIONS.md](docs/OPERATIONS.md)
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
