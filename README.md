# Unifibre GPS JSON Importer

This project imports the JSON file in this folder into a new MariaDB database using a streaming Python importer. It is packaged with Docker and designed to be run repeatedly from Ubuntu cron without loading the whole file into memory. Each run creates a fresh database named `unifibregps_yyyymmddhhmmss`.

## What it does

- Streams the top-level JSON array with `ijson`.
- Stores each source record as JSON in MariaDB.
- Extracts a few searchable fields such as `id_ticket`, `ref_demande`, `statut`, and dates.
- Creates a fresh destination database on each run using a timestamp suffix.
- Creates the destination table automatically inside that database.
- Uses a SHA-256 hash of the normalized record as a unique key inside each run-specific database.

## Files

- `app/import_json.py`: streaming importer
- `docker-compose.yml`: MariaDB plus one-shot importer service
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
MARIADB_DATABASE_PREFIX=unifibregps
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
docker compose exec mariadb mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

## Cron example

This example runs every day at 02:30 on Ubuntu:

```cron
30 2 * * * cd /path/to/unifibregps && /usr/bin/docker compose up -d mariadb && /usr/bin/docker compose run --rm importer >> /var/log/unifibregps-import.log 2>&1
```

If you prefer to keep cron simpler, use the wrapper script:

```cron
30 2 * * * cd /path/to/unifibregps && /path/to/unifibregps/scripts/run_import.sh >> /var/log/unifibregps-import.log 2>&1
```

## Notes

- The importer container reads the JSON file from the project directory mounted as `/work`.
- `JSON_FILE` in `.env` must point to the file path as seen inside the container.
- The importer uses root-level MariaDB credentials to create a new database and then grants the app user access to it.
- The importer creates a new database on every run using `MARIADB_DATABASE_PREFIX` plus the current timestamp.
- The current schema keeps each original record in the `payload` JSON column so nested arrays are preserved.

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md)
- [docs/DECISIONS.md](docs/DECISIONS.md)
- [docs/TECHNOLOGIES.md](docs/TECHNOLOGIES.md)
- [docs/SCHEMA.md](docs/SCHEMA.md)
- [docs/OPERATIONS.md](docs/OPERATIONS.md)
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
