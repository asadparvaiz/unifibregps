# Operations Guide

## Goal

This document explains how to deploy, run, watch, and troubleshoot the importer on Ubuntu when MariaDB is installed directly on the host.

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
MARIADB_HOST=host.docker.internal
MARIADB_ROOT_USER=root
MARIADB_ROOT_PASSWORD=replace_with_strong_root_password
MARIADB_PASSWORD=replace_with_strong_app_password
MARIADB_STAGING_PREFIX=unifibregps_staging
MARIADB_PROD_DATABASE=unifibregps_prod
MARIADB_USER=unifibre
JSON_SOURCE_DIR=/home/ora/depot/gps
JSON_INPUT_DIR=/json-source
JSON_ARCHIVE_DIR=/json-source/archive
JSON_FILE_PATTERN=*.json
FILE_STABLE_SECONDS=60
FILE_STABILITY_CHECK_INTERVAL=15
KEEP_STAGING_DB=false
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
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

## Regular execution

The standard operational command is:

```bash
./scripts/run_import.sh
```

What it does:

1. runs the importer container once
2. connects to the host MariaDB server
3. creates a new timestamped database
4. exits with the importer status code

## Event-driven execution

If files arrive by SFTP and you want import to start automatically on file completion, use the provided watcher service instead of cron.

Install it:

```bash
./scripts/install_systemd_units.sh
```

The watcher:

- runs the importer in `--watch` mode
- watches `JSON_SOURCE_DIR` using filesystem events
- triggers on new-file events and waits for file stability before import
- loads into staging, promotes to production, then archives the file

## Cron setup

Use cron only if you prefer scheduled polling. If you want immediate invocation when SFTP finishes a file, use the watcher service above.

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

### Run importer manually

```bash
docker compose run --rm importer
```

### View running containers

```bash
docker compose ps
```

### View host MariaDB status

```bash
systemctl status mariadb
```

### View watcher service status

```bash
sudo systemctl status unifibregps-watch.service
```

### View watcher logs

```bash
sudo journalctl -u unifibregps-watch.service -f
```

### View importer logs from a manual run

```bash
docker compose run --rm importer
```

### Open a MariaDB shell

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD"
```

### List generated import databases

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

### Query a specific run database

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" unifibregps_prod -e "SELECT COUNT(*) FROM import_batch;"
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
- `JSON_SOURCE_DIR` is wrong, the source directory is not mounted, or the drop folder does not contain a ready `.json` file.

Expected pattern:
- host path in `JSON_SOURCE_DIR`
- container path `/json-source`

Fix:
- verify the file exists in the host drop directory
- verify `JSON_SOURCE_DIR` points to that host directory
- verify the importer sees it under `/json-source`
- verify the file is older than the stability window and is not still being written

### Problem: watcher does not trigger on new SFTP files

Meaning:
- the watcher service is not running
- the importer image was not rebuilt after the watch-mode dependency was added
- `JSON_SOURCE_DIR` does not match the actual SFTP drop folder

Checks:

```bash
sudo systemctl status unifibregps-watch.service
```

```bash
sudo journalctl -u unifibregps-watch.service -n 100
```

Fix:
- rebuild the importer image
- confirm `.env` has the correct `JSON_SOURCE_DIR`
- restart the watcher service after config changes

### Problem: MariaDB connection retries then fails

Meaning:
- host MariaDB is not reachable from the importer container
- credentials are wrong
- bind address or firewall settings prevent access

Checks:

```bash
systemctl status mariadb
```

```bash
docker compose config
```

Fix:
- confirm `.env` values
- confirm the host MariaDB service is running
- confirm MariaDB listens on an address reachable from Docker
- confirm `MARIADB_HOST` is correct for the container's network path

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

The MariaDB data is stored by the host MariaDB installation. For production usage, decide how backups will be handled before relying on the database as the only source of truth.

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
