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

## 2. Store the full record as JSON

Decision:
- Keep the original source record in a MariaDB `JSON` column named `payload`.

Reason:
- The source contains nested structures that are not worth flattening blindly.
- Preserving the original payload avoids information loss.
- Future reporting needs can be handled later without reimporting the file format from scratch.

Consequence:
- The first schema is simple and robust.
- Querying deep nested values may require JSON functions or later schema refinement.

## 3. Extract only a few search columns

Decision:
- Promote `id_ticket`, `ref_demande`, `statut`, `date_modif`, and `date_creation_ticket` into normal columns.

Reason:
- These are likely operational lookup fields.
- Indexing them is straightforward and useful.

Consequence:
- Common filters are fast.
- Less obvious fields remain inside `payload` until a real use case justifies modeling them.

## 4. Create a new database on each run

Decision:
- Create a fresh database named `unifibregps_yyyymmddhhmmss` for every import execution.

Reason:
- This is a data import utility, so run isolation is more valuable than in-place updates.
- It preserves historical snapshots of each import run.
- It reduces the risk of one run mutating or contaminating prior imported data.

Consequence:
- The MariaDB instance will accumulate databases over time.
- Operational cleanup or retention policy may be needed later.

## 5. Deduplicate by content hash inside each run-specific database

Decision:
- Use SHA-256 of the normalized JSON record as the unique key.

Reason:
- The source file may be reimported on a schedule.
- A stable hash keeps each run-specific database internally clean without relying on one imperfect business key.

Consequence:
- If a record changes in content, it becomes a distinct hash within that database.
- Isolation across runs is handled by separate databases, not by a shared table.

## 6. Use Docker Compose

Decision:
- Package both MariaDB and the importer with Docker Compose.

Reason:
- Ubuntu deployment becomes straightforward.
- Python and driver dependencies stay inside the container.
- Cron only needs Docker access, not Python package management.

Consequence:
- Docker is a required runtime dependency.
- Operational consistency is much better than host-native scripting.

## 7. Use a host-side shell wrapper for cron

Decision:
- Add `scripts/run_import.sh` as the standard entrypoint for scheduled runs.

Reason:
- Cron should call one stable command.
- It keeps path setup and container invocation out of the crontab line.

Consequence:
- Scheduling is simpler.
- The script becomes the operational contract for recurring execution.

## 8. Create schema on startup

Decision:
- Let the importer create `ticket_imports` automatically.

Reason:
- The first deployment should require minimal manual SQL work.
- This improves portability and reduces setup mistakes.

Consequence:
- Schema management is embedded in application code.
- If the schema becomes more complex later, migrations may be preferable.
