# Architecture

## Purpose

This project imports a large JSON export of ticket records into a MariaDB database in a memory-safe way. It is intended to run repeatedly on Ubuntu, typically from cron, without requiring manual setup for each run. Each execution creates a new timestamped database.

## High-level design

The system has two runtime components:

1. `mariadb`
   - Persistent database container.
   - Stores imported records and indexes for lookup.

2. `importer`
   - Ephemeral Python container.
   - Reads the JSON file from the mounted project directory.
   - Streams records one by one.
   - Inserts them into MariaDB in batches.

## Data flow

1. Cron or an operator runs `scripts/run_import.sh`.
2. The script starts MariaDB if it is not already running.
3. Docker Compose launches the importer container.
4. The importer reads `.env` configuration.
5. The importer opens the JSON file from `/work/...json`.
6. `ijson` parses the top-level array incrementally.
7. Each record is normalized into:
   - metadata columns for queryability
   - a `payload` JSON column containing the full original record
8. The importer creates a new database named `unifibregps_yyyymmddhhmmss`.
9. Records are inserted into `ticket_imports` in batches inside that database.
10. MariaDB persists the data in a named Docker volume.

## Runtime boundaries

### Host

- Holds the source JSON file.
- Holds `.env`, scripts, and Docker configuration.
- Triggers scheduled execution with cron.

### Importer container

- Contains Python runtime and dependencies.
- Does not persist application state between runs.
- Mounts the project directory read-only at `/work`.

### MariaDB container

- Persists database files in `mariadb_data`.
- Exposes port `3306` by default.
- Stores both operational metadata and imported JSON payloads.

## Storage model

Each import run creates a database named:

- `unifibregps_yyyymmddhhmmss`

Inside that database, the primary table is `ticket_imports`.

Columns are divided into two groups:

- Operational/search columns
  - `source_file`
  - `record_index`
  - `content_hash`
  - `id_ticket`
  - `ref_demande`
  - `statut`
  - `date_modif`
  - `date_creation_ticket`
  - `imported_at`

- Raw source column
  - `payload`

This model keeps ingestion simple while preserving the full original structure, including nested arrays such as `phase_history`, `demande_history`, and `proposition`.

## Idempotency model

Repeated runs are expected, but they do not reuse the same database. Isolation across runs is achieved by creating a fresh database each time. Inside one run-specific database, the importer still uses a unique `content_hash` so repeated records within that import stay controlled.

## Operational model

The project is built for scheduled batch execution, not as a long-running service. This keeps the operational surface small:

- database server stays up
- importer runs when needed
- each run writes to a fresh timestamped database
- no queue system
- no API layer
- no external orchestrator required

## Diagram

```text
+-------------+       +-------------------+       +------------------+
| Ubuntu cron | ----> | run_import.sh     | ----> | docker compose   |
+-------------+       +-------------------+       +------------------+
                                                         |
                                                         v
                                             +----------------------+
                                             | importer container   |
                                             | Python + ijson       |
                                             +----------------------+
                                                      |
                                  reads /work/*.json  | inserts batches
                                                      v
                                             +----------------------+
                                             | MariaDB container    |
                                             | unifibregps_* DBs    |
                                             +----------------------+
```
