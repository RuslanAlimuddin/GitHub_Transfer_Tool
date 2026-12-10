"""Safety tests for the SQLite recovery journal foundation."""
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from engine_v9.recovery_journal import (
    JournalConflict, JournalIntegrityError, SQLiteRecoveryJournal,
)



@contextmanager
def _sqlite_connection(path):
    connection = sqlite3.connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


class SQLiteRecoveryJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "recovery.sqlite3"
        self.journal = SQLiteRecoveryJournal(self.path)
        self.operation_id = uuid4()

    def create(self):
        return self.journal.create_operation(
            self.operation_id, operation_kind="copy", plan_fingerprint="sha256:test",
            app_instance_id="test-instance",
            resources=[
                {"repository_key": "repo:101", "branch_name": "main", "resource_role": "source"},
                {"repository_key": "repo:202", "branch_name": "main", "resource_role": "destination"},
            ],
        )

    def test_diagnostics_snapshot_rejects_resource_row_overflow_without_truncation(self):
        self.journal.create_operation(
            self.operation_id, operation_kind="copy", plan_fingerprint="sha256:test",
            app_instance_id="test-instance",
            resources=[
                {"repository_key": "repo:101", "branch_name": "main", "resource_role": "source"},
                {"repository_key": "repo:202", "branch_name": "main", "resource_role": "destination"},
            ],
        )
        with patch("engine_v9.recovery_journal.MAX_DIAGNOSTIC_RESOURCE_ROWS", 1):
            with self.assertRaises(JournalIntegrityError):
                self.journal.list_unresolved_operations_snapshot()

    def test_diagnostics_snapshot_rejects_per_operation_resource_overflow(self):
        self.journal.create_operation(
            self.operation_id, operation_kind="copy", plan_fingerprint="sha256:test",
            app_instance_id="test-instance",
            resources=[
                {"repository_key": "repo:101", "branch_name": "main", "resource_role": "source"},
                {"repository_key": "repo:202", "branch_name": "main", "resource_role": "destination"},
            ],
        )
        with patch("engine_v9.recovery_journal.MAX_DIAGNOSTIC_RESOURCES_PER_OPERATION", 1):
            with self.assertRaises(JournalIntegrityError):
                self.journal.list_unresolved_operations_snapshot()

    def test_diagnostics_snapshot_rejects_operation_limit_without_truncation(self):
        self.create()
        second_id = uuid4()
        self.journal.create_operation(
            second_id, operation_kind="copy", plan_fingerprint="sha256:test2",
            app_instance_id="test-instance",
            resources=[{"repository_key": "repo:303", "branch_name": "main", "resource_role": "source"}],
        )
        with patch("engine_v9.recovery_journal.MAX_DIAGNOSTIC_OPERATIONS", 1):
            with self.assertRaises(JournalIntegrityError):
                self.journal.list_unresolved_operations_snapshot()

    def test_database_uses_wal_full_and_foreign_keys(self):
        with _sqlite_connection(self.path) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
        # Journal-owned connections explicitly enable FULL and foreign keys.
        conn = self.journal._connect()
        try:
            self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 2)
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            conn.close()

    def test_create_operation_is_atomic_and_records_resources_and_event(self):
        record = self.create()
        self.assertEqual(record["state"], "PENDING")
        self.assertEqual(len(record["resources"]), 2)
        self.assertEqual(record["remote_outcome"], "not_started")
        with _sqlite_connection(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operation_events").fetchone()[0], 1)

    def test_duplicate_operation_id_is_rejected(self):
        self.create()
        with self.assertRaises(JournalConflict):
            self.journal.create_operation(
                self.operation_id, operation_kind="copy", plan_fingerprint="x",
                app_instance_id="test", resources=[{"repository_key": "r", "branch_name": "main"}],
            )

    def test_event_idempotency_returns_original_event(self):
        self.create()
        self.journal.append_event(
            self.operation_id, idempotency_key="lease", event_type="lease_acquired", stage="lease",
            new_state="LEASED", remote_outcome="not_started", resource_state="locked",
        )
        first = self.journal.append_event(
            self.operation_id, idempotency_key="barrier:copy:1", event_type="mutation_boundary",
            stage="copy", new_state="MUTATION_STARTED", remote_outcome="unknown",
            resource_state="quarantined", details={"attempt": 1},
        )
        duplicate = self.journal.append_event(
            self.operation_id, idempotency_key="barrier:copy:1", event_type="mutation_boundary",
            stage="copy", new_state="MUTATION_STARTED", remote_outcome="unknown",
            resource_state="quarantined", details={"attempt": 1},
        )
        self.assertFalse(first["duplicate"])
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(first["event_id"], duplicate["event_id"])
        self.assertEqual(len(self.journal.list_recovery_operations()), 1)

    def test_idempotency_key_cannot_be_reused_for_different_event(self):
        self.create()
        self.journal.append_event(self.operation_id, idempotency_key="same", event_type="one", stage="x")
        with self.assertRaises(JournalConflict):
            self.journal.append_event(self.operation_id, idempotency_key="same", event_type="two", stage="y")

    def test_idempotency_key_rejects_changed_payload(self):
        self.create()
        self.journal.append_event(
            self.operation_id, idempotency_key="same", event_type="stage", stage="copy",
            details={"attempt": 1},
        )
        with self.assertRaises(JournalConflict):
            self.journal.append_event(
                self.operation_id, idempotency_key="same", event_type="stage", stage="delete",
                details={"attempt": 2},
            )

    def test_terminal_state_rejects_further_events(self):
        self.create()
        self.journal.append_event(
            self.operation_id, idempotency_key="lease", event_type="lease_acquired", stage="lease",
            new_state="LEASED", remote_outcome="not_started", resource_state="locked",
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="barrier", event_type="mutation_boundary", stage="copy",
            new_state="MUTATION_STARTED", remote_outcome="unknown", resource_state="quarantined",
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="finish", event_type="finished", stage="done",
            new_state="SUCCEEDED", remote_outcome="known", resource_state="reconciled",
        )
        with self.assertRaises(JournalConflict):
            self.journal.append_event(self.operation_id, idempotency_key="late", event_type="late", stage="late")

    def test_corrupt_wal_header_fails_closed_without_opening_empty_journal(self):
        child = r'''
import os, sqlite3, sys
from uuid import uuid4
from engine_v9.recovery_journal import SQLiteRecoveryJournal
path = sys.argv[1]
holder = sqlite3.connect(path)
holder.execute("PRAGMA journal_mode=WAL")
holder.execute("PRAGMA wal_autocheckpoint=0")
journal = SQLiteRecoveryJournal(path)
journal.create_operation(
    uuid4(), operation_kind="copy", plan_fingerprint="wal-test",
    app_instance_id="wal-crash",
    resources=[{"repository_key":"repo:wal","branch_name":"main"}],
)
os._exit(77)
'''
        completed = subprocess.run(
            [sys.executable, "-c", child, str(self.path)],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(completed.returncode, 77, completed.stderr)
        wal_path = Path(str(self.path) + "-wal")
        self.assertTrue(wal_path.is_file())
        with wal_path.open("r+b") as wal_file:
            wal_file.write(b"CORRUPTED-WAL!!!")
            wal_file.flush()
        with self.assertRaisesRegex(JournalIntegrityError, "Header WAL tidak valid"):
            SQLiteRecoveryJournal(self.path)

    def test_validate_rejects_missing_middle_event_sequence(self):
        self.create()
        self.journal.append_event(
            self.operation_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED",
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="copy", event_type="mutation_boundary",
            stage="copy", new_state="MUTATION_STARTED",
        )
        with _sqlite_connection(self.path) as conn:
            conn.execute(
                "DELETE FROM operation_events WHERE operation_id=? AND sequence_no=2",
                (str(self.operation_id),),
            )
        with self.assertRaisesRegex(JournalIntegrityError, "Urutan atau kelengkapan event"):
            self.journal.validate()

    def test_validate_rejects_operation_without_event_history(self):
        self.create()
        with _sqlite_connection(self.path) as conn:
            conn.execute(
                "DELETE FROM operation_events WHERE operation_id=?",
                (str(self.operation_id),),
            )
        with self.assertRaisesRegex(JournalIntegrityError, "Urutan atau kelengkapan event"):
            self.journal.validate()

    def test_validate_rejects_last_stage_that_disagrees_with_latest_event(self):
        self.create()
        self.journal.append_event(
            self.operation_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED",
        )
        with _sqlite_connection(self.path) as conn:
            conn.execute(
                "UPDATE operations SET last_stage='fabricated-stage' WHERE operation_id=?",
                (str(self.operation_id),),
            )
        with self.assertRaisesRegex(JournalIntegrityError, "Metadata operasi tidak cocok"):
            self.journal.validate()

    def test_corrupt_existing_database_fails_closed(self):
        self.path.write_bytes(b"not a sqlite database")
        with self.assertRaises(JournalIntegrityError):
            SQLiteRecoveryJournal(self.path)

    def test_zero_byte_existing_database_fails_closed(self):
        empty_path = Path(self.temp.name) / "empty.sqlite3"
        empty_path.touch()
        with self.assertRaises(JournalIntegrityError):
            SQLiteRecoveryJournal(empty_path)

    def test_unknown_schema_fails_closed(self):
        self.create()
        with _sqlite_connection(self.path) as conn:
            conn.execute("UPDATE journal_meta SET value='999' WHERE key='schema_version'")
        with self.assertRaises(JournalIntegrityError):
            SQLiteRecoveryJournal(self.path)

    def test_resource_rows_roll_back_when_operation_creation_fails(self):
        self.create()
        other_id = uuid4()
        with _sqlite_connection(self.path) as conn:
            conn.execute("""
                CREATE TRIGGER reject_test_resource BEFORE INSERT ON operation_resources
                WHEN NEW.branch_name = 'force-failure'
                BEGIN SELECT RAISE(ABORT, 'injected resource insert failure'); END
            """)
        with self.assertRaises(JournalConflict):
            self.journal.create_operation(
                other_id, operation_kind="copy", plan_fingerprint="x", app_instance_id="test",
                resources=[
                    {"repository_key": "repo:1", "branch_name": "main"},
                    {"repository_key": "repo:2", "branch_name": "force-failure"},
                ],
            )
        with _sqlite_connection(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM operation_resources WHERE operation_id=?", (str(other_id),)
            ).fetchone()[0], 0)

    def test_recovery_list_excludes_terminal_success(self):
        self.create()
        self.journal.append_event(
            self.operation_id, idempotency_key="lease", event_type="lease_acquired", stage="lease",
            new_state="LEASED", remote_outcome="not_started", resource_state="locked",
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="barrier", event_type="mutation_boundary", stage="copy",
            new_state="MUTATION_STARTED", remote_outcome="unknown", resource_state="quarantined",
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="barrier", event_type="mutation_boundary", stage="copy",
            new_state="MUTATION_STARTED", remote_outcome="unknown", resource_state="quarantined",
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="finish", event_type="finished", stage="done",
            new_state="SUCCEEDED", remote_outcome="known",
        )
        self.assertEqual(self.journal.list_recovery_operations(), [])


    def test_schema_v1_migrates_transactionally_and_preserves_records(self):
        self.create()
        original = self.journal.get_operation(self.operation_id)
        with _sqlite_connection(self.path) as conn:
            conn.execute("DROP INDEX idx_operations_retention")
            conn.execute("UPDATE journal_meta SET value='1' WHERE key='schema_version'")
            conn.commit()

        migrated = SQLiteRecoveryJournal(self.path)
        self.assertEqual(migrated.get_operation(self.operation_id)["operation_id"], original["operation_id"])
        with _sqlite_connection(self.path) as conn:
            self.assertEqual(conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()[0], "3")
            self.assertIsNotNone(conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_operations_retention'"
            ).fetchone())
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operation_events").fetchone()[0], 1)

    def test_schema_migration_is_idempotent(self):
        with _sqlite_connection(self.path) as conn:
            SQLiteRecoveryJournal._run_migrations(conn)
            SQLiteRecoveryJournal._run_migrations(conn)
            self.assertEqual(conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()[0], "3")

    def test_newer_schema_is_rejected_without_downgrade(self):
        with _sqlite_connection(self.path) as conn:
            conn.execute("UPDATE journal_meta SET value='999' WHERE key='schema_version'")
            conn.commit()
        with self.assertRaises(JournalIntegrityError):
            SQLiteRecoveryJournal(self.path)
        with _sqlite_connection(self.path) as conn:
            self.assertEqual(conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()[0], "999")

    def test_failed_schema_migration_rolls_back_all_changes(self):
        with _sqlite_connection(self.path) as conn:
            conn.execute("DROP INDEX idx_operations_retention")
            conn.execute("UPDATE journal_meta SET value='1' WHERE key='schema_version'")
            conn.execute("""
                CREATE TRIGGER reject_schema_upgrade
                BEFORE UPDATE ON journal_meta
                BEGIN SELECT RAISE(ABORT, 'injected migration failure'); END
            """)
            conn.commit()
        with _sqlite_connection(self.path) as conn:
            with self.assertRaises(JournalIntegrityError):
                SQLiteRecoveryJournal._run_migrations(conn)
            self.assertEqual(conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()[0], "1")
            self.assertIsNone(conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_operations_retention'"
            ).fetchone())


    def test_retention_deletes_only_old_terminal_operations(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        cutoff = now - timedelta(days=90)
        cases = [
            # created long ago, completed long ago -> eligible
            (uuid4(), "SUCCEEDED", datetime(2024, 1, 1, tzinfo=timezone.utc),
             datetime(2025, 1, 1, tzinfo=timezone.utc)),
            # created long ago, but completed recently -> retain for 90 days after completion
            (uuid4(), "SUCCEEDED", datetime(2024, 1, 1, tzinfo=timezone.utc),
             now - timedelta(days=10)),
            # exactly on cutoff -> retain
            (uuid4(), "FAILED", datetime(2024, 1, 1, tzinfo=timezone.utc), cutoff),
            # unresolved old operation -> never delete
            (uuid4(), "UNCERTAIN", datetime(2024, 1, 1, tzinfo=timezone.utc),
             datetime(2025, 1, 1, tzinfo=timezone.utc)),
        ]
        for op_id, state, created, updated in cases:
            self.journal.create_operation(
                op_id, operation_kind="copy", plan_fingerprint="retention",
                app_instance_id="retention-test",
                resources=[{"repository_key": "repo:" + str(op_id), "branch_name": "main"}],
            )
            with _sqlite_connection(self.path) as conn:
                conn.execute(
                    "UPDATE operations SET state=?, created_at_utc=?, updated_at_utc=? WHERE operation_id=?",
                    (state,
                     created.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                     updated.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                     str(op_id)),
                )
                conn.commit()

        deleted = self.journal.prune_terminal_history(now=now, batch_size=1)
        self.assertEqual(deleted, 1)
        with _sqlite_connection(self.path) as conn:
            remaining = {row[0] for row in conn.execute("SELECT operation_id FROM operations")}
            self.assertEqual(remaining, {str(cases[1][0]), str(cases[2][0]), str(cases[3][0])})
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operation_events").fetchone()[0], 3)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM operation_resources").fetchone()[0], 3)

    def test_retention_is_idempotent_and_validates_arguments(self):
        with self.assertRaises(ValueError):
            self.journal.prune_terminal_history(older_than_days=0)
        with self.assertRaises(ValueError):
            self.journal.prune_terminal_history(batch_size=0)
        with self.assertRaises(ValueError):
            self.journal.prune_terminal_history(now=datetime(2026, 1, 1))
        self.assertEqual(self.journal.prune_terminal_history(), 0)
        self.assertEqual(self.journal.prune_terminal_history(), 0)


    def test_checkpoint_reports_busy_reader_and_succeeds_after_reader_closes(self):
        self.create()
        reader = sqlite3.connect(self.path, isolation_level=None)
        try:
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM operations").fetchone()
            self.journal.append_event(
                self.operation_id, idempotency_key="lease-for-checkpoint",
                event_type="lease_acquired", stage="lease",
                new_state="LEASED", remote_outcome="not_started",
                resource_state="locked",
            )

            # TRUNCATE must not claim success while a concurrent reader pins
            # an older WAL snapshot. The caller must retain the journal/guard.
            with self.assertRaisesRegex(JournalIntegrityError, "WAL masih digunakan"):
                self.journal.checkpoint()

            reader.execute("ROLLBACK")
            result = self.journal.checkpoint()
            self.assertEqual(result[0], 0)
            self.assertEqual(result[1], 0)
            self.assertEqual(result[2], 0)
            self.journal.validate()
            self.assertEqual(self.journal.get_operation(self.operation_id)["state"], "LEASED")
        finally:
            if reader.in_transaction:
                reader.execute("ROLLBACK")
            reader.close()


    def test_schema_v2_migrates_retention_index_to_terminal_timestamp(self):
        with _sqlite_connection(self.path) as conn:
            conn.execute("DROP INDEX idx_operations_retention")
            conn.execute(
                "CREATE INDEX idx_operations_retention ON operations(state, created_at_utc)"
            )
            conn.execute("UPDATE journal_meta SET value='2' WHERE key='schema_version'")
            conn.commit()
        SQLiteRecoveryJournal(self.path)
        with _sqlite_connection(self.path) as conn:
            version = conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()[0]
            index_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_operations_retention'"
            ).fetchone()[0]
        self.assertEqual(version, "3")
        self.assertIn("updated_at_utc", index_sql)


if __name__ == "__main__":
    unittest.main()
