import threading
import unittest
from uuid import uuid4

from engine_v9.concurrency import (
    BranchResource, ConcurrencyCoordinator, CoordinatorBusy,
)
from engine_v9.contracts import OperationStatus, RepositoryIdentity, SnapshotState
from engine_v9.coordinated_workflow import CoordinatedMockTransferWorkflow
from engine_v9.identity import CanonicalRepositoryIdentityResolver
from engine_v9.jobs import JobLifecycle
from engine_v9.transfer import SourceDeleteOutcome, TransferItem, TransferPlan
from engine_v9.workflow_adapter import MockTransferBackend, MockTransferWorkflowAdapter


class CoordinatedMockWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.resolver = CanonicalRepositoryIdentityResolver()
        self.coordinator = ConcurrencyCoordinator(max_active=3)
        self.orchestrator = CoordinatedMockTransferWorkflow(self.coordinator, self.resolver)
        self.src = RepositoryIdentity("alice", "source", 11)
        self.dst = RepositoryIdentity("bob", "destination", 22)
        self.src_snap = SnapshotState(self.src, "main", "src-head-1", True)
        self.dst_snap = SnapshotState(self.dst, "main", "dst-head-1", True)
        self.items = (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),)
        self.plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, self.items, move=True)

    def backend(self, **kwargs):
        values = dict(
            source_snapshot=self.src_snap,
            destination_snapshot=self.dst_snap,
            source_path_shas={"docs/a.txt": "blob-A"},
            destination_path_shas={"archive/a.txt": None},
        )
        values.update(kwargs)
        return MockTransferBackend(**values)

    def resources(self):
        return (
            BranchResource.from_identity(self.src, "main", self.resolver),
            BranchResource.from_identity(self.dst, "main", self.resolver),
        )

    def test_successful_move_releases_both_branch_locks(self):
        backend = self.backend()
        result = self.orchestrator.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)
        self.assertEqual(self.coordinator.snapshot()["quarantined_resources"], ())
        self.assertNotIn("docs/a.txt", backend.source_path_shas)

    def test_uncertain_copy_quarantines_both_resources(self):
        backend = self.backend(raise_at="copy_after")
        result = self.orchestrator.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(set(self.coordinator.snapshot()["quarantined_resources"]), set(self.resources()))
        with self.assertRaises(CoordinatorBusy):
            self.coordinator.acquire(uuid4(), self.resources())

    def test_partial_with_known_delete_failure_releases_locks(self):
        backend = self.backend(delete_outcome=SourceDeleteOutcome.FAILED)
        result = self.orchestrator.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)
        self.assertEqual(self.coordinator.snapshot()["quarantined_resources"], ())

    def test_failed_result_after_mutation_boundary_is_quarantined(self):
        backend = self.backend(copy_commit_sha=None)
        result = self.orchestrator.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(result.status, OperationStatus.FAILED)
        self.assertEqual(set(self.coordinator.snapshot()["quarantined_resources"]), set(self.resources()))

    def test_preflight_exception_releases_unmutated_lease(self):
        backend = self.backend(destination_path_shas={"archive/a.txt": "occupied"})
        with self.assertRaisesRegex(ValueError, "sudah ada"):
            self.orchestrator.execute(
                MockTransferWorkflowAdapter(backend), self.plan,
            )
        # Preflight failure has no mock backend calls and no lease leak.
        self.assertEqual(backend.calls, [])
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)

    def test_safe_cancel_before_copy_releases_locks(self):
        backend = self.backend(cancel_at="before_copy")
        result = self.orchestrator.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(result.status, OperationStatus.CANCELLED)
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)
        self.assertEqual(backend.calls, [])

    def test_existing_source_lock_blocks_before_backend_is_called(self):
        source_resource = self.resources()[0]
        held = self.coordinator.acquire(uuid4(), [source_resource])
        backend = self.backend()
        with self.assertRaises(CoordinatorBusy):
            self.orchestrator.execute(MockTransferWorkflowAdapter(backend), self.plan)
        self.assertEqual(backend.calls, [])
        self.coordinator.release(held, OperationStatus.SUCCESS)

    def test_repository_id_and_name_alias_cannot_bypass_same_repo_guard(self):
        name_only = RepositoryIdentity("alice", "source")
        source = SnapshotState(self.src, "main", "src-head-1", True)
        destination = SnapshotState(name_only, "main", "dst-head-1", True)
        plan = TransferPlan(uuid4(), source, destination, self.items, move=False)
        with self.assertRaisesRegex(ValueError, "repository kanonis yang sama"):
            self.orchestrator.execute(
                MockTransferWorkflowAdapter(self.backend()), plan
            )

    def test_job_mutation_boundary_precedes_coordinator_callback(self):
        backend = self.backend()
        adapter = MockTransferWorkflowAdapter(backend)
        job = JobLifecycle(self.plan.operation_id)
        observed = []

        def coordinator_callback(stage):
            observed.append((stage, job.mutation_started))

        result = adapter.execute(
            self.plan,
            backend.source_snapshot,
            backend.destination_snapshot,
            dict(backend.source_path_shas),
            dict(backend.destination_path_shas),
            job=job,
            on_mutation_started=coordinator_callback,
        )
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(observed, [("copy", True), ("delete", True)])

    def test_cancel_racing_with_mutation_callback_cannot_release_lease(self):
        backend = self.backend()
        adapter = MockTransferWorkflowAdapter(backend)
        job = JobLifecycle(self.plan.operation_id)
        boundary_reached = threading.Event()
        continue_mutation = threading.Event()
        captured_leases = []
        results = []
        errors = []

        original_acquire = self.coordinator.acquire
        def capture_lease(*args, **kwargs):
            lease = original_acquire(*args, **kwargs)
            captured_leases.append(lease)
            return lease
        self.coordinator.acquire = capture_lease

        original_execute = adapter.execute
        def pause_at_boundary(*args, **kwargs):
            callback = kwargs["on_mutation_started"]
            def delayed_callback():
                boundary_reached.set()
                if not continue_mutation.wait(2):
                    raise TimeoutError("test boundary release timed out")
                callback()
            kwargs["on_mutation_started"] = delayed_callback
            return original_execute(*args, **kwargs)
        adapter.execute = pause_at_boundary

        def run_workflow():
            try:
                results.append(self.orchestrator.execute(adapter, self.plan, job=job))
            except Exception as exc:
                errors.append(exc)

        worker = threading.Thread(target=run_workflow)
        worker.start()
        self.assertTrue(boundary_reached.wait(2))
        self.assertEqual(len(captured_leases), 1)
        self.assertTrue(job.mutation_started)

        # Cancellation is now too late to release the lease, even though the
        # coordinator callback has not yet been invoked.
        self.assertFalse(self.coordinator.request_cancel(captured_leases[0], job))
        continue_mutation.set()
        worker.join(2)

        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results[0].status, OperationStatus.PARTIAL)
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)
        self.assertEqual(self.coordinator.snapshot()["quarantined_resources"], ())

    def test_exception_after_mutation_quarantines_all_resources(self):
        backend = self.backend()
        adapter = MockTransferWorkflowAdapter(backend)
        # Force an unexpected adapter exception after the coordinator callback.
        original = adapter.execute
        def explode(*args, **kwargs):
            kwargs["on_mutation_started"]()
            raise RuntimeError("injected post-boundary exception")
        adapter.execute = explode
        with self.assertRaisesRegex(RuntimeError, "post-boundary"):
            self.orchestrator.execute(adapter, self.plan)
        self.assertEqual(set(self.coordinator.snapshot()["quarantined_resources"]), set(self.resources()))


if __name__ == "__main__":
    unittest.main()
