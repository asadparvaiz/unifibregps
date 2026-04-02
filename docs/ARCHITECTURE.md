# Architecture

## Purpose

This project imports a large JSON export of ticket records into MariaDB in a memory-safe way. It is intended to run repeatedly on Ubuntu, either manually or by watching an SFTP drop folder. Each file is loaded into a fresh staging database and then promoted into a fixed production database after verification.

## High-level design

The system has two runtime components:

1. `mariadb`
   - MariaDB server installed on the Ubuntu host.
   - Stores imported records and indexes for lookup.

2. `importer`
   - Ephemeral Python container.
   - Reads the JSON file from the mounted project directory.
   - Connects to the host MariaDB instance over TCP.
   - Streams records one by one.
   - Inserts them into MariaDB in batches.

## Data flow

1. Cron or an operator runs `scripts/run_import.sh`.
2. Docker Compose launches the importer container.
3. The importer reads `.env` configuration.
4. The importer selects a ready JSON file from the input directory.
5. `ijson` parses the top-level array incrementally.
6. Each record is normalized into relational rows:
   - one row in `tickets` for scalar fields
   - zero or more rows in child history tables for nested arrays
7. The importer creates a new staging database named from `MARIADB_STAGING_PREFIX`.
8. Records are inserted into `import_batch`, `tickets`, and the child tables inside that staging database.
9. The verified staging batch is promoted into `MARIADB_PROD_DATABASE`.
10. The source file is archived after a successful promotion.

## Runtime boundaries

### Host

- Holds the source JSON file.
- Holds `.env`, scripts, and Docker configuration.
- Runs MariaDB directly on the server.
- Triggers scheduled execution with cron.

### Importer container

- Contains Python runtime and dependencies.
- Does not persist application state between runs.
- Mounts the project directory read-only at `/work`.

### MariaDB container

### Host MariaDB

- Runs outside Docker on the Ubuntu server.
- Listens on the configured MariaDB port.
- Stores the imported relational tables for each run-specific database.

## Storage model

Each import run creates a staging database named from `MARIADB_STAGING_PREFIX`.

The fixed production database comes from `MARIADB_PROD_DATABASE`.

Inside both environments, the primary tables are:

- `import_batch`
- `tickets`
- `ticket_phase_history`
- `ticket_demande_history`
- `ticket_propositions`

The `import_batch` table stores file-level audit metadata. The `tickets` table stores scalar source fields as SQL columns. Nested structures are split into dedicated child tables keyed by `(batch_id, record_index)`.

This model preserves the source structure without keeping the original payload as JSON.

## Idempotency model

Repeated runs are expected. Isolation is achieved by loading each file into a fresh staging database, then promoting the verified rows into the fixed production database with a new `batch_id`.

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
                                               |               |
                                  reads /work/*.json          | inserts batches
                                               |               v
                                               |     +----------------------+
                                               |     | Host MariaDB         |
                                               |     | tickets + child tbls |
                                               |     +----------------------+
```
