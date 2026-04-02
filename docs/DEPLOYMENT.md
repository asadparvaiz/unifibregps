# Deployment Guide

## Goal

This document provides the complete deployment procedure for running the Unifibre GPS import utility on Ubuntu.

The deployment result is:

- MariaDB running on the Ubuntu host
- the importer packaged in Docker
- `.env` configured with credentials
- the JSON file mounted into the importer container
- optional automatic invocation when SFTP finishes writing a file into the drop folder
- staging databases promoted into a fixed production database

## Deployment summary

Each execution of the importer creates a database named:

- `unifibregps_staging_yyyymmddhhmmss`

The importer:

- reads the JSON file in streaming mode
- creates a fresh staging database
- creates the relational destination tables
- inserts the JSON records in batches
- promotes verified staging data into production
- archives processed files into a zip file

## Prerequisites

You need:

- an Ubuntu server or VM
- shell access with a user that can run Docker
- the project files copied to the server
- the source JSON file placed in the project directory

## Fast path

If you want a mostly automated setup after the project files are already on the server, use:

```bash
./scripts/deploy_ubuntu.sh --root-password 'strong_root_password' --app-password 'strong_app_password'
```

What it does:

- installs Docker if needed
- creates `.env` from `.env.example` if missing
- writes the required configuration values
- validates `docker compose`
- builds the importer image
- starts MariaDB
- runs the first import

If you want the script to prepare the environment but not start services yet:

```bash
./scripts/deploy_ubuntu.sh --root-password 'strong_root_password' --app-password 'strong_app_password' --skip-start
```

## Step 1: Confirm MariaDB is installed on the host

Check:

```bash
systemctl status mariadb
```

If MariaDB is not installed yet, install and configure it first. The importer expects an existing MariaDB server and credentials with permission to create databases and grant access.

## Step 2: Install Docker

Update apt metadata:

```bash
sudo apt update
```

Install Docker and the Compose plugin:

```bash
sudo apt install -y docker.io docker-compose-plugin
```

Enable and start Docker:

```bash
sudo systemctl enable docker
sudo systemctl start docker
```

Verify:

```bash
docker --version
docker compose version
```

## Step 3: Allow your user to run Docker

Add your user to the `docker` group:

```bash
sudo usermod -aG docker "$USER"
```

Then log out and back in, or start a new shell session and confirm:

```bash
docker ps
```

If this still fails, continue using `sudo` for Docker commands until group membership is active.

## Step 4: Create the deployment directory

Choose a stable path. Example:

```bash
sudo mkdir -p /opt/unifibregps
sudo chown "$USER":"$USER" /opt/unifibregps
```

Move into it:

```bash
cd /opt/unifibregps
```

## Step 5: Copy the project files

Copy the full project contents into `/opt/unifibregps`.

The directory should contain at least:

- `Dockerfile`
- `docker-compose.yml`
- `requirements.txt`
- `app/import_json.py`
- `scripts/run_import.sh`
- `.env.example`
- the JSON file to import

Verify:

```bash
ls -la
```

## Step 6: Confirm the JSON file is present

The source file must exist in the project directory because the container mounts the project as `/work`.

Example:

```bash
ls -lh *.json
```

If the filename is different from the default, you must update `.env` later.

## Step 7: Create the runtime environment file

Copy the template:

```bash
cp .env.example .env
```

Open it in an editor:

```bash
nano .env
```

Set the values explicitly:

```dotenv
MARIADB_HOST=host.docker.internal
MARIADB_ROOT_USER=root
MARIADB_ROOT_PASSWORD=replace_with_strong_root_password
MARIADB_STAGING_PREFIX=unifibregps_staging
MARIADB_PROD_DATABASE=unifibregps_prod
MARIADB_USER=unifibre
MARIADB_PASSWORD=replace_with_strong_app_password
MARIADB_PORT=3306
JSON_SOURCE_DIR=/home/ora/depot/gps
JSON_INPUT_DIR=/json-source
JSON_ARCHIVE_DIR=/json-source/archive
JSON_FILE_PATTERN=*.json
FILE_STABLE_SECONDS=60
FILE_STABILITY_CHECK_INTERVAL=15
BATCH_SIZE=500
LOG_LEVEL=INFO
```

Notes:

- `MARIADB_ROOT_PASSWORD` is used by the importer to create a new database on each run.
- `MARIADB_HOST` must point to the host MariaDB server as seen from inside the container.
- `MARIADB_STAGING_PREFIX` controls the per-run staging database names.
- `MARIADB_PROD_DATABASE` is the fixed production database that receives promoted data.
- `JSON_SOURCE_DIR` must point to the host folder where SFTP drops the JSON files.
- `JSON_INPUT_DIR` is the corresponding in-container path used by the importer.
- `JSON_ARCHIVE_DIR` is where successfully processed files are zipped and moved.
- `FILE_STABLE_SECONDS` and `FILE_STABILITY_CHECK_INTERVAL` control when a newly delivered file is treated as complete.
- `BATCH_SIZE` can be increased later if the server has good resources.
- the bootstrap script can write this file for you automatically

## Step 8: Protect the environment file

Restrict permissions:

```bash
chmod 600 .env
```

Verify:

```bash
ls -l .env
```

## Step 9: Make the runner executable

```bash
chmod +x scripts/run_import.sh
```

Verify:

```bash
ls -l scripts/run_import.sh
```

## Step 10: Validate the Docker Compose configuration

Run:

```bash
docker compose config
```

This should render the merged configuration without errors.

## Step 11: Build the importer image

Run:

```bash
docker compose build importer
```

This installs Python dependencies and creates the importer image.

## Step 12: Run the first import

Run:

```bash
./scripts/run_import.sh
```

What should happen:

1. the importer container runs once
2. it connects to the host MariaDB instance
3. a new staging database named like `unifibregps_staging_20260330143015` is created
4. `import_batch`, `tickets`, and the child history tables are created in that staging database
5. the JSON file is imported in batches
6. the loaded batch is promoted into `unifibregps_prod`

## Step 13: Enable automatic invocation on file arrival

If you want the import to start when SFTP finishes writing a file into `/home/ora/depot/gps`, install the watcher service:

```bash
./scripts/install_systemd_units.sh
```

This installs and starts:

- `unifibregps-watch.service`

The watcher runs the importer in watch mode and uses filesystem events to trigger on:

- `close_write`
- `moved_to`

## Step 14: Verify the watcher

```bash
sudo systemctl status unifibregps-watch.service
```

```bash
sudo journalctl -u unifibregps-watch.service -f
```

## Step 15: Verify the import succeeded

List the created databases:

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

Pick the newest database and count rows:

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" unifibregps_prod -e "SELECT COUNT(*) AS rows_loaded FROM tickets;"
```

Inspect a few sample records:

```bash
mariadb -h"$MARIADB_HOST" -u"$MARIADB_ROOT_USER" -p"$MARIADB_ROOT_PASSWORD" unifibregps_prod -e "SELECT id_ticket, ref_demande, statut FROM tickets LIMIT 10;"
```

## Step 16: Configure scheduled execution with cron

Skip this if you are using the watcher service and do not want scheduled polling.

Open the crontab:

```bash
crontab -e
```

Add a daily schedule at 02:30:

```cron
30 2 * * * cd /opt/unifibregps && /opt/unifibregps/scripts/run_import.sh >> /var/log/unifibregps-import.log 2>&1
```

This will:

- run the importer every day
- append logs to `/var/log/unifibregps-import.log`
- create a new timestamped database on each run

## Step 17: Verify cron and logs

Check the log file after the first scheduled run:

```bash
tail -n 100 /var/log/unifibregps-import.log
```

Search for errors:

```bash
grep -i "error" /var/log/unifibregps-import.log
```

You can also test the same command manually:

```bash
cd /opt/unifibregps && /opt/unifibregps/scripts/run_import.sh
```

## Step 18: Operating the deployment

Useful commands:

Run importer manually:

```bash
docker compose run --rm importer
```

List containers:

```bash
docker compose ps
```

List generated databases:

```bash
mariadb -h"$MARIADB_HOST" -uroot -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

Query a specific run:

```bash
mariadb -h"$MARIADB_HOST" -uroot -p"$MARIADB_ROOT_PASSWORD" unifibregps_20260330143015 -e "SELECT COUNT(*) FROM tickets;"
```

## Step 19: Plan retention for old databases

Because each run creates a new database, storage will grow over time.

You should decide:

- how many historical import databases to keep
- whether to back them up before deletion
- how often to purge older databases

Typical options:

- keep the last 7 databases
- keep the last 30 databases
- keep all databases for a fixed compliance period

## Step 20: Backup considerations

At minimum, back up:

- the project directory
- `.env`
- the MariaDB data volume
- any timestamped databases that must be retained long-term

## Step 21: Updating the deployment

When you change the importer code:

1. copy the updated files to the server
2. rebuild the importer image
3. run a manual import
4. verify the new timestamped database and row count
5. keep cron enabled only after validation

Commands:

```bash
cd /opt/unifibregps
docker compose build importer
./scripts/run_import.sh
```

## Bootstrap script reference

The deployment helper script is:

- `scripts/deploy_ubuntu.sh`

Help output:

```bash
./scripts/deploy_ubuntu.sh --help
```

Common example:

```bash
./scripts/deploy_ubuntu.sh \
  --root-password 'strong_root_password' \
  --app-password 'strong_app_password' \
  --json-file /work/PT5_bdf_tickets_20260308_20260308020002.json
```

## Troubleshooting quick reference

### Docker daemon not available

Check:

```bash
systemctl status docker
docker ps
```

### Compose config fails

Check:

```bash
docker compose config
```

### JSON file not found

Check:

```bash
ls -lh *.json
grep '^JSON_SOURCE_DIR=' .env
```

`JSON_SOURCE_DIR` must point to the host folder containing the incoming JSON files.

### MariaDB starts but importer cannot connect

Check:

```bash
systemctl status mariadb
docker compose config
```

### Import succeeded but you do not know the new database name

Run:

```bash
mariadb -h"$MARIADB_HOST" -uroot -p"$MARIADB_ROOT_PASSWORD" -e "SHOW DATABASES LIKE 'unifibregps_%';"
```

## Completion checklist

Deployment is complete when all of the following are true:

- Docker is installed and running
- the project is present in `/opt/unifibregps` or another stable path
- `.env` contains real passwords
- `docker compose config` succeeds
- `docker compose build importer` succeeds
- `./scripts/run_import.sh` succeeds
- at least one `unifibregps_staging_yyyymmddhhmmss` database exists
- `tickets` contains rows in the newest database
- cron is configured and logging to a file
