# Schema Reference

## Database naming

Each import run creates a new database using this pattern:

- `unifibregps_yyyymmddhhmmss`

The prefix comes from `MARIADB_DATABASE_PREFIX`.

Examples:

- `unifibregps_20260330140500`
- `unifibregps_20260331023000`

## Main table

Inside each run-specific database, the importer writes to a single table named `ticket_imports`.

## Table definition

The table is created automatically by the importer. The logical structure is:

```sql
CREATE TABLE ticket_imports (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    source_file VARCHAR(255) NOT NULL,
    record_index INT NOT NULL,
    content_hash CHAR(64) NOT NULL,
    id_ticket VARCHAR(64) NULL,
    ref_demande VARCHAR(128) NULL,
    statut VARCHAR(255) NULL,
    date_modif DATETIME NULL,
    date_creation_ticket DATETIME NULL,
    payload JSON NOT NULL,
    imported_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_ticket_imports_content_hash (content_hash),
    KEY idx_ticket_imports_ticket (id_ticket),
    KEY idx_ticket_imports_ref_demande (ref_demande),
    KEY idx_ticket_imports_date_modif (date_modif)
);
```

## Column meanings

### `id`

Synthetic primary key for the database table.

### `source_file`

Name of the JSON file used for the import. Useful if multiple source exports are imported over time.

### `record_index`

1-based position of the record within the source JSON array.

### `content_hash`

SHA-256 hash of the normalized full JSON record. Used to prevent uncontrolled duplication inside a single run-specific database.

### `id_ticket`

Ticket identifier extracted from the source payload.

### `ref_demande`

Request reference extracted from the source payload.

### `statut`

Current status extracted from the source payload.

### `date_modif`

Parsed modification timestamp from the source payload.

### `date_creation_ticket`

Parsed ticket creation timestamp from the source payload.

### `payload`

Full original JSON record preserved as MariaDB JSON.

### `imported_at`

Timestamp when the row was last inserted by the importer.

## Why the schema is simple

The source JSON contains nested arrays and fields that may change over time. The current schema prioritizes:

- low-risk ingestion
- preservation of source fidelity
- fast initial deployment
- easy future extension

Instead of flattening everything up front, only a few useful lookup columns are extracted and indexed.

## Query examples

### Count imported rows

```sql
SELECT COUNT(*) AS rows_loaded
FROM ticket_imports;
```

### Find one ticket by `id_ticket`

```sql
SELECT id, id_ticket, ref_demande, statut, date_modif, imported_at
FROM ticket_imports
WHERE id_ticket = '260341237443';
```

### Show the latest modified tickets

```sql
SELECT id_ticket, ref_demande, statut, date_modif
FROM ticket_imports
ORDER BY date_modif DESC
LIMIT 20;
```

### Search by request reference

```sql
SELECT id_ticket, ref_demande, statut, date_creation_ticket
FROM ticket_imports
WHERE ref_demande = '33G0030000000127032760';
```

### Filter by status

```sql
SELECT id_ticket, ref_demande, statut
FROM ticket_imports
WHERE statut = '1. Nouvelle demande reçue'
LIMIT 50;
```

### Inspect raw JSON payload

```sql
SELECT payload
FROM ticket_imports
WHERE id_ticket = '260341237443';
```

### Extract values from JSON payload

```sql
SELECT
    id_ticket,
    JSON_UNQUOTE(JSON_EXTRACT(payload, '$.nom_client')) AS nom_client,
    JSON_UNQUOTE(JSON_EXTRACT(payload, '$.prenom_client')) AS prenom_client,
    JSON_UNQUOTE(JSON_EXTRACT(payload, '$.nom_boutique')) AS nom_boutique
FROM ticket_imports
WHERE id_ticket = '260341237443';
```

### Count tickets by status

```sql
SELECT statut, COUNT(*) AS total
FROM ticket_imports
GROUP BY statut
ORDER BY total DESC;
```

## Extension ideas

If usage patterns become clearer later, the schema can be extended with:

- additional indexed business fields
- generated columns from `payload`
- separate history tables for nested arrays
- views for common reporting queries
- retention tooling to drop old run databases
