# Architecture

## Purpose

This project imports a large JSON export of ticket records into a MariaDB database in a memory-safe way. It is intended to run repeatedly on Ubuntu, typically from cron, without requiring manual setup for each run. Each execution creates a new timestamped database.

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
4. The importer opens the JSON file from `/work/...json`.
5. `ijson` parses the top-level array incrementally.
6. Each record is normalized into relational rows:
   - one row in `tickets` for scalar fields
   - zero or more rows in child history tables for nested arrays
7. The importer creates a new database named `unifibregps_yyyymmddhhmmss`.
8. Records are inserted into `tickets` and the child tables in batches inside that database.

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

Each import run creates a database named:

- `unifibregps_yyyymmddhhmmss`

Inside that database, the primary tables are:

- `tickets`
- `ticket_phase_history`
- `ticket_demande_history`
- `ticket_propositions`

The `tickets` table stores scalar source fields as SQL columns. Nested structures are split into dedicated child tables keyed by `ticket_id`.

This model preserves the source structure without keeping the original payload as JSON.

## Idempotency model

Repeated runs are expected, but they do not reuse the same database. Isolation across runs is achieved by creating a fresh database each time.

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
