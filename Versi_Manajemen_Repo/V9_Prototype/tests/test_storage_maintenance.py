"""Backup, restore, and process-instance guard tests for local V9 storage."""
import sqlite3
from contextlib import closing
import os
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.instance_guard import (
    InstanceAlreadyRunning, SingleInstanceGuard, default_mutex_name,
)
from engine_v9.recovery_journal import JournalConflict, JournalIntegrityError, SQLiteRecoveryJournal
from engine_v9.storage_maintenance import backup_database, restore_database


_ACTIVE_MUTEXES = set()


class FakeMutexBackend:
    def __init__(self, name):
        if name in _ACTIVE_MUTEXES:
            raise InstanceAlreadyRunning(name)
        _ACTIVE_MUTEXES.add(name)
        self.name = name

    def close(self):
        _ACTIVE_MUTEXES.discard(self.name)


class StorageMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.source_path = root / "source.sqlite3"
        self.target_path = root / "target.sqlite3"
        self.backup_path = root / "backup.sqlite3"
        self.source = SQLiteRecoveryJournal(self.source_path)
        self.target = SQLiteRecoveryJournal(self.target_path)

    def create_operation(self, journal, operation_id):
        return journal.create_operation(
            operation_id, operation_kind="copy", plan_fingerprint="storage-test",
            app_instance_id="storage-test",
            resources=[{"repository_key": "repo:" + str(operation_id), "branch_name": "main"}],
        )

    def test_backup_api_creates_valid_consistent_backup(self):
        operation_id = uuid4()
        self.create_operation(self.source, operation_id)
        result = backup_database(self.source, self.backup_path)
        self.assertEqual(result, self.backup_path.resolve())
        with closing(sqlite3.connect(result)) as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM operations WHERE operation_id=?", (str(operation_id),)
            ).fetchone()[0], 1)
            self.assertEqual(conn.execute(
                "SELECT value FROM journal_meta WHERE key='schema_version'"
            ).fetchone()[0], "3")

    def test_backup_rejects_active_database_as_destination(self):
        with self.assertRaises(ValueError):
            backup_database(self.source, self.source_path)

    def test_restore_requires_held_single_instance_guard(self):
        with self.assertRaises(RuntimeError):
            restore_database(self.target, self.backup_path, instance_guard=None)

    def test_restore_atomically_replaces_empty_database_from_valid_backup(self):
        source_id = uuid4()
        self.create_operation(self.source, source_id)
        backup_database(self.source, self.backup_path)
        guard = SingleInstanceGuard("test-restore", backend_factory=FakeMutexBackend).acquire()
        self.addCleanup(guard.close)

        restore_database(self.target, self.backup_path, instance_guard=guard)
        self.assertEqual(self.target.get_operation(source_id)["operation_id"], str(source_id))
        self.target.validate()

    def test_backup_restore_preserves_unresolved_operation_and_quarantine_metadata(self):
        operation_id = uuid4()
        self.create_operation(self.source, operation_id)
        self.source.append_event(
            operation_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED", remote_outcome="not_started",
            resource_state="locked",
        )
        self.source.append_event(
            operation_id, idempotency_key="barrier:copy", event_type="mutation_boundary",
            stage="copy", new_state="MUTATION_STARTED", remote_outcome="unknown",
            resource_state="quarantined",
        )
        backup_database(self.source, self.backup_path)
        guard = SingleInstanceGuard("test-unresolved-restore", backend_factory=FakeMutexBackend).acquire()
        self.addCleanup(guard.close)

        restore_database(self.target, self.backup_path, instance_guard=guard)
        restored = self.target.get_operation(operation_id)
        self.assertEqual(restored["state"], "MUTATION_STARTED")
        self.assertEqual(restored["last_stage"], "copy")
        self.assertEqual(restored["resources"][0]["recovery_state"], "quarantined")
        self.assertEqual([x["operation_id"] for x in self.target.list_recovery_operations()],
                         [str(operation_id)])
        self.target.validate()

    def test_stale_backup_cannot_erase_operations_created_after_backup(self):
        older_id = uuid4()
        newer_id = uuid4()
        self.create_operation(self.target, older_id)
        backup_database(self.target, self.backup_path)
        self.create_operation(self.target, newer_id)
        guard = SingleInstanceGuard("test-stale-restore", backend_factory=FakeMutexBackend).acquire()
        self.addCleanup(guard.close)

        with self.assertRaisesRegex(JournalIntegrityError, "backup lebih lama"):
            restore_database(self.target, self.backup_path, instance_guard=guard)
        self.assertEqual(self.target.get_operation(older_id)["operation_id"], str(older_id))
        self.assertEqual(self.target.get_operation(newer_id)["operation_id"], str(newer_id))
        self.target.validate()

    def test_stale_backup_cannot_erase_newer_events_for_existing_operation(self):
        operation_id = uuid4()
        self.create_operation(self.target, operation_id)
        backup_database(self.target, self.backup_path)
        self.target.append_event(
            operation_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED", remote_outcome="not_started",
            resource_state="locked",
        )
        guard = SingleInstanceGuard("test-stale-event-restore", backend_factory=FakeMutexBackend).acquire()
        self.addCleanup(guard.close)

        with self.assertRaisesRegex(JournalIntegrityError, "Restore ditolak"):
            restore_database(self.target, self.backup_path, instance_guard=guard)
        self.assertEqual(self.target.get_operation(operation_id)["state"], "LEASED")
        self.target.validate()

    def test_corrupt_backup_never_replaces_active_database(self):
        target_id = uuid4()
        self.create_operation(self.target, target_id)
        self.backup_path.write_bytes(b"not a sqlite database")
        guard = SingleInstanceGuard("test-corrupt-restore", backend_factory=FakeMutexBackend).acquire()
        self.addCleanup(guard.close)

        with self.assertRaises((JournalIntegrityError, sqlite3.DatabaseError)):
            restore_database(self.target, self.backup_path, instance_guard=guard)
        self.assertEqual(self.target.get_operation(target_id)["operation_id"], str(target_id))
        self.target.validate()

    def test_single_instance_guard_rejects_second_owner_and_releases(self):
        first = SingleInstanceGuard("test-single-instance", backend_factory=FakeMutexBackend)
        second = SingleInstanceGuard("test-single-instance", backend_factory=FakeMutexBackend)
        first.acquire()
        self.assertTrue(first.is_held)
        with self.assertRaises(InstanceAlreadyRunning):
            second.acquire()
        first.close()
        self.assertFalse(first.is_held)
        second.acquire()
        self.assertTrue(second.is_held)
        second.close()
        second.close()

    def test_mutex_name_is_stable_and_scoped_by_user_identity(self):
        self.assertEqual(default_mutex_name("Bos"), default_mutex_name("bos"))
        self.assertNotEqual(default_mutex_name("user-a"), default_mutex_name("user-b"))
        self.assertTrue(default_mutex_name("Bos").startswith("Local\\GitHubTransferTool.V9."))


    @unittest.skipUnless(os.name == "nt", "Native Windows mutex test requires Windows.")
    def test_native_windows_mutex_rejects_second_guard(self):
        name = "Local\\GitHubTransferTool.V9.test.native"
        first = SingleInstanceGuard(name).acquire()
        self.addCleanup(first.close)
        with self.assertRaises(InstanceAlreadyRunning):
            SingleInstanceGuard(name).acquire()


if __name__ == "__main__":
    unittest.main()
