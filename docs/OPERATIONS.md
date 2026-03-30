# Operations Guide

## Goal

This document explains how to deploy, run, schedule, and troubleshoot the importer on Ubuntu.

## Prerequisites

Install these on the Ubuntu host:

- Docker Engine
- Docker Compose plugin
- permissions to run Docker commands

Verify installation:

```bash
docker --version
docker compose version
```

## Initial deployment

### 1. Place the project on the server

Example path:

```bash
/opt/unifibregps
```

Make sure the JSON file is present in the project directory.

### 2. Configure environment variables

Copy the template if needed:

```bash
cp .env.example .env
```

Edit `.env` and set at least:

```dotenv
MARIADB_ROOT_PASSWORD=replace_with_strong_root_password
MARIADB_PASSWORD=replace_with_strong_app_password
MARIADB_BOOTSTRAP_DATABASE=unifibregps_bootstrap
MARIADB_DATABASE_PREFIX=unifibregps
MARIADB_USER=unifibre
JSON_FILE=/work/PT5_bdf_tickets_20260308_20260308020002.json
```

### 3. Build the importer image

```bash
docker compose build importer
```

### 4. Run the first import

```bash
./scripts/run_import.sh
```

### 5. Verify data loaded

```bash
docker compose exec mariadb mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

## Regular execution

The standard operational command is:

```bash
./scripts/run_import.sh
```

What it does:

1. starts MariaDB if needed
2. runs the importer container once
3. creates a new timestamped database
4. exits with the importer status code

## Cron setup

Edit the crontab:

```bash
crontab -e
```

Example daily run at 02:30:

```cron
30 2 * * * cd /opt/unifibregps && /opt/unifibregps/scripts/run_import.sh >> /var/log/unifibregps-import.log 2>&1
```

## Log handling

Because the importer writes logs to standard output, cron can redirect them directly to a file.

Example log file:

```bash
/var/log/unifibregps-import.log
```

Useful log checks:

```bash
tail -n 100 /var/log/unifibregps-import.log
```

```bash
grep -i "error" /var/log/unifibregps-import.log
```

## Common commands

### Start MariaDB only

```bash
docker compose up -d mariadb
```

### Run importer manually

```bash
docker compose run --rm importer
```

### View running containers

```bash
docker compose ps
```

### View MariaDB logs

```bash
docker compose logs mariadb
```

### View importer logs from a manual run

```bash
docker compose run --rm importer
```

### Open a MariaDB shell

```bash
docker compose exec mariadb mariadb -uunifibre -p
```

### List generated import databases

```bash
docker compose exec mariadb mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

### Query a specific run database

```bash
docker compose exec mariadb mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" unifibregps_20260330140500 -e "SELECT COUNT(*) FROM ticket_imports;"
```

## Troubleshooting

### Problem: `Cannot connect to the Docker daemon`

Meaning:
- Docker is not running, or the current user does not have permission to access it.

Checks:

```bash
systemctl status docker
```

```bash
docker ps
```

Fix:
- start Docker
- add the user to the `docker` group if appropriate
- log out and back in after group changes

### Problem: importer says JSON file not found

Meaning:
- `JSON_FILE` in `.env` does not match the path inside the container.

Expected pattern:
- `/work/<filename>.json`

Fix:
- verify the file exists in the project directory
- verify `JSON_FILE` points to the mounted container path, not the host absolute path

### Problem: MariaDB connection retries then fails

Meaning:
- database container did not start cleanly
- credentials are wrong
- bootstrap database is invalid

Checks:

```bash
docker compose logs mariadb
```

```bash
docker compose config
```

Fix:
- confirm `.env` values
- confirm the MariaDB container is healthy
- remove and recreate the database container only if you intend to reset the database

### Problem: import is slower than expected

Possible causes:
- small host resources
- slow disk
- conservative batch size

Actions:
- increase `BATCH_SIZE`
- ensure Docker has enough CPU and memory
- verify host disk performance

### Problem: cron runs manually but not on schedule

Meaning:
- cron uses a minimal environment and different working directory assumptions.

Fix:
- use absolute paths in crontab
- redirect output to a log file
- ensure the script is executable
- ensure the user running cron has Docker access

### Problem: too many databases accumulate over time

Meaning:
- each run creates a new database by design

Fix options:
- define a retention policy
- periodically dump and archive old databases
- drop old databases once they are no longer needed

## Backup considerations

The MariaDB data is stored in the Docker volume `mariadb_data`. For production usage, decide how backups will be handled before relying on the database as the only source of truth.

At minimum, back up:

- the project directory
- `.env`
- the MariaDB volume or SQL dumps
- the list of generated timestamped databases that must be retained

## Safe change process

When changing the importer:

1. update code
2. rebuild the importer image
3. run a manual import
4. verify row counts and logs
5. leave cron enabled only after validation
