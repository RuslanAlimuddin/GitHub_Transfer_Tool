"""Deterministic SQLite commit-fault and hard-crash tests for mutation barriers."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from engine_v9.concurrency import (
    BranchResource, ConcurrencyCoordinator, CoordinatorSafeMode,
)
from engine_v9.contracts import RepositoryIdentity, SnapshotState
from engine_v9.coordinated_workflow import CoordinatedMockTransferWorkflow
from engine_v9.identity import CanonicalRepositoryIdentityResolver
from engine_v9.recovery_journal import SQLiteRecoveryJournal
from engine_v9.transfer import TransferItem, TransferPlan
from engine_v9.workflow_adapter import MockTransferBackend, MockTransferWorkflowAdapter


class CommitFaultJournal(SQLiteRecoveryJournal):
    """Fail on the third transaction: operation, lease, then mutation barrier."""
    def __init__(self, path, *, fault):
        self.transaction_number = 0
        self.fault = fault
        super().__init__(path)

    def _before_transaction_commit(self):
        self.transaction_number += 1
        if self.transaction_number == 3 and self.fault == "before":
            raise OSError("injected journal write failure")
        if self.transaction_number == 3 and self.fault == "disk_full":
            raise sqlite3.OperationalError("database or disk is full")
        if self.transaction_number == 3 and self.fault == "readonly":
            raise sqlite3.OperationalError("attempt to write a readonly database")

    def _after_transaction_commit(self):
        if self.transaction_number == 3 and self.fault == "after":
            raise OSError("injected commit acknowledgement lost")


class JournalFaultInjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "recovery.sqlite3"
        self.source = RepositoryIdentity("alice", "source", 11)
        self.destination = RepositoryIdentity("bob", "destination", 22)
        self.source_snapshot = SnapshotState(self.source, "main", "source-head", True)
        self.destination_snapshot = SnapshotState(self.destination, "main", "destination-head", True)
        self.operation_id = uuid4()
        self.plan = TransferPlan(
            self.operation_id, self.source_snapshot, self.destination_snapshot,
            (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),), move=True,
        )

    def run_faulted_workflow(self, fault):
        journal = CommitFaultJournal(self.path, fault=fault)
        coordinator = ConcurrencyCoordinator()
        workflow = CoordinatedMockTransferWorkflow(
            coordinator, CanonicalRepositoryIdentityResolver(),
            journal=journal, app_instance_id="fault-injection-test",
        )
        backend = MockTransferBackend(
            self.source_snapshot, self.destination_snapshot,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None},
        )
        with self.assertRaises((OSError, sqlite3.OperationalError)):
            workflow.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(backend.calls, [], "Backend tidak boleh dipanggil bila barrier gagal.")
        # Quarantine deliberately retains the lease until explicit recovery.
        self.assertEqual(coordinator.snapshot()["active_leases"], 1)
        self.assertEqual(len(coordinator.snapshot()["quarantined_resources"]), 2)
        self.assertTrue(coordinator.snapshot()["safe_mode"])
        with self.assertRaises(CoordinatorSafeMode):
            coordinator.acquire(uuid4(), [BranchResource("repo:unrelated", "main")])
        return journal

    def test_failure_before_barrier_commit_rolls_back_and_never_calls_backend(self):
        journal = self.run_faulted_workflow("before")
        record = journal.get_operation(self.operation_id)
        self.assertEqual(record["state"], "QUARANTINED")
        with closing(sqlite3.connect(self.path)) as conn:
            barrier_count = conn.execute(
                "SELECT COUNT(*) FROM operation_events WHERE idempotency_key='mutation-boundary:copy'"
            ).fetchone()[0]
        self.assertEqual(barrier_count, 0, "Barrier yang gagal commit tidak boleh terlihat.")
        self.assertEqual(len(journal.list_recovery_operations()), 1)

    def test_disk_full_at_barrier_is_fail_closed(self):
        journal = self.run_faulted_workflow("disk_full")
        self.assertEqual(journal.get_operation(self.operation_id)["state"], "QUARANTINED")

    def test_readonly_database_at_barrier_is_fail_closed(self):
        journal = self.run_faulted_workflow("readonly")
        self.assertEqual(journal.get_operation(self.operation_id)["state"], "QUARANTINED")

    def test_failure_after_barrier_commit_is_durable_but_backend_still_not_called(self):
        journal = self.run_faulted_workflow("after")
        record = journal.get_operation(self.operation_id)
        self.assertEqual(record["state"], "QUARANTINED")
        with closing(sqlite3.connect(self.path)) as conn:
            barrier_count = conn.execute(
                "SELECT COUNT(*) FROM operation_events WHERE idempotency_key='mutation-boundary:copy'"
            ).fetchone()[0]
        self.assertEqual(barrier_count, 1, "Commit barrier tetap durable meski acknowledgement gagal.")
        self.assertEqual(len(journal.list_recovery_operations()), 1)

    def test_terminal_event_failure_after_backend_mutation_enters_global_safe_mode(self):
        class TerminalFaultJournal(SQLiteRecoveryJournal):
            def __init__(self, path):
                self.transaction_number = 0
                super().__init__(path)
            def _before_transaction_commit(self):
                self.transaction_number += 1
                if self.transaction_number == 5:
                    raise sqlite3.OperationalError("injected terminal event disk failure")

        journal = TerminalFaultJournal(self.path)
        coordinator = ConcurrencyCoordinator()
        workflow = CoordinatedMockTransferWorkflow(
            coordinator, CanonicalRepositoryIdentityResolver(),
            journal=journal, app_instance_id="terminal-fault-test",
        )
        backend = MockTransferBackend(
            self.source_snapshot, self.destination_snapshot,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None},
        )
        with self.assertRaises(sqlite3.OperationalError):
            workflow.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual([call[0] for call in backend.calls],
                         ["copy", "verify_destination", "refresh_source", "delete_source"])
        snapshot = coordinator.snapshot()
        self.assertTrue(snapshot["safe_mode"])
        with self.assertRaises(CoordinatorSafeMode):
            coordinator.acquire(uuid4(), [BranchResource("repo:unrelated", "main")])
        self.assertEqual(snapshot["active_leases"], 1)
        self.assertEqual(len(snapshot["quarantined_resources"]), 2)
        self.assertEqual(journal.get_operation(self.operation_id)["state"], "QUARANTINED")

    def _hard_crash_in_transaction(self, crash_point):
        operation_id = uuid4()
        script = r'''
import os, sys
from uuid import UUID
from engine_v9.recovery_journal import SQLiteRecoveryJournal
path, operation_text, point = sys.argv[1:4]
operation_id = UUID(operation_text)
journal = SQLiteRecoveryJournal(path)
journal.create_operation(
    operation_id, operation_kind="copy", plan_fingerprint="crash-test",
    app_instance_id="crash-child",
    resources=[{"repository_key":"repo:source","branch_name":"main"}],
)
journal.append_event(
    operation_id, idempotency_key="lease", event_type="lease_acquired",
    stage="lease", new_state="LEASED", remote_outcome="not_started",
    resource_state="locked",
)
class CrashJournal(SQLiteRecoveryJournal):
    def __init__(self, path):
        self.delete_barrier_armed = False
        super().__init__(path)
    def append_event(self, *args, **kwargs):
        if kwargs.get("stage") == "delete":
            self.delete_barrier_armed = True
        return super().append_event(*args, **kwargs)
    def _before_transaction_commit(self):
        if self.delete_barrier_armed and point == "before":
            os._exit(77)
    def _after_transaction_commit(self):
        if self.delete_barrier_armed and point == "after":
            os._exit(77)
crash_journal = CrashJournal(path)
crash_journal.append_event(
    operation_id, idempotency_key="barrier:copy", event_type="mutation_boundary",
    stage="copy", new_state="MUTATION_STARTED", remote_outcome="unknown",
    resource_state="quarantined",
)
crash_journal.append_event(
    operation_id, idempotency_key="barrier:delete", event_type="mutation_boundary",
    stage="delete", new_state="MUTATION_STARTED", remote_outcome="unknown",
    resource_state="quarantined",
)
os._exit(88)
'''
        completed = subprocess.run(
            [sys.executable, "-c", script, str(self.path), str(operation_id), crash_point],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(completed.returncode, 77, completed.stderr)
        reopened = SQLiteRecoveryJournal(self.path)
        return reopened.get_operation(operation_id), reopened

    def test_hard_crash_before_delete_barrier_commit_keeps_copy_barrier_only(self):
        record, journal = self._hard_crash_in_transaction("before")
        self.assertEqual(record["state"], "MUTATION_STARTED")
        self.assertEqual(record["last_stage"], "copy")
        self.assertEqual(len(journal.list_recovery_operations()), 1)

    def test_hard_crash_after_delete_barrier_commit_keeps_whole_transaction(self):
        record, journal = self._hard_crash_in_transaction("after")
        self.assertEqual(record["state"], "MUTATION_STARTED")
        self.assertEqual(record["last_stage"], "delete")
        self.assertEqual(len(journal.list_recovery_operations()), 1)


if __name__ == "__main__":
    unittest.main()
