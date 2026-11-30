"""SQLite Backup API and guarded restore helpers for V9 local recovery data."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from uuid import uuid4

from .recovery_journal import JournalIntegrityError, SQLiteRecoveryJournal


def _validate_database(conn: sqlite3.Connection) -> None:
    check = conn.execute("PRAGMA integrity_check").fetchone()
    if not check or check[0] != "ok":
        raise JournalIntegrityError("Backup gagal integrity_check.")
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        raise JournalIntegrityError("Backup memiliki foreign-key violation.")
    SQLiteRecoveryJournal._validate_connection(conn)


def backup_database(journal: SQLiteRecoveryJournal, backup_path: str | Path) -> Path:
    """Create a consistent backup using SQLite's online Backup API, including WAL data."""
    target = Path(backup_path).expanduser().resolve()
    if target == journal.path:
        raise ValueError("Lokasi backup tidak boleh sama dengan database aktif.")
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name("." + target.name + "." + uuid4().hex + ".tmp")
    source = destination = None
    try:
        source = journal._connect()
        destination = sqlite3.connect(str(staged), isolation_level=None)
        source.backup(destination)
        _validate_database(destination)
        destination.close()
        destination = None
        source.close()
        source = None
        os.replace(staged, target)
        return target
    except JournalIntegrityError:
        raise
    except (OSError, sqlite3.DatabaseError) as exc:
        raise JournalIntegrityError("Backup SQLite gagal; file backup tidak diterbitkan.") from exc
    finally:
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            pass


def _assert_restore_preserves_active_history(active_path: Path, backup_path: Path) -> None:
    """Reject stale backups that would erase operations/events written since backup."""
    active = backup = None
    try:
        active = sqlite3.connect(str(active_path))
        backup = sqlite3.connect(str(backup_path))
        active_ops = active.execute(
            "SELECT operation_id, state, last_stage, remote_outcome FROM operations"
        ).fetchall()
        for operation_id, state, stage, outcome in active_ops:
            saved = backup.execute(
                "SELECT state, last_stage, remote_outcome FROM operations WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            if saved is None:
                raise JournalIntegrityError(
                    "Restore ditolak: backup lebih lama dan tidak memuat operasi aktif yang tercatat."
                )
            if saved != (state, stage, outcome):
                raise JournalIntegrityError(
                    "Restore ditolak: backup akan menurunkan status recovery operasi."
                )
            active_resources = active.execute(
                "SELECT repository_key, branch_name, resource_role, recovery_state "
                "FROM operation_resources WHERE operation_id=? ORDER BY repository_key, branch_name",
                (operation_id,),
            ).fetchall()
            backup_resources = backup.execute(
                "SELECT repository_key, branch_name, resource_role, recovery_state "
                "FROM operation_resources WHERE operation_id=? ORDER BY repository_key, branch_name",
                (operation_id,),
            ).fetchall()
            if active_resources != backup_resources:
                raise JournalIntegrityError(
                    "Restore ditolak: metadata resource recovery pada backup berbeda dari journal aktif."
                )
            active_events = active.execute(
                "SELECT sequence_no, idempotency_key, event_type, stage, details_json "
                "FROM operation_events WHERE operation_id=? ORDER BY sequence_no",
                (operation_id,),
            ).fetchall()
            backup_events = backup.execute(
                "SELECT sequence_no, idempotency_key, event_type, stage, details_json "
                "FROM operation_events WHERE operation_id=? ORDER BY sequence_no",
                (operation_id,),
            ).fetchall()
            if backup_events[:len(active_events)] != active_events:
                raise JournalIntegrityError(
                    "Restore ditolak: backup tidak memuat seluruh event journal aktif."
                )
    except JournalIntegrityError:
        raise
    except sqlite3.DatabaseError as exc:
        raise JournalIntegrityError(
            "Perbandingan backup dengan journal aktif gagal; restore dibatalkan."
        ) from exc
    finally:
        if backup is not None:
            backup.close()
        if active is not None:
            active.close()


def restore_database(
    journal: SQLiteRecoveryJournal, backup_path: str | Path, *, instance_guard,
) -> None:
    """Restore a validated backup atomically; caller must hold the app mutex."""
    if instance_guard is None or not getattr(instance_guard, "is_held", False):
        raise RuntimeError("Restore wajib memegang SingleInstanceGuard.")
    source_path = Path(backup_path).expanduser().resolve()
    if source_path == journal.path:
        raise ValueError("File backup tidak boleh sama dengan database aktif.")
    if not source_path.is_file():
        raise JournalIntegrityError("File backup tidak ditemukan.")

    staged = journal.path.with_name("." + journal.path.name + "." + uuid4().hex + ".restore")
    source = destination = current = None
    try:
        source = sqlite3.connect(str(source_path), timeout=journal.busy_timeout_ms / 1000)
        destination = sqlite3.connect(str(staged), isolation_level=None)
        source.backup(destination)
        _validate_database(destination)
        destination.close()
        destination = None
        source.close()
        source = None

        # The process mutex prevents a second V9 instance. A successful truncate
        # checkpoint is also required before replacing the active WAL database.
        # Never silently roll back local recovery knowledge. A backup may be
        # restored only if it contains every operation/event currently present.
        _assert_restore_preserves_active_history(journal.path, staged)

        current = journal._connect()
        checkpoint = current.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if not checkpoint or checkpoint[0] != 0:
            raise JournalIntegrityError("Database aktif sedang busy; restore dibatalkan.")
        current.close()
        current = None

        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(journal.path) + suffix)
            if sidecar.exists():
                sidecar.unlink()
        os.replace(staged, journal.path)
        journal._initialize_or_validate()
    except (JournalIntegrityError, RuntimeError, ValueError):
        raise
    except (OSError, sqlite3.DatabaseError) as exc:
        raise JournalIntegrityError("Restore gagal; database tidak boleh digunakan sebelum validasi.") from exc
    finally:
        if current is not None:
            current.close()
        if destination is not None:
            destination.close()
        if source is not None:
            source.close()
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            pass
