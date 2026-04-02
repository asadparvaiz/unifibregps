# Schema Reference

## Database naming

Each import run creates a new database using this pattern:

- `unifibregps_staging_yyyymmddhhmmss`

The prefix comes from `MARIADB_STAGING_PREFIX`.

The fixed production database name comes from `MARIADB_PROD_DATABASE`.

## Main table

Inside the staging and production databases, the importer writes to these tables:

- `import_batch`
- `tickets`
- `ticket_phase_history`
- `ticket_demande_history`
- `ticket_propositions`

## Table definition

The table is created automatically by the importer. The logical structure is:

The main data table is `tickets`. It contains the scalar top-level fields as SQL columns, including fields such as `id_ticket`, `ref_demande`, `statut`, `date_modif`, `date_creation_ticket`, `nom_client`, `nom_boutique`, `score`, and the other non-array source fields.

The child tables are:

- `ticket_phase_history`
- `ticket_demande_history`
- `ticket_propositions`

## Column meanings

### `id`

Synthetic primary key for the database table.

### `source_file`

Name of the JSON file used for the import. Useful if multiple source exports are imported over time.

### `record_index`

1-based position of the record within the source JSON array.

### `id_ticket`

Ticket identifier extracted from the source record.

### `ref_demande`

Request reference extracted from the source record.

### `statut`

Current status extracted from the source record.

### `date_modif`

Parsed modification timestamp from the source record.

### `date_creation_ticket`

Parsed ticket creation timestamp from the source record.

### `imported_at`

Timestamp when the row was last inserted by the importer.

## Why the schema is simple

The source JSON contains nested arrays and fields that may change over time. The current schema prioritizes:

- low-risk ingestion
- direct SQL queryability
- fast initial deployment
- easy future extension

Instead of storing a JSON blob, the importer maps scalar fields to columns and models nested arrays as relational child tables.

## Query examples

### Count imported rows

```sql
SELECT COUNT(*) AS rows_loaded
FROM tickets;
```

### Find one ticket by `id_ticket`

```sql
SELECT id, id_ticket, ref_demande, statut, date_modif, imported_at
FROM tickets
WHERE id_ticket = '260341237443';
```

### Show the latest modified tickets

```sql
SELECT id_ticket, ref_demande, statut, date_modif
FROM tickets
ORDER BY date_modif DESC
LIMIT 20;
```

### Search by request reference

```sql
SELECT id_ticket, ref_demande, statut, date_creation_ticket
FROM tickets
WHERE ref_demande = '33G0030000000127032760';
```

### Filter by status

```sql
SELECT id_ticket, ref_demande, statut
FROM tickets
WHERE statut = '1. Nouvelle demande reçue'
LIMIT 50;
```

### Show phase history for one ticket

```sql
SELECT tph.sequence_no, tph.phase_date, tph.etape, tph.message, tph.utilisateur
FROM tickets t
JOIN ticket_phase_history tph
  ON tph.batch_id = t.batch_id
 AND tph.record_index = t.record_index
WHERE t.id_ticket = '260341237443'
ORDER BY tph.sequence_no;
```

### Show demande history for one ticket

```sql
SELECT tdh.sequence_no, tdh.profil, tdh.utilisateur, tdh.statut
FROM tickets t
JOIN ticket_demande_history tdh
  ON tdh.batch_id = t.batch_id
 AND tdh.record_index = t.record_index
WHERE t.id_ticket = '260341237443'
ORDER BY tdh.sequence_no;
```

### Count tickets by status

```sql
SELECT statut, COUNT(*) AS total
FROM tickets
GROUP BY statut
ORDER BY total DESC;
```

## Extension ideas

If usage patterns become clearer later, the schema can be extended with:

- additional indexed business fields
- separate history tables for nested arrays
- views for common reporting queries
- retention tooling to drop old run databases
The audit table is `import_batch`. It tracks:

- source file name and path
- SHA-256 of the source file
- row counts
- status
- failure notes
