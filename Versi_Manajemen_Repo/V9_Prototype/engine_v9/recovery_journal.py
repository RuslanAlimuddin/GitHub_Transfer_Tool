"""SQLite-backed local recovery journal foundation for the mock-only V9 engine.

This module records local intent and recovery evidence only. It does not perform
network access, GitHub operations, retries, or remote-state assertions.
"""
from __future__ import annotations

import json
import sqlite3
import struct
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from uuid import UUID


SCHEMA_VERSION = 3
DEFAULT_BUSY_TIMEOUT_MS = 2500
MAX_DIAGNOSTIC_OPERATIONS = 500
MAX_DIAGNOSTIC_RESOURCE_ROWS = 2000
MAX_DIAGNOSTIC_RESOURCES_PER_OPERATION = 50
# Coordinator exposes at most 2,000 active + 2,000 quarantined pairs.
MAX_DIAGNOSTIC_COORDINATOR_OPERATION_IDS = MAX_DIAGNOSTIC_OPERATIONS * 8
_TERMINAL_LOOKUP_CHUNK_SIZE = 500
_OPERATION_STATES = {
    "PENDING", "LEASED", "MUTATION_STARTED", "SUCCEEDED", "FAILED",
    "CANCELLED", "PARTIAL", "UNCERTAIN", "QUARANTINED", "RECONCILED",
}
_RESOURCE_STATES = {"locked", "quarantined", "reconciled"}
_REMOTE_OUTCOMES = {"not_started", "unknown", "known"}
_TERMINAL_STATES = {"SUCCEEDED", "FAILED", "CANCELLED", "RECONCILED"}
_ALLOWED_TRANSITIONS = {
    "PENDING": {"LEASED", "FAILED", "CANCELLED"},
    "LEASED": {"MUTATION_STARTED", "FAILED", "CANCELLED", "QUARANTINED"},
    "MUTATION_STARTED": {"MUTATION_STARTED", "SUCCEEDED", "PARTIAL", "UNCERTAIN", "QUARANTINED"},
    "PARTIAL": {"RECONCILED", "QUARANTINED"},
    "UNCERTAIN": {"RECONCILED", "QUARANTINED"},
    "QUARANTINED": {"RECONCILED"},
}


class JournalError(RuntimeError):
    """Base class for journal failures."""


class JournalIntegrityError(JournalError):
    """The journal cannot be trusted; callers must enter global SAFE_MODE."""


class JournalConflict(JournalError):
    """A requested operation/event conflicts with an existing durable record."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _json_object(value: dict | None) -> str:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("details harus berupa objek/dict.")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class SQLiteRecoveryJournal:
    """Small transactional repository; each public call owns its SQLite connection.

    The caller must keep the journal available and must treat every JournalError
    at a mutation boundary as a hard stop. The class deliberately has no
    automatic recovery, retry, retention, or transport integration.
    """

    def __init__(self, database_path: str | Path, *, busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS):
        if isinstance(busy_timeout_ms, bool) or not isinstance(busy_timeout_ms, int) or busy_timeout_ms < 0:
            raise ValueError("busy_timeout_ms harus bilangan bulat >= 0.")
        self.path = Path(database_path).expanduser().resolve()
        self.busy_timeout_ms = busy_timeout_ms
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_or_validate()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=self.busy_timeout_ms / 1000, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
            conn.execute("PRAGMA synchronous=FULL")
            return conn
        except Exception:
            # Even a corrupt database can fail while connection PRAGMAs are
            # being applied. Close the partially initialized handle immediately,
            # especially on Windows where an orphan handle blocks file cleanup.
            conn.close()
            raise

    def _before_transaction_commit(self) -> None:
        """Fault-injection seam; production implementation intentionally does nothing."""
        return None

    def _after_transaction_commit(self) -> None:
        """Fault-injection seam for the commit-acknowledgement ambiguity window."""
        return None

    @contextmanager
    def _transaction(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            self._before_transaction_commit()
            conn.commit()
            self._after_transaction_commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def _reader(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def _initialize_or_validate(self) -> None:
        # Any pre-existing file, including a zero-byte file, must validate;
        # never silently replace a damaged journal with a fresh empty schema.
        existed = self.path.exists()
        if existed:
            try:
                with self.path.open("rb") as database_file:
                    header = database_file.read(16)
            except OSError as exc:
                raise JournalIntegrityError(
                    "File journal tidak dapat dibaca; SAFE_MODE global wajib diaktifkan."
                ) from exc
            if header != b"SQLite format 3\x00":
                raise JournalIntegrityError(
                    "Header database bukan SQLite; file lama tidak boleh ditimpa."
                )
        wal_path = Path(str(self.path) + "-wal")
        if wal_path.exists():
            try:
                with wal_path.open("rb") as wal_file:
                    wal_header = wal_file.read(32)
            except OSError as exc:
                raise JournalIntegrityError(
                    "File WAL tidak dapat dibaca; SAFE_MODE global wajib diaktifkan."
                ) from exc
            if wal_header:
                page_size = struct.unpack(">I", wal_header[8:12])[0] if len(wal_header) >= 12 else 0
                if (
                    len(wal_header) < 32
                    or struct.unpack(">I", wal_header[:4])[0] not in {0x377F0682, 0x377F0683}
                    or struct.unpack(">I", wal_header[4:8])[0] != 3007000
                    or not (512 <= page_size <= 65536 and (page_size & (page_size - 1)) == 0)
                ):
                    raise JournalIntegrityError(
                        "Header WAL tidak valid; database tidak boleh dibuka atau dianggap kosong."
                    )
        try:
            conn = self._connect()
            try:
                if existed:
                    # Validate/migrate an existing file before changing its journal
                    # mode. A corrupt/unknown database must fail without creating
                    # WAL sidecars or changing its on-disk mode.
                    self._run_migrations(conn)
                # WAL is required for the active journal. New databases select it
                # before schema creation; existing databases select it only after
                # their known schema has passed the migration gate.
                mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                if str(mode).lower() != "wal":
                    raise JournalIntegrityError("SQLite WAL tidak tersedia; journal tidak dibuka.")
                if not existed:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        statements = [
                            """CREATE TABLE journal_meta (
                                key TEXT PRIMARY KEY, value TEXT NOT NULL
                            )""",
                            """CREATE TABLE operations (
                                operation_id TEXT PRIMARY KEY, schema_version INTEGER NOT NULL,
                                created_at_utc TEXT NOT NULL, updated_at_utc TEXT NOT NULL,
                                state TEXT NOT NULL, operation_kind TEXT NOT NULL,
                                last_stage TEXT NOT NULL, source_identity_json TEXT,
                                destination_identity_json TEXT, plan_fingerprint TEXT NOT NULL,
                                remote_outcome TEXT NOT NULL, recovery_note TEXT NOT NULL,
                                app_instance_id TEXT NOT NULL
                            )""",
                            """CREATE TABLE operation_resources (
                                operation_id TEXT NOT NULL REFERENCES operations(operation_id),
                                repository_key TEXT NOT NULL, branch_name TEXT NOT NULL,
                                resource_role TEXT NOT NULL, recovery_state TEXT NOT NULL,
                                PRIMARY KEY(operation_id, repository_key, branch_name)
                            )""",
                            """CREATE INDEX idx_resources_recovery
                                ON operation_resources(repository_key, branch_name, recovery_state)""",
                            """CREATE TABLE operation_events (
                                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                                operation_id TEXT NOT NULL REFERENCES operations(operation_id),
                                sequence_no INTEGER NOT NULL, idempotency_key TEXT NOT NULL,
                                event_type TEXT NOT NULL, stage TEXT NOT NULL,
                                created_at_utc TEXT NOT NULL, details_json TEXT NOT NULL,
                                UNIQUE(operation_id, sequence_no),
                                UNIQUE(operation_id, idempotency_key)
                            )""",
                            "CREATE INDEX idx_operations_retention ON operations(state, updated_at_utc)",
                            "INSERT INTO journal_meta(key, value) VALUES ('schema_version', '3')",
                        ]
                        for statement in statements:
                            conn.execute(statement)
                        conn.commit()
                    except Exception:
                        if conn.in_transaction:
                            conn.rollback()
                        raise
                self._validate_connection(conn)
            finally:
                conn.close()
        except JournalIntegrityError:
            raise
        except (sqlite3.DatabaseError, OSError) as exc:
            raise JournalIntegrityError("Journal tidak dapat dibuka/divalidasi; SAFE_MODE global wajib diaktifkan.") from exc

    @staticmethod
    def _run_migrations(conn: sqlite3.Connection) -> None:
        """Apply ordered, transactional schema upgrades; never downgrade unknown DBs."""
        try:
            row = conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()
            if row is None:
                raise JournalIntegrityError("Versi schema tidak tercatat; SAFE_MODE global wajib diaktifkan.")
            version = int(row[0])
            if version > SCHEMA_VERSION:
                raise JournalIntegrityError(
                    "Journal dibuat oleh versi aplikasi lebih baru; downgrade ditolak."
                )
            if version < 1:
                raise JournalIntegrityError("Versi schema tidak didukung; SAFE_MODE global wajib diaktifkan.")
            while version < SCHEMA_VERSION:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    if version == 1:
                        # v2 adds an index used by bounded terminal-history retention.
                        # CREATE IF NOT EXISTS makes this migration safely repeatable.
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_operations_retention "
                            "ON operations(state, created_at_utc)"
                        )
                        conn.execute(
                            "UPDATE journal_meta SET value='2' WHERE key='schema_version'"
                        )
                        version = 2
                    elif version == 2:
                        # Retention age must start when an operation becomes terminal,
                        # not when a potentially long-running operation was created.
                        conn.execute("DROP INDEX IF EXISTS idx_operations_retention")
                        conn.execute(
                            "CREATE INDEX idx_operations_retention "
                            "ON operations(state, updated_at_utc)"
                        )
                        conn.execute(
                            "UPDATE journal_meta SET value='3' WHERE key='schema_version'"
                        )
                        version = 3
                    else:
                        raise JournalIntegrityError(
                            "Tidak ada jalur migrasi untuk schema %s." % version
                        )
                    conn.commit()
                except Exception:
                    if conn.in_transaction:
                        conn.rollback()
                    raise
        except JournalIntegrityError:
            raise
        except (sqlite3.DatabaseError, ValueError, TypeError) as exc:
            raise JournalIntegrityError(
                "Migrasi schema gagal; SAFE_MODE global wajib diaktifkan."
            ) from exc

    @staticmethod
    def _validate_connection(conn: sqlite3.Connection) -> None:
        try:
            check = conn.execute("PRAGMA quick_check").fetchone()
            if not check or check[0] != "ok":
                raise JournalIntegrityError("SQLite quick_check gagal; SAFE_MODE global wajib diaktifkan.")
            version_row = conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()
            if version_row is None or int(version_row[0]) != SCHEMA_VERSION:
                raise JournalIntegrityError("Schema journal tidak dikenal; SAFE_MODE global wajib diaktifkan.")
            fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_errors:
                raise JournalIntegrityError("Foreign key journal rusak; SAFE_MODE global wajib diaktifkan.")

            # SQLite structural checks cannot detect deleted or reordered logical
            # events. Every retained operation must have a complete 1..N sequence,
            # and event insertion order must agree with that sequence.
            sequence_errors = conn.execute(
                """SELECT o.operation_id
                FROM operations AS o
                LEFT JOIN (
                    SELECT operation_id, COUNT(*) AS event_count,
                        MIN(sequence_no) AS first_sequence,
                        MAX(sequence_no) AS last_sequence
                    FROM operation_events
                    GROUP BY operation_id
                ) AS e ON e.operation_id = o.operation_id
                WHERE e.operation_id IS NULL
                   OR e.first_sequence != 1
                   OR e.last_sequence != e.event_count
                LIMIT 1"""
            ).fetchone()
            if sequence_errors:
                raise JournalIntegrityError(
                    "Urutan atau kelengkapan event journal rusak; SAFE_MODE global wajib diaktifkan."
                )

            insertion_order_errors = conn.execute(
                """SELECT 1
                FROM operation_events AS earlier
                JOIN operation_events AS later
                  ON later.operation_id = earlier.operation_id
                 AND later.event_id > earlier.event_id
                WHERE later.sequence_no <= earlier.sequence_no
                LIMIT 1"""
            ).fetchone()
            if insertion_order_errors:
                raise JournalIntegrityError(
                    "Urutan fisik event tidak sesuai sequence; SAFE_MODE global wajib diaktifkan."
                )

            operation_event_errors = conn.execute(
                """SELECT o.operation_id
                FROM operations AS o
                WHERE NOT EXISTS (
                    SELECT 1 FROM operation_events AS first_event
                    WHERE first_event.operation_id = o.operation_id
                      AND first_event.sequence_no = 1
                      AND first_event.idempotency_key = 'operation-created'
                      AND first_event.event_type = 'operation_created'
                )
                OR o.last_stage != COALESCE((
                    SELECT latest.stage FROM operation_events AS latest
                    WHERE latest.operation_id = o.operation_id
                    ORDER BY latest.sequence_no DESC LIMIT 1
                ), '')
                LIMIT 1"""
            ).fetchone()
            if operation_event_errors:
                raise JournalIntegrityError(
                    "Metadata operasi tidak cocok dengan event journal; SAFE_MODE global wajib diaktifkan."
                )

            # Validate required tables and columns by executing harmless reads.
            conn.execute("SELECT operation_id FROM operations LIMIT 0")
            conn.execute("SELECT operation_id FROM operation_resources LIMIT 0")
            conn.execute("SELECT event_id FROM operation_events LIMIT 0")
        except (sqlite3.DatabaseError, ValueError, TypeError) as exc:
            if isinstance(exc, JournalIntegrityError):
                raise
            raise JournalIntegrityError("Struktur journal tidak valid; SAFE_MODE global wajib diaktifkan.") from exc

    def checkpoint(self) -> tuple[int, int, int]:
        """Checkpoint the WAL after workers stop so the host can release storage cleanly.

        Every journal operation owns a short-lived SQLite connection. This
        explicit final checkpoint also surfaces a busy WAL instead of silently
        assuming the database is ready for backup, replacement, or process exit.
        """
        try:
            with self._reader() as conn:
                row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if row is None:
                    raise JournalIntegrityError("SQLite tidak mengembalikan status WAL checkpoint.")
                result = tuple(int(value) for value in row)
                if result[0] != 0:
                    raise JournalIntegrityError(
                        "WAL masih digunakan koneksi lain; checkpoint tidak selesai."
                    )
                return result
        except JournalIntegrityError:
            raise
        except sqlite3.DatabaseError as exc:
            raise JournalIntegrityError("WAL checkpoint gagal; journal tidak dapat ditutup dengan aman.") from exc

    def validate(self) -> None:
        try:
            with self._reader() as conn:
                self._validate_connection(conn)
        except JournalIntegrityError:
            raise
        except sqlite3.DatabaseError as exc:
            raise JournalIntegrityError("Journal tidak dapat divalidasi; SAFE_MODE global wajib diaktifkan.") from exc

    def create_operation(
        self, operation_id: UUID, *, operation_kind: str, plan_fingerprint: str,
        app_instance_id: str, resources: Iterable[dict],
        source_identity: dict | None = None, destination_identity: dict | None = None,
        recovery_note: str = "",
    ) -> dict:
        if not isinstance(operation_id, UUID):
            raise ValueError("operation_id harus UUID.")
        if not operation_kind.strip() or not plan_fingerprint.strip() or not app_instance_id.strip():
            raise ValueError("operation_kind, plan_fingerprint, dan app_instance_id wajib diisi.")
        resource_rows = list(resources)
        if not resource_rows:
            raise ValueError("Minimal satu resource wajib dicatat.")
        normalized = []
        seen = set()
        for item in resource_rows:
            if not isinstance(item, dict):
                raise ValueError("Setiap resource harus berupa dict.")
            key = (item.get("repository_key"), item.get("branch_name"))
            role = item.get("resource_role", "other")
            if not all(isinstance(x, str) and x.strip() for x in key):
                raise ValueError("repository_key dan branch_name wajib berupa teks.")
            if role not in {"source", "destination", "other"} or key in seen:
                raise ValueError("Role resource tidak valid atau resource duplikat.")
            seen.add(key)
            normalized.append((key[0], key[1], role, "locked"))
        now = _utc_now()
        op = str(operation_id)
        with self._transaction() as tx:
            try:
                tx.execute(
                    """INSERT INTO operations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (op, SCHEMA_VERSION, now, now, "PENDING", operation_kind, "",
                     _json_object(source_identity) if source_identity is not None else None,
                     _json_object(destination_identity) if destination_identity is not None else None,
                     plan_fingerprint, "not_started", recovery_note, app_instance_id),
                )
                tx.executemany(
                    """INSERT INTO operation_resources
                    (operation_id, repository_key, branch_name, resource_role, recovery_state)
                    VALUES (?, ?, ?, ?, ?)""",
                    [(op, *row) for row in normalized],
                )
                self._insert_event(tx, op, 1, "operation-created", "operation_created", "",
                                   {"state": "PENDING"})
            except sqlite3.IntegrityError as exc:
                raise JournalConflict("operation_id atau resource bertentangan dengan record journal.") from exc
        return self.get_operation(operation_id)

    @staticmethod
    def _insert_event(tx, operation_id: str, sequence_no: int, idempotency_key: str,
                      event_type: str, stage: str, details: dict) -> int:
        tx.execute(
            """INSERT INTO operation_events
            (operation_id, sequence_no, idempotency_key, event_type, stage, created_at_utc, details_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (operation_id, sequence_no, idempotency_key, event_type, stage, _utc_now(), _json_object(details)),
        )
        return int(tx.execute("SELECT last_insert_rowid()").fetchone()[0])

    def append_event(self, operation_id: UUID, *, idempotency_key: str, event_type: str,
                     stage: str, details: dict | None = None, new_state: str | None = None,
                     remote_outcome: str | None = None, resource_state: str | None = None) -> dict:
        if not isinstance(operation_id, UUID):
            raise ValueError("operation_id harus UUID.")
        if not all(isinstance(x, str) and x.strip() for x in (idempotency_key, event_type)):
            raise ValueError("idempotency_key dan event_type wajib diisi.")
        if new_state is not None and new_state not in _OPERATION_STATES:
            raise ValueError("new_state tidak dikenal.")
        if remote_outcome is not None and remote_outcome not in _REMOTE_OUTCOMES:
            raise ValueError("remote_outcome tidak dikenal.")
        if resource_state is not None and resource_state not in _RESOURCE_STATES:
            raise ValueError("resource_state tidak dikenal.")
        op = str(operation_id)
        with self._transaction() as tx:
            existing = tx.execute(
                "SELECT event_id, sequence_no, event_type, stage, details_json FROM operation_events WHERE operation_id=? AND idempotency_key=?",
                (op, idempotency_key),
            ).fetchone()
            if existing:
                expected_details = _json_object(details)
                if (existing["event_type"] != event_type or existing["stage"] != stage
                        or existing["details_json"] != expected_details):
                    raise JournalConflict("Idempotency key sudah digunakan untuk payload event berbeda.")
                return {"event_id": existing["event_id"], "sequence_no": existing["sequence_no"], "duplicate": True}
            current = tx.execute("SELECT state FROM operations WHERE operation_id=?", (op,)).fetchone()
            if current is None:
                raise JournalConflict("Operation tidak ditemukan.")
            if current["state"] in _TERMINAL_STATES:
                raise JournalConflict("Operation terminal; transisi baru ditolak.")
            if new_state is not None and new_state != current["state"]:
                allowed = _ALLOWED_TRANSITIONS.get(current["state"], set())
                if new_state not in allowed:
                    raise JournalConflict(
                        "Transisi state tidak diizinkan: %s -> %s." % (current["state"], new_state)
                    )
            seq = int(tx.execute(
                "SELECT COALESCE(MAX(sequence_no), 0) + 1 FROM operation_events WHERE operation_id=?", (op,)
            ).fetchone()[0])
            event_id = self._insert_event(tx, op, seq, idempotency_key, event_type, stage, details or {})
            sets = ["updated_at_utc=?", "last_stage=?"]
            values: list = [_utc_now(), stage]
            if new_state is not None:
                sets.append("state=?"); values.append(new_state)
            if remote_outcome is not None:
                sets.append("remote_outcome=?"); values.append(remote_outcome)
            values.append(op)
            tx.execute(f"UPDATE operations SET {', '.join(sets)} WHERE operation_id=?", values)
            if resource_state is not None:
                tx.execute("UPDATE operation_resources SET recovery_state=? WHERE operation_id=?",
                           (resource_state, op))
            return {"event_id": event_id, "sequence_no": seq, "duplicate": False}

    def get_operation(self, operation_id: UUID) -> dict:
        op = str(operation_id)
        try:
            with self._reader() as conn:
                row = conn.execute("SELECT * FROM operations WHERE operation_id=?", (op,)).fetchone()
                if row is None:
                    raise JournalConflict("Operation tidak ditemukan.")
                resources = conn.execute(
                    """SELECT repository_key, branch_name, resource_role, recovery_state
                    FROM operation_resources WHERE operation_id=?
                    ORDER BY repository_key, branch_name""", (op,)
                ).fetchall()
                return {**dict(row), "resources": [dict(x) for x in resources]}
        except sqlite3.DatabaseError as exc:
            raise JournalIntegrityError("Gagal membaca journal; SAFE_MODE global wajib diaktifkan.") from exc

    def prune_terminal_history(
        self, *, older_than_days: int = 90, now: datetime | None = None,
        batch_size: int = 500,
    ) -> int:
        """Delete only old terminal history; unresolved operations are never eligible."""
        if isinstance(older_than_days, bool) or not isinstance(older_than_days, int) or older_than_days < 1:
            raise ValueError("older_than_days harus bilangan bulat >= 1.")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError("batch_size harus bilangan bulat >= 1.")
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("now harus datetime dengan zona waktu.")
        cutoff = (current.astimezone(timezone.utc) - timedelta(days=older_than_days))
        cutoff_text = cutoff.isoformat(timespec="microseconds").replace("+00:00", "Z")
        states = tuple(sorted(_TERMINAL_STATES))
        placeholders = ",".join("?" for _ in states)
        deleted = 0
        with self._transaction() as tx:
            while True:
                rows = tx.execute(
                    "SELECT operation_id FROM operations "
                    f"WHERE state IN ({placeholders}) AND updated_at_utc < ? "
                    "ORDER BY created_at_utc LIMIT ?",
                    (*states, cutoff_text, batch_size),
                ).fetchall()
                if not rows:
                    break
                operation_ids = [row["operation_id"] for row in rows]
                marks = ",".join("?" for _ in operation_ids)
                tx.execute(f"DELETE FROM operation_events WHERE operation_id IN ({marks})", operation_ids)
                tx.execute(f"DELETE FROM operation_resources WHERE operation_id IN ({marks})", operation_ids)
                tx.execute(f"DELETE FROM operations WHERE operation_id IN ({marks})", operation_ids)
                deleted += len(operation_ids)
        return deleted

    def list_unresolved_operations_snapshot(self) -> list[dict]:
        """Read unresolved operation summaries and resources from one SQLite snapshot.

        The explicit deferred transaction pins one WAL read snapshot at the first
        SELECT. A single joined query then returns each operation and its resource
        rows from that same database version. This method performs no writes,
        integrity-check PRAGMAs, checkpoint, migration, or recovery action.
        """
        try:
            with self._reader() as conn:
                conn.execute("BEGIN")
                rows = conn.execute(
                    """SELECT
                        o.operation_id, o.state, o.operation_kind, o.last_stage,
                        o.remote_outcome, o.created_at_utc, o.updated_at_utc,
                        r.repository_key, r.branch_name, r.resource_role, r.recovery_state
                    FROM operations AS o
                    LEFT JOIN operation_resources AS r
                        ON r.operation_id = o.operation_id
                    WHERE o.state NOT IN ('SUCCEEDED', 'FAILED', 'CANCELLED', 'RECONCILED')
                    ORDER BY o.created_at_utc, o.operation_id,
                        r.repository_key, r.branch_name
                    LIMIT ?""",
                    (MAX_DIAGNOSTIC_RESOURCE_ROWS + 1,),
                ).fetchall()
                if len(rows) > MAX_DIAGNOSTIC_RESOURCE_ROWS:
                    raise JournalIntegrityError(
                        "Recovery diagnostics snapshot exceeds its safe resource-row limit."
                    )
                result: list[dict] = []
                by_id: dict[str, dict] = {}
                resource_counts: dict[str, int] = {}
                for row in rows:
                    operation_id = row["operation_id"]
                    operation = by_id.get(operation_id)
                    if operation is None:
                        if len(result) >= MAX_DIAGNOSTIC_OPERATIONS:
                            raise JournalIntegrityError(
                                "Recovery diagnostics snapshot exceeds its safe operation limit."
                            )
                        operation = {
                            "operation_id": operation_id,
                            "state": row["state"],
                            "operation_kind": row["operation_kind"],
                            "last_stage": row["last_stage"],
                            "remote_outcome": row["remote_outcome"],
                            "created_at_utc": row["created_at_utc"],
                            "updated_at_utc": row["updated_at_utc"],
                            "resources": [],
                        }
                        by_id[operation_id] = operation
                        result.append(operation)
                    if row["repository_key"] is not None:
                        resource_counts[operation_id] = resource_counts.get(operation_id, 0) + 1
                        if resource_counts[operation_id] > MAX_DIAGNOSTIC_RESOURCES_PER_OPERATION:
                            raise JournalIntegrityError(
                                "Recovery operation exceeds its safe resource limit."
                            )
                        operation["resources"].append({
                            "repository_key": row["repository_key"],
                            "branch_name": row["branch_name"],
                            "resource_role": row["resource_role"],
                            "recovery_state": row["recovery_state"],
                        })
                conn.commit()
                return result
        except sqlite3.DatabaseError as exc:
            raise JournalIntegrityError(
                "Recovery snapshot tidak dapat dibaca; SAFE_MODE global wajib diaktifkan."
            ) from exc

    def list_terminal_operation_resource_snapshot(self, operation_ids: Iterable[str]) -> list[dict]:
        """Read terminal records for bounded coordinator IDs in one SQLite snapshot.

        Coordinator can expose up to 2,000 active and 2,000 quarantined pairs.
        IDs are queried in small chunks to stay below conservative SQLite bind
        limits while the same read transaction preserves one journal snapshot.
        Missing IDs are intentionally not interpreted here: retention may have
        deleted terminal history, and cross-source timing is non-atomic.
        """
        if isinstance(operation_ids, (str, bytes)):
            raise JournalIntegrityError("Coordinator operation ID collection is invalid.")
        try:
            ids = tuple(dict.fromkeys(str(UUID(value)) for value in operation_ids))
        except (TypeError, ValueError, AttributeError) as exc:
            raise JournalIntegrityError("Coordinator operation ID collection is invalid.") from exc
        if len(ids) > MAX_DIAGNOSTIC_COORDINATOR_OPERATION_IDS:
            raise JournalIntegrityError("Coordinator operation ID set exceeds diagnostics limit.")
        if not ids:
            return []
        try:
            with self._reader() as conn:
                conn.execute("BEGIN")
                result: list[dict] = []
                by_id: dict[str, dict] = {}
                total_rows = 0
                for offset in range(0, len(ids), _TERMINAL_LOOKUP_CHUNK_SIZE):
                    chunk = ids[offset:offset + _TERMINAL_LOOKUP_CHUNK_SIZE]
                    marks = ",".join("?" for _ in chunk)
                    remaining = MAX_DIAGNOSTIC_RESOURCE_ROWS - total_rows
                    rows = conn.execute(
                        f"""SELECT o.operation_id, o.state, r.repository_key,
                            r.branch_name, r.recovery_state
                        FROM operations AS o
                        LEFT JOIN operation_resources AS r ON r.operation_id=o.operation_id
                        WHERE o.operation_id IN ({marks})
                          AND o.state IN ('SUCCEEDED','FAILED','CANCELLED','RECONCILED')
                        ORDER BY o.operation_id, r.repository_key, r.branch_name
                        LIMIT ?""",
                        (*chunk, remaining + 1),
                    ).fetchall()
                    total_rows += len(rows)
                    if total_rows > MAX_DIAGNOSTIC_RESOURCE_ROWS:
                        raise JournalIntegrityError("Terminal diagnostics snapshot exceeds resource limit.")
                    for row in rows:
                        op = by_id.get(row["operation_id"])
                        if op is None:
                            op = {"operation_id": row["operation_id"], "state": row["state"], "resources": []}
                            by_id[row["operation_id"]] = op
                            result.append(op)
                        if row["repository_key"] is not None:
                            op["resources"].append({
                                "repository_key": row["repository_key"],
                                "branch_name": row["branch_name"],
                                "recovery_state": row["recovery_state"],
                            })
                conn.commit()
                return result
        except sqlite3.DatabaseError as exc:
            raise JournalIntegrityError(
                "Terminal diagnostics snapshot tidak dapat dibaca."
            ) from exc

    def list_recovery_operations(self) -> list[dict]:
        try:
            with self._reader() as conn:
                rows = conn.execute(
                    """SELECT operation_id, state, operation_kind, last_stage, remote_outcome,
                    recovery_note, created_at_utc, updated_at_utc
                    FROM operations
                    WHERE state NOT IN ('SUCCEEDED', 'FAILED', 'CANCELLED', 'RECONCILED')
                    ORDER BY created_at_utc"""
                ).fetchall()
                return [dict(row) for row in rows]
        except sqlite3.DatabaseError as exc:
            raise JournalIntegrityError("Recovery list tidak dapat dibaca; SAFE_MODE global wajib diaktifkan.") from exc
