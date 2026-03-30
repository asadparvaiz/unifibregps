# Implementation Guide

## Code layout

- `app/import_json.py`
  - Main importer logic.
- `scripts/run_import.sh`
  - Host-side entrypoint for manual or cron execution.
- `docker-compose.yml`
  - Defines the database and importer containers.
- `Dockerfile`
  - Builds the importer image.
- `.env`
  - Runtime configuration and credentials.

## Importer flow

The importer in `app/import_json.py` follows this sequence:

1. Load runtime settings from environment variables.
2. Validate that the JSON file exists.
3. Connect to MariaDB with retry logic using root-level credentials.
4. Create a fresh database using `MARIADB_DATABASE_PREFIX` plus the current timestamp.
5. Grant the configured application user access to that database.
6. Create the destination table if it does not exist.
7. Stream records from the JSON array using `ijson.items(..., "item")`.
8. Transform each record into a `RecordRow`.
9. Batch insert into MariaDB with `executemany`.
10. Commit each batch.
11. Exit with a non-zero status if any step fails.

## Key functions

### `env`

Reads required environment variables and fails early if one is missing. This prevents partial execution with invalid configuration.

### `parse_fr_datetime`

Parses source date strings in French-style formats:

- `%d/%m/%Y %H:%M:%S`
- `%d/%m/%Y`

If parsing fails, the value is left as `NULL` in MariaDB and a warning is logged.

### `stream_records`

Streams top-level array elements directly from the JSON file. This is the core memory-safety mechanism. The full file is not loaded into Python memory.

### `build_row`

Builds a structured row object from one JSON record:

- converts key searchable fields into explicit columns
- serializes the full record into `payload_json`
- computes a SHA-256 hash for deduplication

### `connect_with_retry`

Retries the MariaDB connection several times. This handles the normal startup delay when the database container has just been started by Docker Compose.

### `build_database_name`

Builds the per-run database name in the format:

- `unifibregps_yyyymmddhhmmss`

The prefix is configurable through `MARIADB_DATABASE_PREFIX`.

### `create_database`

Creates a fresh database for the current import run.

### `grant_database_access`

Ensures the configured application user can access the newly created database.

### `ensure_schema`

Creates the `ticket_imports` table if needed, including:

- primary key
- unique key on `content_hash`
- indexes for common lookup fields

### `insert_batch`

Performs batch upserts with `executemany`. This is more efficient than inserting one row at a time and keeps the run-specific database internally consistent.

### `import_file`

Coordinates the end-to-end import:

- open database connection
- create a timestamped database
- grant app-user access
- ensure schema
- accumulate records into batches
- commit in chunks
- log progress

## Batch behavior

Batch size is controlled by `BATCH_SIZE` in `.env`. The default is `500`.

Tradeoff:

- larger batches improve throughput
- smaller batches reduce transaction size and lock duration

## Logging

Logging is written to standard output, which works well for both:

- interactive terminal execution
- cron redirection to a log file

The log level is controlled by `LOG_LEVEL`.

## Docker behavior

### MariaDB service

- long-lived
- restart policy `unless-stopped`
- stores data in `mariadb_data`

### Importer service

- one-shot task container
- reads env from `.env`
- mounts the project directory read-only
- exits after import completes

## Cron behavior

Cron should invoke the wrapper script instead of calling Python directly. This keeps execution consistent with the containerized runtime and avoids dependency drift on the Ubuntu host.

## Failure handling

The importer currently handles several expected failure modes:

- missing environment variables
- missing JSON file
- temporary database startup delay
- invalid database prefix
- invalid or unexpected date formats
- database or insert errors

On failure, the process exits with code `1` so cron or other schedulers can detect the failure.
