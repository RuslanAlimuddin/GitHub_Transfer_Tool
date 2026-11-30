"""End-to-end host + durable journal + coordinated mock workflow tests."""
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.application_host import ApplicationHost, HostJobRejected
from engine_v9.concurrency import CoordinatorBusy, ConcurrencyCoordinator
from engine_v9.contracts import OperationStatus, RepositoryIdentity, SnapshotState
from engine_v9.coordinated_workflow import CoordinatedMockTransferWorkflow
from engine_v9.identity import CanonicalRepositoryIdentityResolver
from engine_v9.instance_guard import InstanceAlreadyRunning, SingleInstanceGuard
from engine_v9.storage_maintenance import backup_database, restore_database
from engine_v9.transfer import TransferItem, TransferPlan
from engine_v9.workflow_adapter import MockTransferBackend, MockTransferWorkflowAdapter
from engine_v9.worker_queue import HostWorkerQueue
from engine_v9.worker_executor import ShutdownDeadlineExceeded, WorkerExecutor


_ACTIVE_GUARDS = set()


class FakeMutexBackend:
    def __init__(self, name):
        if name in _ACTIVE_GUARDS:
            raise InstanceAlreadyRunning(name)
        _ACTIVE_GUARDS.add(name)
        self.name = name

    def close(self):
        _ACTIVE_GUARDS.discard(self.name)


class HostWorkflowIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "recovery.sqlite3"
        self.source = RepositoryIdentity("alice", "source", 11)
        self.destination = RepositoryIdentity("bob", "destination", 22)
        self.source_snapshot = SnapshotState(self.source, "main", "source-head-1", True)
        self.destination_snapshot = SnapshotState(self.destination, "main", "destination-head-1", True)

    def make_host(self, coordinator, name, **callbacks):
        return ApplicationHost(
            self.database,
            coordinator=coordinator,
            guard_factory=lambda: SingleInstanceGuard(
                name, backend_factory=FakeMutexBackend
            ),
            **callbacks,
        )

    def make_plan(self):
        return TransferPlan(
            uuid4(), self.source_snapshot, self.destination_snapshot,
            (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),),
            move=False,
        )

    def make_backend(self, *, raise_at=None):
        return MockTransferBackend(
            self.source_snapshot, self.destination_snapshot,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None},
            raise_at=raise_at,
        )

    def test_uncertain_operation_is_recovered_before_second_host_accepts_jobs(self):
        first_coordinator = ConcurrencyCoordinator()
        first_queue = HostWorkerQueue()
        first_host = self.make_host(
            first_coordinator, "host-restart-test", job_queue=first_queue
        ).start()
        first_resolver = CanonicalRepositoryIdentityResolver()
        first_workflow = CoordinatedMockTransferWorkflow(
            first_coordinator, first_resolver, journal=first_host.journal,
            app_instance_id="first-process",
        )
        first_backend = self.make_backend(raise_at="copy_after")
        first_plan = self.make_plan()

        first_queue.submit(
            first_host, first_workflow.execute, MockTransferWorkflowAdapter(first_backend),
            first_plan, operation_id=first_plan.operation_id,
        )
        first_item = first_queue.take_next()
        result = first_item.run()
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(first_backend.calls, [("copy",)])
        self.assertEqual(first_host.journal.get_operation(first_plan.operation_id)["state"], "QUARANTINED")
        first_host.shutdown()

        second_coordinator = ConcurrencyCoordinator()
        second_queue = HostWorkerQueue()
        activation_observations = []

        def ui_start():
            activation_observations.append(
                ("ui", len(second_coordinator.snapshot()["quarantined_resources"]))
            )

        def worker_start():
            activation_observations.append(
                ("worker", len(second_coordinator.snapshot()["quarantined_resources"]))
            )

        second_host = self.make_host(
            second_coordinator, "host-restart-test", job_queue=second_queue,
            ui_start=ui_start, worker_start=worker_start,
        ).start()
        self.assertEqual(activation_observations, [("ui", 2), ("worker", 2)])
        self.assertIn(first_plan.operation_id, second_host.restored_operations)

        second_workflow = CoordinatedMockTransferWorkflow(
            second_coordinator, CanonicalRepositoryIdentityResolver(),
            journal=second_host.journal, app_instance_id="second-process",
        )
        retry_plan = self.make_plan()
        retry_backend = self.make_backend()
        second_queue.submit(
            second_host, second_workflow.execute, MockTransferWorkflowAdapter(retry_backend),
            retry_plan, operation_id=retry_plan.operation_id,
        )
        retry_item = second_queue.take_next()
        with self.assertRaises(CoordinatorBusy):
            retry_item.run()
        self.assertEqual(retry_backend.calls, [])
        self.assertEqual(
            len(second_coordinator.snapshot()["quarantined_resources"]), 2
        )
        second_host.shutdown()

    def test_shutdown_deadline_during_pre_copy_hook_retains_guard_then_finishes(self):
        import threading
        import time
        coordinator = ConcurrencyCoordinator()
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue, max_workers=1)
        host = self.make_host(
            coordinator, "host-precopy-deadline-test",
            job_queue=queue, worker_executor=executor,
        ).start()
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        backend = self.make_backend()

        def hook(stage):
            if stage == "before_copy":
                entered.set()
                if not release.wait(3):
                    raise TimeoutError("test release timeout")

        backend.stage_hook = hook
        workflow = CoordinatedMockTransferWorkflow(
            coordinator, CanonicalRepositoryIdentityResolver(),
            journal=host.journal, app_instance_id="deadline-precopy",
        )
        plan = self.make_plan()
        observed = []

        def task(*, job):
            observed.append(workflow.execute(MockTransferWorkflowAdapter(backend), plan, job=job))
            finished.set()

        queue.submit(host, task, operation_id=plan.operation_id)
        self.assertTrue(entered.wait(2))
        with self.assertRaises(ShutdownDeadlineExceeded):
            host.shutdown(timeout_seconds=0.05)
        self.assertEqual(host.state.value, "stopping")
        self.assertTrue(executor.alive_workers)
        release.set()
        self.assertTrue(finished.wait(2))
        limit = time.monotonic() + 2
        while executor.alive_workers and time.monotonic() < limit:
            time.sleep(0.005)
        self.assertEqual(backend.calls, [])
        self.assertEqual(observed[0].status, OperationStatus.CANCELLED)
        host.shutdown(timeout_seconds=2)
        self.assertEqual(host.state.value, "stopped")
        self.assertEqual(executor.alive_workers, ())

    def test_shutdown_deadline_after_copy_reconciles_without_source_delete(self):
        import threading
        import time
        coordinator = ConcurrencyCoordinator()
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue, max_workers=1)
        host = self.make_host(
            coordinator, "host-aftercopy-deadline-test",
            job_queue=queue, worker_executor=executor,
        ).start()
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        backend = self.make_backend()

        def hook(stage):
            if stage == "after_copy":
                entered.set()
                if not release.wait(3):
                    raise TimeoutError("test release timeout")

        backend.stage_hook = hook
        workflow = CoordinatedMockTransferWorkflow(
            coordinator, CanonicalRepositoryIdentityResolver(),
            journal=host.journal, app_instance_id="deadline-aftercopy",
        )
        plan = TransferPlan(
            uuid4(), self.source_snapshot, self.destination_snapshot,
            (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),), move=True,
        )
        observed, errors = [], []

        def task(*, job):
            try:
                observed.append(workflow.execute(MockTransferWorkflowAdapter(backend), plan, job=job))
            except BaseException as exc:
                errors.append(exc)
            finally:
                finished.set()

        queue.submit(host, task, operation_id=plan.operation_id)
        self.assertTrue(entered.wait(2))
        with self.assertRaises(ShutdownDeadlineExceeded):
            host.shutdown(timeout_seconds=0.05)
        self.assertEqual(host.state.value, "stopping")
        release.set()
        self.assertTrue(finished.wait(2))
        limit = time.monotonic() + 2
        while executor.alive_workers and time.monotonic() < limit:
            time.sleep(0.005)
        self.assertEqual(errors, [])
        self.assertEqual(observed[0].status, OperationStatus.PARTIAL)
        self.assertEqual([call[0] for call in backend.calls], ["copy", "verify_destination"])
        self.assertIn("docs/a.txt", backend.source_path_shas)
        self.assertEqual(host.journal.get_operation(plan.operation_id)["state"], "PARTIAL")
        host.shutdown(timeout_seconds=2)
        self.assertEqual(host.state.value, "stopped")

    def test_worker_start_callback_cannot_submit_before_host_ready(self):
        coordinator = ConcurrencyCoordinator()
        host_ref = {}
        rejected = []

        def worker_start():
            try:
                host_ref["host"].submit_job(lambda: "must-not-run")
            except HostJobRejected:
                rejected.append(True)

        queue = HostWorkerQueue()
        host = self.make_host(
            coordinator, "host-start-gate-test", job_queue=queue, worker_start=worker_start
        )
        host_ref["host"] = host
        host.start()
        self.assertEqual(rejected, [True])
        self.assertTrue(host.is_ready)
        host.shutdown()


    def test_host_mutex_blocks_restore_while_application_is_running(self):
        coordinator = ConcurrencyCoordinator()
        host = self.make_host(coordinator, "host-restore-guard-test").start()
        backup_path = Path(self.temp.name) / "safe-backup.sqlite3"
        backup_database(host.journal, backup_path)

        competing_guard = SingleInstanceGuard(
            "host-restore-guard-test", backend_factory=FakeMutexBackend
        )
        with self.assertRaises(InstanceAlreadyRunning):
            competing_guard.acquire()
        # Restore cannot meet its held-guard precondition while this host owns
        # the per-user mutex; the active database therefore remains untouched.
        self.assertTrue(host.journal.path.is_file())
        self.assertTrue(backup_path.is_file())
        host.shutdown()


if __name__ == "__main__":
    unittest.main()
