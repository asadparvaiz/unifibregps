#!/usr/bin/env python3
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterator
import zipfile

import ijson
import mysql.connector
from mysql.connector import Error


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("json-importer")

def env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None or value == "":
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def to_optional_str(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_fr_datetime(value: str | None) -> datetime | None:
    value = to_optional_str(value)
    if not value:
        return None
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    logger.warning("Unparsed datetime value %r", value)
    return None


def parse_fr_date(value: str | None):
    parsed = parse_fr_datetime(value)
    return parsed.date() if parsed else None


def normalize_bool(value):
    if value is None:
        return None
    return bool(value)


def sql_quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def stream_records(json_path: Path) -> Iterator[dict]:
    with json_path.open("rb") as handle:
        yield from ijson.items(handle, "item")


def discover_json_files(source_dir: Path, pattern: str) -> list[Path]:
    return sorted(path for path in source_dir.glob(pattern) if path.is_file())


def is_file_ready(json_path: Path, stable_seconds: int, stability_check_interval: int) -> bool:
    first_stat = json_path.stat()
    first_age = time.time() - first_stat.st_mtime
    if first_age < stable_seconds:
        logger.info("Skipping %s because it is too recent (%ss old)", json_path.name, int(first_age))
        return False

    if stability_check_interval <= 0:
        return True

    time.sleep(stability_check_interval)
    second_stat = json_path.stat()
    second_age = time.time() - second_stat.st_mtime
    if first_stat.st_size != second_stat.st_size or first_stat.st_mtime_ns != second_stat.st_mtime_ns:
        logger.info("Skipping %s because its size or mtime changed during stability check", json_path.name)
        return False
    if second_age < stable_seconds:
        logger.info("Skipping %s because it is still within the stability window", json_path.name)
        return False
    return True


def archive_json_file(json_path: Path, archive_dir: Path) -> Path:
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_name = f"{json_path.stem}_{datetime.now().strftime('%Y%m%d%H%M%S')}.zip"
    archive_path = archive_dir / archive_name
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive_handle:
        archive_handle.write(json_path, arcname=json_path.name)
    json_path.unlink()
    logger.info("Archived %s to %s", json_path.name, archive_path)
    return archive_path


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
        CREATE TABLE IF NOT EXISTS tickets (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            source_file VARCHAR(255) NOT NULL,
            record_index INT NOT NULL,
            nds VARCHAR(255) NULL,
            bilan_propose BOOLEAN NULL,
            cas_usage VARCHAR(255) NULL,
            cid VARCHAR(255) NULL,
            civilite VARCHAR(64) NULL,
            code_postal VARCHAR(32) NULL,
            date_creation_demande DATE NULL,
            date_creation_ticket DATETIME NULL,
            date_fin_demande DATE NULL,
            date_fin_estimee DATETIME NULL,
            date_modif DATETIME NULL,
            date_rdv_client DATETIME NULL,
            date_rdvtech DATETIME NULL,
            date_reveil DATETIME NULL,
            dernier_commentaire TEXT NULL,
            dernier_conseiller VARCHAR(255) NULL,
            entite_client VARCHAR(255) NULL,
            entite_traitement VARCHAR(255) NULL,
            evol_demande TEXT NULL,
            id_canal VARCHAR(64) NULL,
            id_cas_usage INT NULL,
            id_offre VARCHAR(255) NULL,
            id_ticket VARCHAR(64) NULL,
            label_offre VARCHAR(255) NULL,
            mmverite VARCHAR(255) NULL,
            mobile_contact VARCHAR(64) NULL,
            motif TEXT NULL,
            msisdn VARCHAR(64) NULL,
            nom_boutique VARCHAR(255) NULL,
            nom_client VARCHAR(255) NULL,
            nom_du_test VARCHAR(255) NULL,
            observation TEXT NULL,
            pid_cliend VARCHAR(255) NULL,
            prenom_client VARCHAR(255) NULL,
            prevision_j90 VARCHAR(255) NULL,
            priorite INT NULL,
            ref_demande VARCHAR(128) NULL,
            ref_ext2 VARCHAR(255) NULL,
            ref_ext3 VARCHAR(255) NULL,
            ref_ext4 VARCHAR(255) NULL,
            ref_ext5 VARCHAR(255) NULL,
            ref_ext6 VARCHAR(255) NULL,
            sans_interaction BOOLEAN NULL,
            score INT NULL,
            situation VARCHAR(255) NULL,
            statut VARCHAR(255) NULL,
            statut_oceane VARCHAR(255) NULL,
            vigilance BOOLEAN NULL,
            imported_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (id),
            UNIQUE KEY uq_tickets_source_record (source_file, record_index),
            KEY idx_tickets_id_ticket (id_ticket),
            KEY idx_tickets_ref_demande (ref_demande),
            KEY idx_tickets_date_modif (date_modif),
            KEY idx_tickets_statut (statut)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_phase_history (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            ticket_id BIGINT UNSIGNED NOT NULL,
            sequence_no INT NOT NULL,
            phase_date DATETIME NULL,
            etape VARCHAR(255) NULL,
            message TEXT NULL,
            utilisateur VARCHAR(255) NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uq_ticket_phase_history (ticket_id, sequence_no),
            KEY idx_ticket_phase_history_ticket (ticket_id),
            CONSTRAINT fk_ticket_phase_history_ticket
                FOREIGN KEY (ticket_id) REFERENCES tickets(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_demande_history (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            ticket_id BIGINT UNSIGNED NOT NULL,
            sequence_no INT NOT NULL,
            profil VARCHAR(255) NULL,
            utilisateur VARCHAR(255) NULL,
            statut VARCHAR(255) NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uq_ticket_demande_history (ticket_id, sequence_no),
            KEY idx_ticket_demande_history_ticket (ticket_id),
            CONSTRAINT fk_ticket_demande_history_ticket
                FOREIGN KEY (ticket_id) REFERENCES tickets(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_propositions (
            id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            ticket_id BIGINT UNSIGNED NOT NULL,
            sequence_no INT NOT NULL,
            added_ts DATETIME NULL,
            comment_text TEXT NULL,
            login_name VARCHAR(255) NULL,
            proposition_text TEXT NULL,
            response_du_client TEXT NULL,
            PRIMARY KEY (id),
            UNIQUE KEY uq_ticket_propositions (ticket_id, sequence_no),
            KEY idx_ticket_propositions_ticket (ticket_id),
            CONSTRAINT fk_ticket_propositions_ticket
                FOREIGN KEY (ticket_id) REFERENCES tickets(id)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def transform_ticket(record: dict, source_file: str, record_index: int) -> dict:
    return {
        "source_file": source_file,
        "record_index": record_index,
        "nds": to_optional_str(record.get("NDS")),
        "bilan_propose": normalize_bool(record.get("bilan_propose")),
        "cas_usage": to_optional_str(record.get("cas_usage")),
        "cid": to_optional_str(record.get("cid")),
        "civilite": to_optional_str(record.get("civilite")),
        "code_postal": to_optional_str(record.get("code_postal")),
        "date_creation_demande": parse_fr_date(record.get("date_creation_demande")),
        "date_creation_ticket": parse_fr_datetime(record.get("date_creation_ticket")),
        "date_fin_demande": parse_fr_date(record.get("date_fin_demande")),
        "date_fin_estimee": parse_fr_datetime(record.get("date_fin_estimee")),
        "date_modif": parse_fr_datetime(record.get("date_modif")),
        "date_rdv_client": parse_fr_datetime(record.get("date_rdv_client")),
        "date_rdvtech": parse_fr_datetime(record.get("date_rdvtech")),
        "date_reveil": parse_fr_datetime(record.get("date_reveil")),
        "dernier_commentaire": to_optional_str(record.get("dernier_commentaire")),
        "dernier_conseiller": to_optional_str(record.get("dernier_conseiller")),
        "entite_client": to_optional_str(record.get("entite_client")),
        "entite_traitement": to_optional_str(record.get("entite_traitement")),
        "evol_demande": to_optional_str(record.get("evol_demande")),
        "id_canal": to_optional_str(record.get("id_canal")),
        "id_cas_usage": record.get("id_cas_usage"),
        "id_offre": to_optional_str(record.get("id_offre")),
        "id_ticket": to_optional_str(record.get("id_ticket")),
        "label_offre": to_optional_str(record.get("label_offre")),
        "mmverite": to_optional_str(record.get("mmverite")),
        "mobile_contact": to_optional_str(record.get("mobile_contact")),
        "motif": to_optional_str(record.get("motif")),
        "msisdn": to_optional_str(record.get("msisdn")),
        "nom_boutique": to_optional_str(record.get("nom_boutique")),
        "nom_client": to_optional_str(record.get("nom_client")),
        "nom_du_test": to_optional_str(record.get("nom_du_test")),
        "observation": to_optional_str(record.get("observation")),
        "pid_cliend": to_optional_str(record.get("pid_cliend")),
        "prenom_client": to_optional_str(record.get("prenom_client")),
        "prevision_j90": to_optional_str(record.get("prevision_J90")),
        "priorite": record.get("priorite"),
        "ref_demande": to_optional_str(record.get("ref_demande")),
        "ref_ext2": to_optional_str(record.get("ref_ext2")),
        "ref_ext3": to_optional_str(record.get("ref_ext3")),
        "ref_ext4": to_optional_str(record.get("ref_ext4")),
        "ref_ext5": to_optional_str(record.get("ref_ext5")),
        "ref_ext6": to_optional_str(record.get("ref_ext6")),
        "sans_interaction": normalize_bool(record.get("sans_interaction")),
        "score": record.get("score"),
        "situation": to_optional_str(record.get("situation")),
        "statut": to_optional_str(record.get("statut")),
        "statut_oceane": to_optional_str(record.get("statut_oceane")),
        "vigilance": normalize_bool(record.get("vigilance")),
    }


def insert_ticket(cursor, ticket: dict) -> int:
    placeholders = ", ".join(["%s"] * len(ticket))
    columns = ", ".join(ticket.keys())
    cursor.execute(
        f"INSERT INTO tickets ({columns}) VALUES ({placeholders})",
        list(ticket.values()),
    )
    return cursor.lastrowid


def insert_phase_history(cursor, ticket_id: int, entries: list[dict]) -> None:
    if not entries:
        return
    cursor.executemany(
        """
        INSERT INTO ticket_phase_history (
            ticket_id, sequence_no, phase_date, etape, message, utilisateur
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        [
            (
                ticket_id,
                index,
                parse_fr_datetime(entry.get("Date")),
                to_optional_str(entry.get("Etape")),
                to_optional_str(entry.get("Message")),
                to_optional_str(entry.get("Utilisateur")),
            )
            for index, entry in enumerate(entries, start=1)
        ],
    )


def insert_demande_history(cursor, ticket_id: int, entries: list[dict]) -> None:
    if not entries:
        return
    cursor.executemany(
        """
        INSERT INTO ticket_demande_history (
            ticket_id, sequence_no, profil, utilisateur, statut
        ) VALUES (%s, %s, %s, %s, %s)
        """,
        [
            (
                ticket_id,
                index,
                to_optional_str(entry.get("Profil")),
                to_optional_str(entry.get("Utilisateur")),
                to_optional_str(entry.get("statut")),
            )
            for index, entry in enumerate(entries, start=1)
        ],
    )


def insert_propositions(cursor, ticket_id: int, entries: list[dict]) -> None:
    if not entries:
        return
    cursor.executemany(
        """
        INSERT INTO ticket_propositions (
            ticket_id, sequence_no, added_ts, comment_text, login_name, proposition_text, response_du_client
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        [
            (
                ticket_id,
                index,
                parse_fr_datetime(entry.get("addedTs")),
                to_optional_str(entry.get("comment")),
                to_optional_str(entry.get("loginName")),
                to_optional_str(entry.get("proposition")),
                to_optional_str(entry.get("responseDuClient")),
            )
            for index, entry in enumerate(entries, start=1)
            if isinstance(entry, dict)
        ],
    )


def import_file(json_path: Path, batch_size: int) -> tuple[str, int]:
    connection = connect_with_retry()
    database_name = build_database_name()
    processed_records = 0

    try:
        with connection.cursor() as cursor:
            create_database(cursor, database_name)
            grant_database_access(cursor, database_name)
            cursor.execute(f"USE `{database_name}`")
            ensure_schema(cursor)
            connection.commit()

            for index, record in enumerate(stream_records(json_path), start=1):
                ticket = transform_ticket(record, json_path.name, index)
                ticket_id = insert_ticket(cursor, ticket)
                insert_phase_history(cursor, ticket_id, record.get("phase_history") or [])
                insert_demande_history(cursor, ticket_id, record.get("demande_history") or [])
                insert_propositions(cursor, ticket_id, record.get("proposition") or [])
                processed_records += 1

                if processed_records % batch_size == 0:
                    connection.commit()
                    logger.info("Processed %s records", processed_records)

            connection.commit()

        logger.info("Finished importing %s into database %s", json_path.name, database_name)
        return database_name, processed_records
    finally:
        connection.close()


def main() -> int:
    source_dir = Path(env("JSON_INPUT_DIR", "/json-source"))
    archive_dir = Path(env("JSON_ARCHIVE_DIR", str(source_dir / "archive")))
    file_pattern = env("JSON_FILE_PATTERN", "*.json")
    batch_size = int(env("BATCH_SIZE", "500"))
    stable_seconds = int(env("FILE_STABLE_SECONDS", "60"))
    stability_check_interval = int(env("FILE_STABILITY_CHECK_INTERVAL", "15"))

    if not source_dir.exists():
        logger.error("JSON input directory not found: %s", source_dir)
        return 1

    ready_files = [
        json_path
        for json_path in discover_json_files(source_dir, file_pattern)
        if is_file_ready(json_path, stable_seconds, stability_check_interval)
    ]
    if not ready_files:
        logger.info("No ready JSON files found in %s", source_dir)
        return 0

    for json_path in ready_files:
        try:
            database_name, processed_records = import_file(json_path, batch_size)
            archive_json_file(json_path, archive_dir)
        except Exception:
            logger.exception("Import failed for %s", json_path.name)
            return 1

        logger.info("Created database: %s", database_name)
        logger.info("Rows inserted into tickets from %s: %s", json_path.name, processed_records)

    return 0


if __name__ == "__main__":
    sys.exit(main())
