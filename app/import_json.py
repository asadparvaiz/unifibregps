#!/usr/bin/env python3
import hashlib
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator

import ijson
import mysql.connector
from mysql.connector import Error


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("json-importer")


@dataclass
class RecordRow:
    source_file: str
    record_index: int
    content_hash: str
    id_ticket: str | None
    ref_demande: str | None
    statut: str | None
    date_modif: datetime | None
    date_creation_ticket: datetime | None
    payload_json: str


def env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None or value == "":
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def parse_fr_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    if not value:
        return None
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    logger.warning("Unparsed date value %r", value)
    return None


def stream_records(json_path: Path) -> Iterator[dict]:
    with json_path.open("rb") as handle:
        yield from ijson.items(handle, "item")


def build_row(record: dict, source_file: str, record_index: int) -> RecordRow:
    payload_json = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return RecordRow(
        source_file=source_file,
        record_index=record_index,
        content_hash=hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
        id_ticket=to_optional_str(record.get("id_ticket")),
        ref_demande=to_optional_str(record.get("ref_demande")),
        statut=to_optional_str(record.get("statut")),
        date_modif=parse_fr_datetime(record.get("date_modif")),
        date_creation_ticket=parse_fr_datetime(record.get("date_creation_ticket")),
        payload_json=payload_json,
    )


def to_optional_str(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def sql_quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def connect_with_retry(max_attempts: int = 20, sleep_seconds: int = 3):
    for attempt in range(1, max_attempts + 1):
        try:
            connection = mysql.connector.connect(
                host=env("MARIADB_HOST"),
                port=int(env("MARIADB_PORT", "3306")),
                user=env("MARIADB_ROOT_USER", "root"),
                password=env("MARIADB_ROOT_PASSWORD"),
                autocommit=False,
            )
            logger.info("Connected to MariaDB on attempt %s", attempt)
            return connection
        except Error as exc:
            if attempt == max_attempts:
                raise
            logger.warning("MariaDB not ready yet: %s", exc)
            time.sleep(sleep_seconds)


def build_database_name() -> str:
    prefix = env("MARIADB_DATABASE_PREFIX", "unifibregps").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", prefix):
        raise RuntimeError("MARIADB_DATABASE_PREFIX must contain only letters, numbers, and underscores")
    return f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}"


def create_database(cursor, database_name: str) -> None:
    cursor.execute(
        f"CREATE DATABASE `{database_name}` "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    )


def grant_database_access(cursor, database_name: str) -> None:
    app_user = os.getenv("MARIADB_USER", "").strip()
    app_password = os.getenv("MARIADB_PASSWORD", "").strip()
    if not app_user or not app_password:
        logger.info("Skipping app user grant because MARIADB_USER or MARIADB_PASSWORD is not set")
        return

    quoted_user = sql_quote(app_user)
    quoted_password = sql_quote(app_password)
    cursor.execute(f"CREATE USER IF NOT EXISTS {quoted_user}@'%' IDENTIFIED BY {quoted_password}")
    cursor.execute(f"GRANT ALL PRIVILEGES ON `{database_name}`.* TO {quoted_user}@'%'")
    cursor.execute("FLUSH PRIVILEGES")


def ensure_schema(cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_imports (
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
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def insert_batch(cursor, batch: list[RecordRow]) -> int:
    cursor.executemany(
        """
        INSERT INTO ticket_imports (
            source_file,
            record_index,
            content_hash,
            id_ticket,
            ref_demande,
            statut,
            date_modif,
            date_creation_ticket,
            payload
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            source_file = VALUES(source_file),
            record_index = VALUES(record_index),
            id_ticket = VALUES(id_ticket),
            ref_demande = VALUES(ref_demande),
            statut = VALUES(statut),
            date_modif = VALUES(date_modif),
            date_creation_ticket = VALUES(date_creation_ticket),
            payload = VALUES(payload)
        """,
        [
            (
                row.source_file,
                row.record_index,
                row.content_hash,
                row.id_ticket,
                row.ref_demande,
                row.statut,
                row.date_modif,
                row.date_creation_ticket,
                row.payload_json,
            )
            for row in batch
        ],
    )
    return cursor.rowcount


def import_file(json_path: Path, batch_size: int) -> tuple[str, int]:
    connection = connect_with_retry()
    inserted_or_updated = 0
    batch: list[RecordRow] = []
    database_name = build_database_name()

    try:
        with connection.cursor() as cursor:
            create_database(cursor, database_name)
            grant_database_access(cursor, database_name)
            cursor.execute(f"USE `{database_name}`")
            ensure_schema(cursor)
            connection.commit()

            for index, record in enumerate(stream_records(json_path), start=1):
                batch.append(build_row(record, json_path.name, index))

                if len(batch) >= batch_size:
                    inserted_or_updated += insert_batch(cursor, batch)
                    connection.commit()
                    logger.info("Processed %s records", index)
                    batch.clear()

            if batch:
                inserted_or_updated += insert_batch(cursor, batch)
                connection.commit()

        logger.info("Finished importing %s into database %s", json_path.name, database_name)
        return database_name, inserted_or_updated
    finally:
        connection.close()


def main() -> int:
    json_path = Path(env("JSON_FILE"))
    batch_size = int(env("BATCH_SIZE", "500"))

    if not json_path.exists():
        logger.error("JSON file not found: %s", json_path)
        return 1

    try:
        database_name, changed_rows = import_file(json_path, batch_size)
    except Exception:
        logger.exception("Import failed")
        return 1

    logger.info("Created database: %s", database_name)
    logger.info("Rows inserted or refreshed: %s", changed_rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
