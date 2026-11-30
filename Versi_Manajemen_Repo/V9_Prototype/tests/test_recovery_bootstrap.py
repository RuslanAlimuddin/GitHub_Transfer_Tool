"""Startup recovery and hard-process-crash tests for V9."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.contracts import OperationStatus
from engine_v9.concurrency import (
    BranchResource, ConcurrencyCoordinator, CoordinatorBusy, CoordinatorSafeMode,
)
from engine_v9.recovery_bootstrap import RecoveryBootstrap, RecoveryStartupError
from engine_v9.recovery_journal import SQLiteRecoveryJournal


class RecoveryBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "recovery.sqlite3"
        self.journal = SQLiteRecoveryJournal(self.path)
        self.addCleanup(self.journal.checkpoint)
        self.coordinator = ConcurrencyCoordinator()

    def make_unresolved(self, state="LEASED"):
        operation_id = uuid4()
        self.journal.create_operation(
            operation_id, operation_kind="move", plan_fingerprint="sha256:crash-test",
            app_instance_id="test-process",
            resources=[
                {"repository_key": "repo:source", "branch_name": "main", "resource_role": "source"},
                {"repository_key": "repo:destination", "branch_name": "main", "resource_role": "destination"},
            ],
        )
        self.journal.append_event(
            operation_id, idempotency_key="lease", event_type="lease_acquired", stage="lease",
            new_state="LEASED", remote_outcome="not_started", resource_state="locked",
        )
        if state == "MUTATION_STARTED":
            self.journal.append_event(
                operation_id, idempotency_key="barrier:copy", event_type="mutation_boundary",
                stage="copy", new_state="MUTATION_STARTED", remote_outcome="unknown",
                resource_state="quarantined",
            )
        return operation_id

    def test_startup_restores_all_resources_from_unresolved_operation(self):
        operation_id = self.make_unresolved("MUTATION_STARTED")
        restored = RecoveryBootstrap(self.journal, self.coordinator).initialize()
        self.assertEqual(restored, (operation_id,))
        snapshot = self.coordinator.snapshot()
        self.assertEqual(len(snapshot["quarantined_resources"]), 2)
        self.assertFalse(snapshot["safe_mode"])
        for key in ("repo:source", "repo:destination"):
            with self.assertRaises(CoordinatorBusy):
                self.coordinator.acquire(uuid4(), [BranchResource(key, "main")])

    def test_terminal_operation_is_not_quarantined_on_startup(self):
        operation_id = self.make_unresolved("LEASED")
        self.journal.append_event(
            operation_id, idempotency_key="failed-before-mutation", event_type="terminal_result",
            stage="preflight", new_state="FAILED", remote_outcome="not_started",
            resource_state="reconciled",
        )
        self.assertEqual(RecoveryBootstrap(self.journal, self.coordinator).initialize(), ())
        lease = self.coordinator.acquire(uuid4(), [BranchResource("repo:source", "main")])
        self.coordinator.release(lease, OperationStatus.SUCCESS)

    def test_overlapping_unresolved_resource_claims_enter_global_safe_mode(self):
        self.make_unresolved()
        second = uuid4()
        self.journal.create_operation(
            second, operation_kind="copy", plan_fingerprint="sha256:overlap",
            app_instance_id="test-process",
            resources=[{"repository_key": "repo:source", "branch_name": "main"}],
        )
        self.journal.append_event(
            second, idempotency_key="lease", event_type="lease_acquired", stage="lease",
            new_state="LEASED", remote_outcome="not_started", resource_state="locked",
        )
        with self.assertRaises(RecoveryStartupError):
            RecoveryBootstrap(self.journal, self.coordinator).initialize()
        self.assertTrue(self.coordinator.snapshot()["safe_mode"])
        self.assertEqual(self.coordinator.snapshot()["quarantined_resources"], ())

    def test_corrupt_journal_enters_global_safe_mode(self):
        self.path.write_bytes(b"corrupt journal bytes")
        bootstrap = RecoveryBootstrap(self.journal, self.coordinator)
        with self.assertRaises(RecoveryStartupError):
            bootstrap.initialize()
        self.assertTrue(self.coordinator.snapshot()["safe_mode"])
        with self.assertRaises(CoordinatorSafeMode):
            self.coordinator.acquire(uuid4(), [BranchResource("unrelated:repo", "main")])

    def test_corrupt_database_on_open_enters_safe_mode_immediately(self):
        broken_path = Path(self.temp.name) / "broken.sqlite3"
        broken_path.write_bytes(b"not sqlite")
        coordinator = ConcurrencyCoordinator()
        with self.assertRaises(RecoveryStartupError):
            RecoveryBootstrap.from_path(broken_path, coordinator)
        self.assertTrue(coordinator.snapshot()["safe_mode"])
        with self.assertRaises(CoordinatorSafeMode):
            coordinator.acquire(uuid4(), [BranchResource("any:repo", "main")])

    def test_invalid_resource_metadata_enters_safe_mode_before_any_quarantine(self):
        operation_id = self.make_unresolved()
        with self.journal._transaction() as tx:
            tx.execute(
                "UPDATE operation_resources SET branch_name='bad branch' WHERE operation_id=?",
                (str(operation_id),),
            )
        with self.assertRaises(RecoveryStartupError):
            RecoveryBootstrap(self.journal, self.coordinator).initialize()
        self.assertTrue(self.coordinator.snapshot()["safe_mode"])
        self.assertEqual(self.coordinator.snapshot()["quarantined_resources"], ())

    def _hard_crash_child(self, crash_stage):
        operation_id = uuid4()
        prototype_root = Path(__file__).resolve().parents[1]
        script = r'''
import os, sys
from uuid import UUID
from engine_v9.recovery_journal import SQLiteRecoveryJournal
path, op, stage = sys.argv[1], UUID(sys.argv[2]), sys.argv[3]
journal = SQLiteRecoveryJournal(path)
journal.create_operation(
    op, operation_kind="move", plan_fingerprint="sha256:child",
    app_instance_id="child-process",
    resources=[
        {"repository_key": "repo:source", "branch_name": "main", "resource_role": "source"},
        {"repository_key": "repo:destination", "branch_name": "main", "resource_role": "destination"},
    ],
)
journal.append_event(
    op, idempotency_key="lease", event_type="lease_acquired", stage="lease",
    new_state="LEASED", remote_outcome="not_started", resource_state="locked",
)
if stage in ("after_barrier", "after_mock_mutation"):
    journal.append_event(
        op, idempotency_key="barrier:copy", event_type="mutation_boundary", stage="copy",
        new_state="MUTATION_STARTED", remote_outcome="unknown", resource_state="quarantined",
    )
if stage == "after_mock_mutation":
    with open(path + ".effect", "w", encoding="utf-8") as marker:
        marker.write("mock mutation committed")
os._exit(77)
'''
        completed = subprocess.run(
            [sys.executable, "-c", script, str(self.path), str(operation_id), crash_stage],
            cwd=str(prototype_root), capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(completed.returncode, 77, completed.stderr)
        # Reopen after a true child-process hard exit; no Python cleanup/finalizers ran.
        reopened = SQLiteRecoveryJournal(self.path)
        coordinator = ConcurrencyCoordinator()
        restored = RecoveryBootstrap(reopened, coordinator).initialize()
        self.assertEqual(restored, (operation_id,))
        self.assertEqual(len(coordinator.snapshot()["quarantined_resources"]), 2)
        with self.assertRaises(CoordinatorBusy):
            coordinator.acquire(uuid4(), [BranchResource("repo:source", "main")])

    def test_child_process_hard_crash_after_lease_is_recovered(self):
        self._hard_crash_child("after_lease")

    def test_child_process_hard_crash_after_mock_mutation_is_quarantined(self):
        self._hard_crash_child("after_mock_mutation")
        self.assertEqual(Path(str(self.path) + ".effect").read_text(encoding="utf-8"),
                         "mock mutation committed")

    def test_child_process_hard_crash_after_mutation_barrier_is_recovered(self):
        self._hard_crash_child("after_barrier")


    def test_multiple_unresolved_operations_restore_all_distinct_resources(self):
        first_id = self.make_unresolved("MUTATION_STARTED")
        second_id = uuid4()
        self.journal.create_operation(
            second_id, operation_kind="copy", plan_fingerprint="sha256:second-unresolved",
            app_instance_id="another-prior-process",
            resources=[
                {"repository_key": "repo:other-source", "branch_name": "develop"},
                {"repository_key": "repo:other-destination", "branch_name": "release"},
            ],
        )
        self.journal.append_event(
            second_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED", remote_outcome="not_started",
            resource_state="locked",
        )

        restored = RecoveryBootstrap(self.journal, self.coordinator).initialize()
        self.assertEqual(set(restored), {first_id, second_id})
        snapshot = self.coordinator.snapshot()
        self.assertFalse(snapshot["safe_mode"])
        self.assertEqual(len(snapshot["quarantined_resources"]), 4)
        for repository_key, branch_name in (
            ("repo:source", "main"),
            ("repo:destination", "main"),
            ("repo:other-source", "develop"),
            ("repo:other-destination", "release"),
        ):
            with self.assertRaises(CoordinatorBusy):
                self.coordinator.acquire(
                    uuid4(), [BranchResource(repository_key, branch_name)]
                )



if __name__ == "__main__":
    unittest.main()
