import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from engine_v9.contracts import OperationStatus, RepositoryIdentity
from engine_v9.concurrency import (
    BranchResource, ConcurrencyCoordinator, CoordinatorBusy, CoordinatorClosing,
    CoordinatorTimeout, CoordinatorSnapshotLimitExceeded, LeaseOwnershipError, ReconciliationError,
)
from engine_v9.jobs import JobLifecycle, JobState
from engine_v9.identity import CanonicalRepositoryIdentityResolver


class ConcurrencyCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.coordinator = ConcurrencyCoordinator(max_active=4)
        self.resolver = CanonicalRepositoryIdentityResolver()
        self.a = BranchResource.from_identity(RepositoryIdentity("Alice", "RepoA", 101), "main", self.resolver)
        self.b = BranchResource.from_identity(RepositoryIdentity("Bob", "RepoB", 202), "main", self.resolver)
        self.other = BranchResource.from_identity(RepositoryIdentity("Alice", "RepoA", 101), "dev", self.resolver)

    def test_snapshot_rejects_oversized_active_resource_set_before_copy(self):
        lease = self.coordinator.acquire(uuid4(), [self.a, self.b])
        with patch("engine_v9.concurrency.MAX_SNAPSHOT_LOCKED_RESOURCES", 1):
            with self.assertRaises(CoordinatorSnapshotLimitExceeded):
                self.coordinator.snapshot()
        self.coordinator.release(lease, OperationStatus.SUCCESS)

    def test_snapshot_rejects_oversized_quarantine_before_copy(self):
        self.coordinator.restore_quarantine(uuid4(), [self.a, self.b], "test recovery")
        with patch("engine_v9.concurrency.MAX_SNAPSHOT_QUARANTINED_RESOURCES", 1):
            with self.assertRaises(CoordinatorSnapshotLimitExceeded):
                self.coordinator.snapshot()

    def test_snapshot_rejects_oversized_diagnostic_history(self):
        with self.coordinator._cv:
            self.coordinator._diagnostics.extend(["diagnostic"] * 2)
        with patch("engine_v9.concurrency.MAX_SNAPSHOT_DIAGNOSTIC_MESSAGES", 1):
            with self.assertRaises(CoordinatorSnapshotLimitExceeded):
                self.coordinator.snapshot()

    def test_diagnostics_snapshot_bounds_active_and_quarantine_before_copy(self):
        lease = self.coordinator.acquire(uuid4(), [self.a, self.b])
        with patch("engine_v9.concurrency.MAX_SNAPSHOT_LOCKED_RESOURCES", 1):
            with self.assertRaises(CoordinatorSnapshotLimitExceeded):
                self.coordinator.snapshot_for_diagnostics()
        self.coordinator.release(lease, OperationStatus.SUCCESS)

        self.coordinator.restore_quarantine(uuid4(), [self.a, self.b], "test recovery")
        with patch("engine_v9.concurrency.MAX_SNAPSHOT_QUARANTINED_RESOURCES", 1):
            with self.assertRaises(CoordinatorSnapshotLimitExceeded):
                self.coordinator.snapshot_for_diagnostics()

    def test_same_resource_is_exclusive(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(lease, OperationStatus.SUCCESS)
        second = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(second, OperationStatus.SUCCESS)

    def test_different_branches_can_run_in_parallel(self):
        first = self.coordinator.acquire(uuid4(), [self.a])
        second = self.coordinator.acquire(uuid4(), [self.other])
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 2)
        self.coordinator.release(first, OperationStatus.SUCCESS)
        self.coordinator.release(second, OperationStatus.SUCCESS)

    def test_reverse_transfers_request_same_sorted_resource_set(self):
        first = self.coordinator.acquire(uuid4(), [self.a, self.b])
        self.assertEqual(first.resources, tuple(sorted((self.a, self.b))))
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.b, self.a])
        self.coordinator.release(first, OperationStatus.SUCCESS)
        reverse = self.coordinator.acquire(uuid4(), [self.b, self.a])
        self.assertEqual(reverse.resources, first.resources)
        self.coordinator.release(reverse, OperationStatus.SUCCESS)

    def test_multi_resource_acquisition_is_atomic_when_one_is_busy(self):
        held = self.coordinator.acquire(uuid4(), [self.b])
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a, self.b])
        # The free first resource was not partially acquired.
        free = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(free, OperationStatus.SUCCESS)
        self.coordinator.release(held, OperationStatus.SUCCESS)

    def test_fifo_waiter_gets_lock_after_current_owner(self):
        held = self.coordinator.acquire(uuid4(), [self.a])
        entered = threading.Event()
        result = []
        def waiter():
            lease = self.coordinator.acquire(uuid4(), [self.a], wait_timeout=2)
            result.append(lease)
            entered.set()
        thread = threading.Thread(target=waiter)
        thread.start()
        deadline = time.monotonic() + 1
        while not self.coordinator.snapshot()["queued_operations"] and time.monotonic() < deadline:
            time.sleep(0.005)
        self.coordinator.release(held, OperationStatus.SUCCESS)
        self.assertTrue(entered.wait(1))
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.coordinator.release(result[0], OperationStatus.SUCCESS)

    def test_wait_timeout_does_not_leave_queue_entry_or_partial_lock(self):
        held = self.coordinator.acquire(uuid4(), [self.b])
        with self.assertRaises(CoordinatorTimeout):
            self.coordinator.acquire(uuid4(), [self.a, self.b], wait_timeout=0.02)
        self.assertEqual(self.coordinator.snapshot()["queued_operations"], ())
        free = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(free, OperationStatus.SUCCESS)
        self.coordinator.release(held, OperationStatus.SUCCESS)

    def test_wrong_owner_cannot_release(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        forged = type(lease)(lease.operation_id, "wrong-token", lease.resources,
                             lease.acquired_at, lease.lease_id)
        with self.assertRaises(LeaseOwnershipError):
            self.coordinator.release(forged, OperationStatus.SUCCESS)
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(lease, OperationStatus.SUCCESS)

    def test_uncertain_quarantines_all_resources_until_each_is_reconciled(self):
        lease = self.coordinator.acquire(uuid4(), [self.a, self.b])
        self.coordinator.release(lease, OperationStatus.UNCERTAIN, last_stage="delete")
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.reconcile(self.a, "remote HEAD and paths checked", "safe")
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.b])
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a, self.b])
        self.coordinator.reconcile(self.b, "destination and source checked", "safe")
        retry = self.coordinator.acquire(uuid4(), [self.a, self.b])
        self.coordinator.release(retry, OperationStatus.SUCCESS)

    def test_reconciliation_requires_evidence_and_valid_decision(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.quarantine(lease, "uncertain copy")
        with self.assertRaises(ReconciliationError):
            self.coordinator.reconcile(self.a, "", "safe")
        with self.assertRaises(ReconciliationError):
            self.coordinator.reconcile(self.a, "checked", "guess")
        self.coordinator.reconcile(self.a, "still unknown", "keep_quarantined")
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.reconcile(self.a, "verified no mutation", "safe")

    def test_cancel_before_mutation_releases_lease(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        job = JobLifecycle(lease.operation_id)
        job.start()
        self.assertTrue(self.coordinator.request_cancel(lease, job))
        self.assertEqual(job.state, JobState.CANCELLED)
        next_lease = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(next_lease, OperationStatus.SUCCESS)

    def test_cancel_after_mutation_does_not_release_lease(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        job = JobLifecycle(lease.operation_id)
        job.start()
        job.mark_mutation_started()
        self.assertFalse(self.coordinator.request_cancel(lease, job))
        self.assertEqual(job.state, JobState.CANCELLING)
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        job.finish(JobState.UNCERTAIN)
        self.coordinator.release(lease, OperationStatus.UNCERTAIN)
        self.coordinator.reconcile(self.a, "manual reconciliation", "safe")

    def test_exception_cleanup_can_release_only_when_no_mutation_started(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        try:
            raise ValueError("preflight failed before mutation")
        except ValueError:
            self.coordinator.release(lease, OperationStatus.FAILED)
        next_lease = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(next_lease, OperationStatus.SUCCESS)

    def test_partial_with_unknown_remote_state_is_quarantined(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.release(lease, OperationStatus.PARTIAL,
                                 remote_state_known=False, last_stage="copy")
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.reconcile(self.a, "remote copy reconciled", "safe")

    def test_shutdown_rejects_new_work_and_cancels_waiters(self):
        held = self.coordinator.acquire(uuid4(), [self.a])
        queued_id = uuid4()
        outcome = []
        def waiter():
            try:
                self.coordinator.acquire(queued_id, [self.a], wait_timeout=2)
            except Exception as exc:
                outcome.append(type(exc))
        thread = threading.Thread(target=waiter)
        thread.start()
        deadline = time.monotonic() + 1
        while queued_id not in self.coordinator.snapshot()["queued_operations"] and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(self.coordinator.begin_shutdown(), (queued_id,))
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, [CoordinatorClosing])
        with self.assertRaises(CoordinatorClosing):
            self.coordinator.acquire(uuid4(), [self.other])
        # Existing owner is not silently released.
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 1)
        self.coordinator.release(held, OperationStatus.SUCCESS)

    def test_shutdown_deadline_records_and_quarantines_unresolved_work(self):
        lease = self.coordinator.acquire(uuid4(), [self.a, self.b])
        self.coordinator.begin_shutdown()
        records = self.coordinator.quarantine_unresolved_on_shutdown("waiting for remote response")
        self.assertEqual(len(records), 1)
        snapshot = self.coordinator.snapshot()
        self.assertEqual(len(snapshot["recovery_records"]), 1)
        self.assertEqual(len(snapshot["quarantined_resources"]), 2)
        with self.assertRaises(CoordinatorClosing):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.reconcile(self.a, "source verified", "safe")
        self.coordinator.reconcile(self.b, "destination verified", "safe")
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)


    def test_failed_or_cancelled_cannot_release_after_mutation_boundary(self):
        for status in (OperationStatus.FAILED, OperationStatus.CANCELLED):
            coordinator = ConcurrencyCoordinator()
            lease = coordinator.acquire(uuid4(), [self.a])
            coordinator.mark_mutation_started(lease)
            with self.assertRaises(Exception):
                coordinator.release(lease, status)
            with self.assertRaises(CoordinatorBusy):
                coordinator.acquire(uuid4(), [self.a])
            coordinator.release(lease, OperationStatus.UNCERTAIN)
            coordinator.reconcile(self.a, "remote state checked", "safe")

    def test_duplicate_operation_id_cannot_enter_wait_queue(self):
        held = self.coordinator.acquire(uuid4(), [self.a])
        operation_id = uuid4()
        outcome = []
        def waiter():
            try:
                self.coordinator.acquire(operation_id, [self.a], wait_timeout=1)
            except Exception as exc:
                outcome.append(exc)
        thread = threading.Thread(target=waiter)
        thread.start()
        deadline = time.monotonic() + 1
        while operation_id not in self.coordinator.snapshot()["queued_operations"] and time.monotonic() < deadline:
            time.sleep(0.005)
        with self.assertRaises(Exception):
            self.coordinator.acquire(operation_id, [self.other])
        self.coordinator.begin_shutdown()
        thread.join(1)
        self.coordinator.release(held, OperationStatus.SUCCESS)

    def test_exception_after_mutation_must_quarantine_not_release(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.mark_mutation_started(lease)
        try:
            raise RuntimeError("transport response lost after mutation")
        except RuntimeError:
            self.coordinator.release(lease, OperationStatus.UNCERTAIN, last_stage="copy")
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), [self.a])
        self.coordinator.reconcile(self.a, "remote tree and commit checked", "safe")


    def test_cancel_callback_runs_without_holding_coordinator_mutex(self):
        lease = self.coordinator.acquire(uuid4(), [self.a])
        entered = threading.Event()
        finish = threading.Event()
        class SlowJob:
            def request_cancel(self):
                entered.set()
                finish.wait(1)
                return True
        cancel_thread = threading.Thread(
            target=lambda: self.coordinator.request_cancel(lease, SlowJob()))
        cancel_thread.start()
        self.assertTrue(entered.wait(1))
        # Acquiring an unrelated branch must not wait for the job callback.
        unrelated = self.coordinator.acquire(uuid4(), [self.other])
        self.coordinator.release(unrelated, OperationStatus.SUCCESS)
        finish.set()
        cancel_thread.join(1)
        self.assertFalse(cancel_thread.is_alive())

    def test_max_active_bounds_concurrency(self):
        limited = ConcurrencyCoordinator(max_active=1)
        one = limited.acquire(uuid4(), [self.a])
        with self.assertRaises(CoordinatorBusy):
            limited.acquire(uuid4(), [self.other])
        limited.release(one, OperationStatus.SUCCESS)


if __name__ == "__main__":
    unittest.main()
