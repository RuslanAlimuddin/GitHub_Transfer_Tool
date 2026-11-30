"""Consistent, read-only recovery snapshot tests."""
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.recovery_journal import SQLiteRecoveryJournal


class RecoverySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "recovery.sqlite3"
        self.journal = SQLiteRecoveryJournal(self.path)
        self.operation_id = uuid4()
        self.journal.create_operation(
            self.operation_id,
            operation_kind="move",
            plan_fingerprint="snapshot-test",
            app_instance_id="snapshot-tests",
            resources=[
                {"repository_key": "repo:snapshot", "branch_name": "main", "resource_role": "source"},
                {"repository_key": "repo:snapshot", "branch_name": "release", "resource_role": "destination"},
            ],
        )
        self.journal.append_event(
            self.operation_id, idempotency_key="lease", event_type="lease",
            stage="lease", new_state="LEASED", resource_state="locked",
        )

    def test_snapshot_contains_summary_and_all_resources(self):
        records = self.journal.list_unresolved_operations_snapshot()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["operation_id"], str(self.operation_id))
        self.assertEqual(record["state"], "LEASED")
        self.assertEqual(
            {(r["repository_key"], r["branch_name"], r["recovery_state"])
             for r in record["resources"]},
            {
                ("repo:snapshot", "main", "locked"),
                ("repo:snapshot", "release", "locked"),
            },
        )

    def test_snapshot_executes_no_database_write_or_checkpoint_statement(self):
        original_connect = self.journal._connect
        denied = {
            sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
            sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TABLE,
            sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_DROP_TABLE,
            sqlite3.SQLITE_ALTER_TABLE,
        }
        observed = []

        def guarded_connect():
            conn = original_connect()
            def authorizer(action, arg1, arg2, database, trigger):
                observed.append((action, arg1, arg2))
                if action in denied:
                    return sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_PRAGMA and str(arg1).lower() in {
                    "wal_checkpoint", "journal_mode", "user_version",
                }:
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            conn.set_authorizer(authorizer)
            return conn

        self.journal._connect = guarded_connect
        try:
            before = self.journal.get_operation(self.operation_id)
            result = self.journal.list_unresolved_operations_snapshot()
            after = self.journal.get_operation(self.operation_id)
        finally:
            self.journal._connect = original_connect
        self.assertEqual(before, after)
        self.assertEqual(len(result), 1)
        self.assertTrue(observed)
        self.assertFalse(any(action in denied for action, _, _ in observed))
        self.assertFalse(any(
            action == sqlite3.SQLITE_PRAGMA and str(arg1).lower() in {
                "wal_checkpoint", "journal_mode", "user_version",
            }
            for action, arg1, _ in observed
        ))

    def test_concurrent_writer_never_produces_mixed_state_and_resource_snapshot(self):
        stop = threading.Event()
        started = threading.Event()
        failures = []

        def writer():
            conn = sqlite3.connect(str(self.path), timeout=2, isolation_level=None)
            try:
                started.set()
                for index in range(120):
                    conn.execute("BEGIN IMMEDIATE")
                    if index % 2 == 0:
                        conn.execute(
                            "UPDATE operations SET state='MUTATION_STARTED' WHERE operation_id=?",
                            (str(self.operation_id),),
                        )
                        conn.execute(
                            "UPDATE operation_resources SET recovery_state='quarantined' WHERE operation_id=?",
                            (str(self.operation_id),),
                        )
                    else:
                        conn.execute(
                            "UPDATE operations SET state='LEASED' WHERE operation_id=?",
                            (str(self.operation_id),),
                        )
                        conn.execute(
                            "UPDATE operation_resources SET recovery_state='locked' WHERE operation_id=?",
                            (str(self.operation_id),),
                        )
                    conn.commit()
            except BaseException as exc:
                failures.append(type(exc).__name__)
            finally:
                conn.close()
                stop.set()

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        self.assertTrue(started.wait(2))
        snapshots = 0
        while not stop.is_set() or snapshots < 40:
            records = self.journal.list_unresolved_operations_snapshot()
            for record in records:
                expected = "locked" if record["state"] == "LEASED" else "quarantined"
                states = {resource["recovery_state"] for resource in record["resources"]}
                self.assertEqual(states, {expected})
                snapshots += 1
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        self.assertGreaterEqual(snapshots, 40)

    def test_terminal_operations_are_excluded(self):
        self.journal.append_event(
            self.operation_id, idempotency_key="done", event_type="finished",
            stage="done", new_state="FAILED",
        )
        self.assertEqual(self.journal.list_unresolved_operations_snapshot(), [])


if __name__ == "__main__":
    unittest.main()
