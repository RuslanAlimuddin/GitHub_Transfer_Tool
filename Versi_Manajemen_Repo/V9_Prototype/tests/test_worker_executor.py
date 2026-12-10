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

    def test_reject_non_finite_shutdown_timeout(self):
        from math import inf, nan
        queue = HostWorkerQueue()
        # Deadline construction rejects values that could disable shutdown.
        from engine_v9.worker_executor import ShutdownDeadline
        with self.assertRaises(ValueError):
            ShutdownDeadline.after(inf)
        from engine_v9.worker_executor import ShutdownDeadline
        with self.assertRaises(ValueError):
            ShutdownDeadline.after(nan)

    def test_one_absolute_deadline_is_shared_by_multiple_workers(self):
        queue = HostWorkerQueue()
        executor = WorkerExecutor(queue, max_workers=2, idle_poll_seconds=0.002)
        host = self.make_host("executor-shared-deadline", queue, executor).start()
        entered = [threading.Event(), threading.Event()]
        release = threading.Event()
        operation_ids = [uuid4(), uuid4()]

        def blocked(*, job):
            index = operation_ids.index(job.job_id)
            job.start()
            job.mark_mutation_started()
            entered[index].set()
            release.wait(3)
            job.finish(JobState.UNCERTAIN)

        for operation_id in operation_ids:
            queue.submit(host, blocked, operation_id=operation_id)
        self.assertTrue(entered[0].wait(2))
        self.assertTrue(entered[1].wait(2))
        started = time.monotonic()
        with self.assertRaises(ShutdownDeadlineExceeded) as caught:
            host.shutdown(timeout_seconds=0.12)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.35)
        self.assertEqual(len(caught.exception.alive_workers), 2)
        self.assertEqual(set(caught.exception.active_jobs), {str(x) for x in operation_ids})
        self.assertEqual(host.state, HostState.STOPPING)
        release.set()
        limit = time.monotonic() + 2
        while executor.alive_workers and time.monotonic() < limit:
            time.sleep(0.005)
        host.shutdown(timeout_seconds=2)
        self.assertEqual(host.state, HostState.STOPPED)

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
        events = []
        host = self.make_host(
            "executor-deadline", queue, executor,
            worker_stop=lambda: events.append("worker_component_stop"),
            ui_stop=lambda: events.append("ui_component_stop"),
        ).start()
        checkpoint_attempts = []
        original_checkpoint = host.journal.checkpoint
        def checkpoint():
            checkpoint_attempts.append("checkpoint")
            return original_checkpoint()
        host.journal.checkpoint = checkpoint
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
        # UI stop may complete before the deadline or be deferred if the
        # deadline has already expired; worker stop/checkpoint must be deferred.
        self.assertLessEqual(events.count("ui_component_stop"), 1)
        self.assertNotIn("worker_component_stop", events)
        self.assertEqual(checkpoint_attempts, [])
        guard = host.guard
        self.assertTrue(guard.is_held)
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
        self.assertEqual(events.count("worker_component_stop"), 1)
        self.assertEqual(events.count("ui_component_stop"), 1)
        self.assertEqual(checkpoint_attempts, ["checkpoint"])
        self.assertFalse(guard.is_held)


if __name__ == "__main__":
    unittest.main()
