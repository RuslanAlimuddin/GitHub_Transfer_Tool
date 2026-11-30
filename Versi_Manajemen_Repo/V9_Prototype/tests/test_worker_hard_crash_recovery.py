"""Hard process termination across the real V9 host/worker/mock workflow path."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import UUID, uuid4

from engine_v9.application_host import ApplicationHost
from engine_v9.concurrency import BranchResource, ConcurrencyCoordinator, CoordinatorBusy
from engine_v9.instance_guard import SingleInstanceGuard
from engine_v9.recovery_journal import SQLiteRecoveryJournal
from engine_v9.worker_executor import WorkerExecutor
from engine_v9.worker_queue import HostWorkerQueue


class PortableTestGuard:
    """No-op guard for non-Windows CI; Windows uses the real named mutex."""

    def acquire(self):
        return self

    def close(self):
        return None


_CHILD = r'''
import json
import os
import sys
import threading
from pathlib import Path
from uuid import UUID

from engine_v9.application_host import ApplicationHost
from engine_v9.contracts import RepositoryIdentity, SnapshotState
from engine_v9.coordinated_workflow import CoordinatedMockTransferWorkflow
from engine_v9.identity import CanonicalRepositoryIdentityResolver
from engine_v9.instance_guard import SingleInstanceGuard
from engine_v9.transfer import TransferItem, TransferPlan
from engine_v9.worker_executor import WorkerExecutor
from engine_v9.worker_queue import HostWorkerQueue
from engine_v9.workflow_adapter import MockTransferBackend, MockTransferWorkflowAdapter

database, marker_path, crash_stage, operation_text = sys.argv[1:5]
operation_id = UUID(operation_text)

class PortableTestGuard:
    def acquire(self):
        return self
    def close(self):
        return None

queue = HostWorkerQueue()
executor = WorkerExecutor(queue, max_workers=1)
host = ApplicationHost(
    database,
    guard_factory=(SingleInstanceGuard if os.name == "nt" else PortableTestGuard),
    job_queue=queue,
    worker_executor=executor,
)
host.start()

source = RepositoryIdentity("alice", "source", 11)
destination = RepositoryIdentity("bob", "destination", 22)
source_snapshot = SnapshotState(source, "main", "source-head-1", True)
destination_snapshot = SnapshotState(destination, "main", "destination-head-1", True)
plan = TransferPlan(
    operation_id,
    source_snapshot,
    destination_snapshot,
    (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),),
    move=True,
)
backend = MockTransferBackend(
    source_snapshot,
    destination_snapshot,
    {"docs/a.txt": "blob-A"},
    {"archive/a.txt": None},
)
workflow = CoordinatedMockTransferWorkflow(
    host.coordinator,
    CanonicalRepositoryIdentityResolver(),
    journal=host.journal,
    app_instance_id="hard-crash-child",
)

def crash_hook(stage):
    if stage != crash_stage:
        return
    # Capture the exact in-memory mock state at the crash boundary. This marker
    # is test evidence only; it is not treated as durable remote-state evidence.
    payload = {
        "stage": stage,
        "source_paths": dict(backend.source_path_shas),
        "destination_paths": dict(backend.destination_path_shas),
    }
    with open(marker_path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os._exit(77)

backend.stage_hook = crash_hook
finished = threading.Event()

def task(*, job):
    workflow.execute(MockTransferWorkflowAdapter(backend), plan, job=job)
    finished.set()

queue.submit(host, task, operation_id=operation_id)
if not finished.wait(10):
    os._exit(88)
# Reaching here means the requested hook did not fire.
os._exit(89)
'''


class WorkerHardCrashRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / "recovery.sqlite3"

    def _run_crashed_worker(self, stage):
        operation_id = uuid4()
        marker = self.root / (stage + ".json")
        prototype_root = Path(__file__).resolve().parents[1]
        completed = subprocess.run(
            [
                sys.executable, "-c", _CHILD,
                str(self.database), str(marker), stage, str(operation_id),
            ],
            cwd=str(prototype_root),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(
            completed.returncode, 77,
            "Child process tidak mati pada hook yang diminta. "
            f"stdout={completed.stdout!r}, stderr={completed.stderr!r}",
        )
        self.assertTrue(marker.is_file(), "Crash marker tidak dibuat.")
        evidence = json.loads(marker.read_text(encoding="utf-8"))
        self.assertEqual(evidence["stage"], stage)
        return operation_id, evidence

    def _restart_and_assert_quarantine(self, operation_id, expected_state, expected_stage):
        # Reopen the same durable SQLite journal after os._exit() bypassed all
        # Python finally blocks, destructors, and graceful host shutdown.
        journal = SQLiteRecoveryJournal(self.database)
        operation = journal.get_operation(operation_id)
        self.assertEqual(operation["state"], expected_state)
        self.assertEqual(operation["last_stage"], expected_stage)

        coordinator = ConcurrencyCoordinator()
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue, max_workers=1)
        startup_observations = []

        def observe_ui_start():
            startup_observations.append(
                ("ui", len(coordinator.snapshot()["quarantined_resources"]))
            )

        def observe_worker_start():
            startup_observations.append(
                ("worker", len(coordinator.snapshot()["quarantined_resources"]))
            )

        # On Windows this reacquires the same native per-user mutex that the
        # crashed child owned. Success proves the OS released it on hard exit.
        # Linux CI uses a portable no-op guard while exercising the same host
        # journal/bootstrap ordering and worker admission gate.
        host = ApplicationHost(
            self.database,
            coordinator=coordinator,
            guard_factory=(
                SingleInstanceGuard if os.name == "nt" else PortableTestGuard
            ),
            ui_start=observe_ui_start,
            worker_start=observe_worker_start,
            job_queue=queue,
            worker_executor=executor,
        ).start()
        self.addCleanup(lambda: host.shutdown(timeout_seconds=3))
        self.assertEqual(host.restored_operations, (operation_id,))
        self.assertEqual(startup_observations, [("ui", 2), ("worker", 2)])
        self.assertFalse(coordinator.snapshot()["safe_mode"])
        self.assertEqual(len(coordinator.snapshot()["quarantined_resources"]), 2)
        self.assertEqual(queue.pending_count, 0)

        for repository_key in ("id:11", "id:22"):
            with self.assertRaises(CoordinatorBusy):
                coordinator.acquire(
                    uuid4(), [BranchResource(repository_key, "main")]
                )

        # Startup recovery must not schedule or retry the old workflow. The
        # journal remains at the crash evidence state until explicit review.
        unchanged = host.journal.get_operation(operation_id)
        self.assertEqual(unchanged["state"], expected_state)
        self.assertEqual(unchanged["last_stage"], expected_stage)

    def test_hard_crash_before_copy_barrier_is_quarantined_without_mutation(self):
        operation_id, evidence = self._run_crashed_worker("preflight_completed")
        self.assertEqual(evidence["destination_paths"], {"archive/a.txt": None})
        self.assertEqual(evidence["source_paths"], {"docs/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "LEASED", "lease")

    def test_hard_crash_after_copy_barrier_before_mock_effect_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("before_copy_effect")
        self.assertEqual(evidence["destination_paths"], {"archive/a.txt": None})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "copy")

    def test_hard_crash_after_copy_mock_effect_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("after_copy_effect")
        self.assertEqual(evidence["destination_paths"], {"archive/a.txt": "blob-A"})
        self.assertEqual(evidence["source_paths"], {"docs/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "copy")

    def test_hard_crash_before_destination_verification_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("before_destination_verification")
        self.assertEqual(evidence["destination_paths"], {"archive/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "copy")

    def test_hard_crash_after_destination_verification_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("after_destination_verification")
        self.assertEqual(evidence["destination_paths"], {"archive/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "copy")

    def test_hard_crash_after_source_refresh_before_delete_barrier_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("after_source_refresh")
        self.assertEqual(evidence["source_paths"], {"docs/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "copy")

    def test_hard_crash_before_source_delete_barrier_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("before_source_delete")
        self.assertEqual(evidence["source_paths"], {"docs/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "copy")

    def test_hard_crash_after_delete_barrier_before_mock_effect_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("before_delete_effect")
        self.assertEqual(evidence["source_paths"], {"docs/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "delete")

    def test_hard_crash_after_source_delete_mock_effect_is_quarantined(self):
        operation_id, evidence = self._run_crashed_worker("after_delete_effect")
        self.assertEqual(evidence["source_paths"], {})
        self.assertEqual(evidence["destination_paths"], {"archive/a.txt": "blob-A"})
        self._restart_and_assert_quarantine(operation_id, "MUTATION_STARTED", "delete")


if __name__ == "__main__":
    unittest.main()
