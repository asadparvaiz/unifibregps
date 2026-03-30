# Technologies

## Python 3.12

Used for the importer implementation.

Why:
- Good standard library support for data handling and logging.
- Easy to maintain for batch-processing tasks.
- Strong ecosystem for JSON parsing and MariaDB connectivity.

## ijson

Used for streaming JSON parsing.

Why:
- Supports incremental parsing of large JSON documents.
- Avoids loading the complete array into memory.
- Fits the batch-import use case well.

## mysql-connector-python

Used for MariaDB connectivity from Python.

Why:
- Straightforward DB-API usage.
- Good fit for parameterized inserts and batch execution.
- Works well in a containerized Python environment.

## MariaDB 11.4

Used as the destination database.

Why:
- Supports JSON columns.
- Familiar MySQL-compatible operational model.
- Easy to deploy in Docker.
- Supports straightforward creation of timestamped databases per import run.

## Docker

Used to package the Python importer.

Why:
- Keeps runtime dependencies isolated.
- Removes the need to install Python libraries on the host.
- Makes local and server execution consistent.

## Docker Compose

Used to orchestrate the importer and the database together.

Why:
- Simple multi-container setup.
- Suitable for a small operational footprint.
- Works well with both manual runs and cron-driven runs.

## Bash

Used for the cron wrapper script.

Why:
- Native and lightweight on Ubuntu.
- Appropriate for a short operational entrypoint.
- Avoids duplicating container startup logic in crontab.

## Environment files

Used for credentials and runtime configuration.

Why:
- Keeps secrets out of source code.
- Makes deployment values easy to change per environment.
- Aligns naturally with Docker Compose usage.
