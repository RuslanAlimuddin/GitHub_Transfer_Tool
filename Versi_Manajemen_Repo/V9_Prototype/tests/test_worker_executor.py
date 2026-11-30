"""Threaded WorkerExecutor and shutdown deadline tests; mock-only."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.application_host import ApplicationHost, HostState
from engine_v9.concurrency import ConcurrencyCoordinator
from engine_v9.instance_guard import InstanceAlreadyRunning, SingleInstanceGuard
from engine_v9.jobs import JobState
from engine_v9.worker_executor import ShutdownDeadlineExceeded, WorkerExecutor
from engine_v9.worker_queue import HostWorkerQueue


_ACTIVE = set()


class FakeMutex:
    def __init__(self, name):
        if name in _ACTIVE:
            raise InstanceAlreadyRunning(name)
        _ACTIVE.add(name)
        self.name = name

    def close(self):
        _ACTIVE.discard(self.name)


class WorkerExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "executor.sqlite3"

    def make_host(self, name, queue, executor, **kwargs):
        return ApplicationHost(
            self.path,
            coordinator=ConcurrencyCoordinator(),
            guard_factory=lambda: SingleInstanceGuard(name, backend_factory=FakeMutex),
            job_queue=queue,
            worker_executor=executor,
            **kwargs,
        )

    def test_executor_consumes_queue_and_finishes_job(self):
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue, max_workers=2)
        host = self.make_host("executor-normal", queue, executor).start()
        completed = threading.Event()
        results = []

        def task(*, job):
            job.start()
            results.append("ran")
            job.finish(JobState.SUCCEEDED)
            completed.set()

        operation_id = uuid4()
        queue.submit(host, task, operation_id=operation_id)
        self.assertTrue(completed.wait(2))
        self.assertEqual(results, ["ran"])
        self.assertEqual(queue.active_count, 0)
        host.shutdown(timeout_seconds=2)
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertEqual(executor.alive_workers, ())

    def test_deadline_timeout_keeps_instance_guard_until_worker_exits(self):
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue, max_workers=1, idle_poll_seconds=0.005)
        host = self.make_host("executor-deadline", queue, executor).start()
        entered = threading.Event()
        release = threading.Event()
        operation_id = uuid4()

        def blocked_after_mutation(*, job):
            job.start()
            job.mark_mutation_started()
            entered.set()
            release.wait(3)
            job.finish(JobState.UNCERTAIN)

        queue.submit(host, blocked_after_mutation, operation_id=operation_id)
        self.assertTrue(entered.wait(2))
        with self.assertRaises(ShutdownDeadlineExceeded):
            host.shutdown(timeout_seconds=0.05)

        self.assertEqual(host.state, HostState.STOPPING)
        self.assertEqual(host.coordinator.snapshot()["closing"], True)
        self.assertEqual(executor.alive_workers, ("V9Worker-1",))
        self.assertEqual(queue.active_count, 1)
        # A second process cannot open/recover this journal while the timed-out
        # worker may still be completing a mutation or durable journal event.
        second_queue = HostWorkerQueue()
        second_executor = WorkerExecutor(second_queue)
        second = self.make_host("executor-deadline", second_queue, second_executor)
        with self.assertRaises(Exception):
            second.start()

        release.set()
        deadline = time.monotonic() + 2
        while executor.alive_workers and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(executor.alive_workers, ())
        host.shutdown(timeout_seconds=2)
        self.assertEqual(host.state, HostState.STOPPED)

    def test_shutdown_cancels_pending_and_does_not_execute_them(self):
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue)
        host = self.make_host("executor-pending", queue, executor).start()
        calls = []

        def task(*, job):
            calls.append("unexpected")
            job.start()
            job.finish(JobState.SUCCEEDED)

        job_id = uuid4()
        queue.submit(host, task, operation_id=job_id)
        # Pause executor consumption by stopping it only after admission closes
        # is intentionally not needed: queue.close is tested via host shutdown.
        host.shutdown(timeout_seconds=2)
        self.assertEqual(calls, [])
        self.assertEqual(queue.pending_count, 0)
        self.assertEqual(queue.active_count, 0)


if __name__ == "__main__":
    unittest.main()
