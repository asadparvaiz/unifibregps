#!/usr/bin/env python3
import dataclasses
import hashlib
import logging
import os
import re
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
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


@dataclasses.dataclass(eq=True)
class Counts:
    tickets: int = 0
    phase_history: int = 0
    demande_history: int = 0
    propositions: int = 0


def env(name: str, default: str | None = None) -> str:
    value = os.getenv(name, default)
    if value is None or value == "":
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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


def sha256sum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    archive_name = f"{json_path.stem}_{datetime.now().strftime('%Y%m%d%H%M%S')}.tar.gz"
    archive_path = archive_dir / archive_name
    with tarfile.open(archive_path, "w:gz") as archive_handle:
        archive_handle.add(json_path, arcname=json_path.name)
    json_path.unlink()
    logger.info("Archived %s to %s", json_path.name, archive_path)
    return archive_path


def connect_with_retry(max_attempts: int = 20, sleep_seconds: int = 3):
    for attempt in range(1, max_attempts + 1):
        try:
            connection = mysql.connector.connect(
                host=env("MARIADB_HOST"),
                port=int(env("MARIADB_PORT", "3306")),
                user=env("MARIADB_ROOT_USER"),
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


def build_database_name(prefix_env: str, default_prefix: str) -> str:
    prefix = env(prefix_env, default_prefix).strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", prefix):
        raise RuntimeError(f"{prefix_env} must contain only letters, numbers, and underscores")
    return f"{prefix}_{datetime.now().strftime('%Y%m%d%H%M%S')}"


def create_database(cursor, database_name: str) -> None:
    cursor.execute(
        f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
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


def ensure_schema(cursor, db_name: str) -> None:
    cursor.execute(f"USE `{db_name}`")
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS import_batch (
            batch_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            source_file VARCHAR(1024) NOT NULL,
            source_filename VARCHAR(255) NOT NULL,
            file_size_bytes BIGINT UNSIGNED NOT NULL,
            file_sha256 CHAR(64) NOT NULL,
            imported_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            row_count_tickets INT UNSIGNED NOT NULL DEFAULT 0,
            row_count_phase_history INT UNSIGNED NOT NULL DEFAULT 0,
            row_count_demande_history INT UNSIGNED NOT NULL DEFAULT 0,
            row_count_propositions INT UNSIGNED NOT NULL DEFAULT 0,
            status ENUM('STARTED', 'LOADED', 'FAILED') NOT NULL DEFAULT 'STARTED',
            notes TEXT NULL,
            PRIMARY KEY (batch_id),
            UNIQUE KEY uk_import_batch_sha256 (file_sha256),
            KEY idx_import_batch_filename (source_filename),
            KEY idx_import_batch_imported_at (imported_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tickets (
            batch_id BIGINT UNSIGNED NOT NULL,
            record_index INT NOT NULL,
            source_file VARCHAR(255) NOT NULL,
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
            PRIMARY KEY (batch_id, record_index),
            KEY idx_tickets_id_ticket (id_ticket),
            KEY idx_tickets_ref_demande (ref_demande),
            KEY idx_tickets_date_modif (date_modif),
            KEY idx_tickets_statut (statut),
            CONSTRAINT fk_tickets_batch
                FOREIGN KEY (batch_id) REFERENCES import_batch(batch_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_phase_history (
            batch_id BIGINT UNSIGNED NOT NULL,
            record_index INT NOT NULL,
            sequence_no INT NOT NULL,
            phase_date DATETIME NULL,
            etape VARCHAR(255) NULL,
            message TEXT NULL,
            utilisateur VARCHAR(255) NULL,
            PRIMARY KEY (batch_id, record_index, sequence_no),
            KEY idx_ticket_phase_history_batch (batch_id),
            CONSTRAINT fk_ticket_phase_history_ticket
                FOREIGN KEY (batch_id, record_index) REFERENCES tickets(batch_id, record_index)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_demande_history (
            batch_id BIGINT UNSIGNED NOT NULL,
            record_index INT NOT NULL,
            sequence_no INT NOT NULL,
            profil VARCHAR(255) NULL,
            utilisateur VARCHAR(255) NULL,
            statut VARCHAR(255) NULL,
            PRIMARY KEY (batch_id, record_index, sequence_no),
            KEY idx_ticket_demande_history_batch (batch_id),
            CONSTRAINT fk_ticket_demande_history_ticket
                FOREIGN KEY (batch_id, record_index) REFERENCES tickets(batch_id, record_index)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ticket_propositions (
            batch_id BIGINT UNSIGNED NOT NULL,
            record_index INT NOT NULL,
            sequence_no INT NOT NULL,
            added_ts DATETIME NULL,
            comment_text TEXT NULL,
            login_name VARCHAR(255) NULL,
            proposition_text TEXT NULL,
            response_du_client TEXT NULL,
            PRIMARY KEY (batch_id, record_index, sequence_no),
            KEY idx_ticket_propositions_batch (batch_id),
            CONSTRAINT fk_ticket_propositions_ticket
                FOREIGN KEY (batch_id, record_index) REFERENCES tickets(batch_id, record_index)
                ON DELETE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """
    )


def register_batch(cursor, input_path: Path, file_size: int, file_sha256: str) -> int:
    cursor.execute(
        """
        INSERT INTO import_batch (
            source_file, source_filename, file_size_bytes, file_sha256, status
        ) VALUES (%s, %s, %s, %s, 'STARTED')
        """,
        (str(input_path.resolve()), input_path.name, file_size, file_sha256),
    )
    return int(cursor.lastrowid)


def update_batch_status(cursor, batch_id: int, status: str, counts: Counts, notes: str = "") -> None:
    cursor.execute(
        """
        UPDATE import_batch
        SET status = %s,
            row_count_tickets = %s,
            row_count_phase_history = %s,
            row_count_demande_history = %s,
            row_count_propositions = %s,
            notes = NULLIF(%s, '')
        WHERE batch_id = %s
        """,
        (
            status,
            counts.tickets,
            counts.phase_history,
            counts.demande_history,
            counts.propositions,
            notes,
            batch_id,
        ),
    )


def find_batch_by_sha(cursor, db_name: str, file_sha256: str) -> tuple[int, str] | None:
    ensure_schema(cursor, db_name)
    cursor.execute(
        """
        SELECT batch_id, source_filename
        FROM import_batch
        WHERE file_sha256 = %s
        ORDER BY batch_id DESC
        LIMIT 1
        """,
        (file_sha256,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return int(row[0]), str(row[1])


def transform_ticket(record: dict, source_file: str, record_index: int, batch_id: int) -> dict:
    return {
        "batch_id": batch_id,
        "record_index": record_index,
        "source_file": source_file,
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


def insert_ticket(cursor, ticket: dict) -> None:
    placeholders = ", ".join(["%s"] * len(ticket))
    columns = ", ".join(ticket.keys())
    cursor.execute(f"INSERT INTO tickets ({columns}) VALUES ({placeholders})", list(ticket.values()))


def insert_phase_history(cursor, batch_id: int, record_index: int, entries: list[dict]) -> int:
    if not entries:
        return 0
    rows = [
        (
            batch_id,
            record_index,
            index,
            parse_fr_datetime(entry.get("Date")),
            to_optional_str(entry.get("Etape")),
            to_optional_str(entry.get("Message")),
            to_optional_str(entry.get("Utilisateur")),
        )
        for index, entry in enumerate(entries, start=1)
    ]
    cursor.executemany(
        """
        INSERT INTO ticket_phase_history (
            batch_id, record_index, sequence_no, phase_date, etape, message, utilisateur
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        rows,
    )
    return len(rows)


def insert_demande_history(cursor, batch_id: int, record_index: int, entries: list[dict]) -> int:
    if not entries:
        return 0
    rows = [
        (
            batch_id,
            record_index,
            index,
            to_optional_str(entry.get("Profil")),
            to_optional_str(entry.get("Utilisateur")),
            to_optional_str(entry.get("statut")),
        )
        for index, entry in enumerate(entries, start=1)
    ]
    cursor.executemany(
        """
        INSERT INTO ticket_demande_history (
            batch_id, record_index, sequence_no, profil, utilisateur, statut
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """,
        rows,
    )
    return len(rows)


def insert_propositions(cursor, batch_id: int, record_index: int, entries: list[dict]) -> int:
    dict_entries = [entry for entry in entries if isinstance(entry, dict)]
    if not dict_entries:
        return 0
    rows = [
        (
            batch_id,
            record_index,
            index,
            parse_fr_datetime(entry.get("addedTs")),
            to_optional_str(entry.get("comment")),
            to_optional_str(entry.get("loginName")),
            to_optional_str(entry.get("proposition")),
            to_optional_str(entry.get("responseDuClient")),
        )
        for index, entry in enumerate(dict_entries, start=1)
    ]
    cursor.executemany(
        """
        INSERT INTO ticket_propositions (
            batch_id, record_index, sequence_no, added_ts, comment_text, login_name, proposition_text, response_du_client
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        rows,
    )
    return len(rows)


def count_rows_for_batch(cursor, table_name: str, batch_id: int) -> int:
    cursor.execute(f"SELECT COUNT(*) FROM {table_name} WHERE batch_id = %s", (batch_id,))
    row = cursor.fetchone()
    return int(row[0])


def get_loaded_counts(cursor, batch_id: int) -> Counts:
    return Counts(
        tickets=count_rows_for_batch(cursor, "tickets", batch_id),
        phase_history=count_rows_for_batch(cursor, "ticket_phase_history", batch_id),
        demande_history=count_rows_for_batch(cursor, "ticket_demande_history", batch_id),
        propositions=count_rows_for_batch(cursor, "ticket_propositions", batch_id),
    )


def import_file_to_staging(json_path: Path) -> tuple[str, int, Counts]:
    connection = connect_with_retry()
    staging_db_name = build_database_name("MARIADB_STAGING_PREFIX", "unifibregps_staging")
    counts = Counts()
    batch_id = 0
    file_size = json_path.stat().st_size
    file_sha256 = sha256sum(json_path)

    try:
        with connection.cursor() as cursor:
            create_database(cursor, staging_db_name)
            grant_database_access(cursor, staging_db_name)
            ensure_schema(cursor, staging_db_name)
            batch_id = register_batch(cursor, json_path, file_size, file_sha256)
            connection.commit()

            for record_index, record in enumerate(stream_records(json_path), start=1):
                insert_ticket(cursor, transform_ticket(record, json_path.name, record_index, batch_id))
                counts.tickets += 1
                counts.phase_history += insert_phase_history(
                    cursor, batch_id, record_index, record.get("phase_history") or []
                )
                counts.demande_history += insert_demande_history(
                    cursor, batch_id, record_index, record.get("demande_history") or []
                )
                counts.propositions += insert_propositions(
                    cursor, batch_id, record_index, record.get("proposition") or []
                )

                if counts.tickets % int(env("BATCH_SIZE", "500")) == 0:
                    connection.commit()
                    logger.info("Processed %s records into %s", counts.tickets, staging_db_name)

            actual_counts = get_loaded_counts(cursor, batch_id)
            if actual_counts != counts:
                raise RuntimeError(f"Loaded row counts do not match expected counts: expected={counts}, actual={actual_counts}")
            update_batch_status(cursor, batch_id, "LOADED", actual_counts)
            connection.commit()
            return staging_db_name, batch_id, actual_counts
    except Exception as exc:
        connection.rollback()
        if batch_id:
            try:
                with connection.cursor() as cursor:
                    ensure_schema(cursor, staging_db_name)
                    update_batch_status(cursor, batch_id, "FAILED", counts, str(exc))
                    connection.commit()
            except Exception:
                pass
        raise
    finally:
        connection.close()


def promote_table(cursor, prod_db_name: str, prod_batch_id: int, staging_db_name: str, staging_batch_id: int, table_name: str, columns: list[str]) -> None:
    projected = ", ".join("%s AS batch_id" if col == "batch_id" else col for col in columns)
    insert_columns = ", ".join(columns)
    sql = f"""
        INSERT INTO `{prod_db_name}`.{table_name} ({insert_columns})
        SELECT {projected}
        FROM `{staging_db_name}`.{table_name}
        WHERE batch_id = %s
    """
    params: list[object] = []
    for col in columns:
        if col == "batch_id":
            params.append(prod_batch_id)
    params.append(staging_batch_id)
    cursor.execute(sql, tuple(params))


def promote_to_production(json_path: Path, staging_db_name: str, staging_batch_id: int, counts: Counts) -> tuple[int, bool]:
    prod_db_name = env("MARIADB_PROD_DATABASE", "unifibregps_prod")
    file_size = json_path.stat().st_size
    file_sha256 = sha256sum(json_path)
    connection = connect_with_retry()
    prod_batch_id = 0

    try:
        with connection.cursor() as cursor:
            create_database(cursor, prod_db_name)
            grant_database_access(cursor, prod_db_name)
            ensure_schema(cursor, prod_db_name)
            duplicate = find_batch_by_sha(cursor, prod_db_name, file_sha256)
            if duplicate is not None:
                connection.commit()
                return duplicate[0], True

            cursor.execute(f"USE `{prod_db_name}`")
            prod_batch_id = register_batch(cursor, json_path, file_size, file_sha256)
            update_batch_status(cursor, prod_batch_id, "STARTED", counts, f"staging_db={staging_db_name}; staging_batch_id={staging_batch_id}")

            promote_table(
                cursor,
                prod_db_name,
                prod_batch_id,
                staging_db_name,
                staging_batch_id,
                "tickets",
                [
                    "batch_id", "record_index", "source_file", "nds", "bilan_propose", "cas_usage", "cid",
                    "civilite", "code_postal", "date_creation_demande", "date_creation_ticket", "date_fin_demande",
                    "date_fin_estimee", "date_modif", "date_rdv_client", "date_rdvtech", "date_reveil",
                    "dernier_commentaire", "dernier_conseiller", "entite_client", "entite_traitement",
                    "evol_demande", "id_canal", "id_cas_usage", "id_offre", "id_ticket", "label_offre",
                    "mmverite", "mobile_contact", "motif", "msisdn", "nom_boutique", "nom_client", "nom_du_test",
                    "observation", "pid_cliend", "prenom_client", "prevision_j90", "priorite", "ref_demande",
                    "ref_ext2", "ref_ext3", "ref_ext4", "ref_ext5", "ref_ext6", "sans_interaction", "score",
                    "situation", "statut", "statut_oceane", "vigilance", "imported_at"
                ],
            )
            promote_table(
                cursor,
                prod_db_name,
                prod_batch_id,
                staging_db_name,
                staging_batch_id,
                "ticket_phase_history",
                ["batch_id", "record_index", "sequence_no", "phase_date", "etape", "message", "utilisateur"],
            )
            promote_table(
                cursor,
                prod_db_name,
                prod_batch_id,
                staging_db_name,
                staging_batch_id,
                "ticket_demande_history",
                ["batch_id", "record_index", "sequence_no", "profil", "utilisateur", "statut"],
            )
            promote_table(
                cursor,
                prod_db_name,
                prod_batch_id,
                staging_db_name,
                staging_batch_id,
                "ticket_propositions",
                ["batch_id", "record_index", "sequence_no", "added_ts", "comment_text", "login_name", "proposition_text", "response_du_client"],
            )

            actual_counts = get_loaded_counts(cursor, prod_batch_id)
            if actual_counts != counts:
                raise RuntimeError(f"Production row counts do not match staging counts: expected={counts}, actual={actual_counts}")
            update_batch_status(cursor, prod_batch_id, "LOADED", actual_counts, f"staging_db={staging_db_name}; staging_batch_id={staging_batch_id}")
            connection.commit()
            return prod_batch_id, False
    except Exception as exc:
        connection.rollback()
        if prod_batch_id:
            try:
                with connection.cursor() as cursor:
                    ensure_schema(cursor, prod_db_name)
                    update_batch_status(cursor, prod_batch_id, "FAILED", counts, str(exc))
                    connection.commit()
            except Exception:
                pass
        raise
    finally:
        connection.close()


def drop_database(db_name: str) -> None:
    connection = connect_with_retry()
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"DROP DATABASE IF EXISTS `{db_name}`")
        connection.commit()
    finally:
        connection.close()


def process_one_file(json_path: Path, archive_dir: Path) -> None:
    logger.info("Starting import for %s", json_path.name)
    file_sha256 = sha256sum(json_path)
    prod_db_name = env("MARIADB_PROD_DATABASE", "unifibregps_prod")

    connection = connect_with_retry()
    try:
        with connection.cursor() as cursor:
            create_database(cursor, prod_db_name)
            grant_database_access(cursor, prod_db_name)
            duplicate = find_batch_by_sha(cursor, prod_db_name, file_sha256)
            connection.commit()
        if duplicate is not None:
            archive_json_file(json_path, archive_dir)
            logger.info("Skipped duplicate file %s; existing prod batch_id=%s", json_path.name, duplicate[0])
            return
    finally:
        connection.close()

    staging_db_name, staging_batch_id, counts = import_file_to_staging(json_path)
    prod_batch_id, duplicate = promote_to_production(json_path, staging_db_name, staging_batch_id, counts)

    if not env_bool("KEEP_STAGING_DB", False):
        drop_database(staging_db_name)

    archive_json_file(json_path, archive_dir)
    if duplicate:
        logger.info("Skipped duplicate file %s during promotion; prod batch_id=%s", json_path.name, prod_batch_id)
    else:
        logger.info(
            "Imported %s; staging_db=%s; prod_db=%s; prod_batch_id=%s",
            json_path.name,
            staging_db_name,
            prod_db_name,
            prod_batch_id,
        )


def run_one_shot() -> int:
    source_dir = Path(env("JSON_INPUT_DIR", "/json-source"))
    archive_dir = Path(env("JSON_ARCHIVE_DIR", str(source_dir / "archive")))
    file_pattern = env("JSON_FILE_PATTERN", "*.json")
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
            process_one_file(json_path, archive_dir)
        except Exception:
            logger.exception("Import failed for %s", json_path.name)
            return 1
    return 0


def run_watch_loop() -> int:
    try:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer
    except ImportError as exc:
        raise SystemExit("Missing dependency 'watchdog'. Install it with: pip install -r requirements.txt") from exc

    source_dir = Path(env("JSON_INPUT_DIR", "/json-source"))
    archive_dir = Path(env("JSON_ARCHIVE_DIR", str(source_dir / "archive")))
    stable_seconds = float(env("FILE_STABLE_SECONDS", "60"))
    file_pattern = env("JSON_FILE_PATTERN", "*.json")

    if not source_dir.exists():
        raise SystemExit(f"JSON input directory not found: {source_dir}")
    archive_dir.mkdir(parents=True, exist_ok=True)

    queue: Queue[Path] = Queue()
    queued: set[Path] = set()
    processing: set[Path] = set()

    def is_candidate(path: Path) -> bool:
        return path.is_file() and path.match(file_pattern)

    class WatchHandler(FileSystemEventHandler):
        def _enqueue(self, raw_path: str):
            path = Path(raw_path).resolve()
            if not is_candidate(path):
                return
            if path in queued or path in processing:
                return
            queued.add(path)
            queue.put(path)

        def on_closed(self, event):
            if not event.is_directory:
                self._enqueue(event.src_path)

        def on_created(self, event):
            if not event.is_directory:
                self._enqueue(event.src_path)

        def on_moved(self, event):
            if not event.is_directory:
                self._enqueue(event.dest_path)

    observer = Observer()
    observer.schedule(WatchHandler(), str(source_dir), recursive=False)
    observer.start()

    for backlog in discover_json_files(source_dir, file_pattern):
        if backlog not in queued:
            queued.add(backlog.resolve())
            queue.put(backlog.resolve())

    logger.info("Watching %s for %s; archive_dir=%s", source_dir, file_pattern, archive_dir)
    try:
        while True:
            try:
                candidate = queue.get(timeout=1.0)
            except Empty:
                continue
            queued.discard(candidate)
            processing.add(candidate)
            try:
                while not is_file_ready(candidate, int(stable_seconds), 1):
                    time.sleep(min(1.0, stable_seconds / 2))
                process_one_file(candidate, archive_dir)
            except Exception as exc:
                logger.error("ERROR while processing %s: %s", candidate.name, exc)
            finally:
                processing.discard(candidate)
    except KeyboardInterrupt:
        logger.info("Stopping watch mode")
        return 0
    finally:
        observer.stop()
        observer.join()


def main() -> int:
    if "--watch" in sys.argv[1:]:
        return run_watch_loop()
    return run_one_shot()


if __name__ == "__main__":
    sys.exit(main())
