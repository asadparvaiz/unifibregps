# Implementation Decisions

## 1. Stream the JSON instead of loading it fully

Decision:
- Use `ijson` to parse the top-level array incrementally.

Reason:
- The source file is large enough that loading it entirely is unnecessary risk.
- Scheduled jobs should have predictable memory use.

Consequence:
- The importer is slightly more specialized than a simple `json.load` script.
- The implementation remains scalable for larger files.

## 2. Use relational tables instead of storing raw JSON

Decision:
- Import scalar fields into SQL columns and nested arrays into child tables.

Reason:
- The utility is intended as a SQL import, not a raw archive.
- Users should be able to query fields directly with normal SQL.
- The nested arrays have stable enough shapes to model as child tables.

Consequence:
- Queries are simpler for reporting and downstream integrations.
- Schema changes may be needed if the source shape changes materially.

## 3. Normalize nested arrays into child tables

Decision:
- Split `phase_history`, `demande_history`, and `proposition` into separate tables keyed by `(batch_id, record_index)`.

Reason:
- Nested arrays should remain queryable without embedding JSON blobs in the main row.
- This preserves one-to-many relationships explicitly.

Consequence:
- The schema is more relational and easier to understand.
- Imports perform more inserts per source record.

## 4. Load each file into a fresh staging database before promotion

Decision:
- Create a fresh staging database for every import execution, then promote the verified batch into a fixed production database.

Reason:
- This is a data import utility, so run isolation is more valuable than writing directly into production.
- It preserves a validation boundary before production receives data.
- It reduces the risk of one failed run contaminating the production database.

Consequence:
- The MariaDB instance will accumulate staging databases if they are retained.
- Operational cleanup or retention policy may be needed later.

## 5. Use Docker Compose

Decision:
- Package the importer with Docker Compose and connect it to the host MariaDB server.

Reason:
- Ubuntu deployment becomes straightforward.
- Python and driver dependencies stay inside the container.
- The server already has MariaDB installed outside Docker.
- Cron only needs Docker access for the importer, not Python package management.

Consequence:
- Docker is only required for the importer runtime.
- MariaDB lifecycle is managed separately by the host.
- Operational consistency remains better than host-native Python scripting.

## 6. Use a host-side shell wrapper for cron

Decision:
- Add `scripts/run_import.sh` as the standard entrypoint for scheduled runs.

Reason:
- Cron should call one stable command.
- It keeps path setup and container invocation out of the crontab line.

Consequence:
- Scheduling is simpler.
- The script becomes the operational contract for recurring execution.

## 7. Create schema on startup

Decision:
- Let the importer create the relational tables automatically.

Reason:
- The first deployment should require minimal manual SQL work.
- This improves portability and reduces setup mistakes.

Consequence:
- Schema management is embedded in application code.
- If the schema becomes more complex later, migrations may be preferable.
