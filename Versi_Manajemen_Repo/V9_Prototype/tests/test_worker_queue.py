"""Host-gated worker queue tests; all tasks remain local and mock-only."""
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.application_host import ApplicationHost, HostJobRejected, HostState
from engine_v9.concurrency import ConcurrencyCoordinator
from engine_v9.instance_guard import InstanceAlreadyRunning, SingleInstanceGuard
from engine_v9.jobs import JobLifecycle, JobState
from engine_v9.worker_queue import (
    HostWorkerQueue, WorkerQueueClosed, WorkerQueueFull, WorkerQueueState,
)


_ACTIVE_MUTEXES = set()


class FakeMutexBackend:
    def __init__(self, name):
        if name in _ACTIVE_MUTEXES:
            raise InstanceAlreadyRunning(name)
        _ACTIVE_MUTEXES.add(name)
        self.name = name

    def close(self):
        _ACTIVE_MUTEXES.discard(self.name)


class HostWorkerQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "worker-queue.sqlite3"
        self.coordinator = ConcurrencyCoordinator()

    def make_host(self, queue, name="worker-queue-test", **callbacks):
        return ApplicationHost(
            self.path,
            coordinator=self.coordinator,
            guard_factory=lambda: SingleInstanceGuard(
                name, backend_factory=FakeMutexBackend
            ),
            job_queue=queue,
            **callbacks,
        )

    def test_submit_only_enqueues_and_worker_runs_later(self):
        queue = HostWorkerQueue()
        host = self.make_host(queue).start()
        calls = []
        operation_id = uuid4()

        def task(*, job):
            calls.append("executed")
            job.start()
            job.finish(JobState.SUCCEEDED)
            return "done"

        submitted_id = queue.submit(host, task, operation_id=operation_id)
        self.assertEqual(submitted_id, operation_id)
        self.assertEqual(calls, [])
        self.assertEqual(queue.pending_count, 1)

        item = queue.take_next()
        self.assertIsNotNone(item)
        self.assertEqual(queue.pending_count, 0)
        self.assertEqual(item.run(), "done")
        self.assertEqual(calls, ["executed"])
        self.assertEqual(item.job.state, JobState.SUCCEEDED)
        with self.assertRaises(RuntimeError):
            item.run()
        host.shutdown()
        self.assertEqual(queue.state, WorkerQueueState.CLOSED)

    def test_shutdown_cancels_pending_jobs_before_worker_stop(self):
        queue = HostWorkerQueue()
        observed = []
        host_ref = {}

        def worker_stop():
            host = host_ref["host"]
            observed.append((queue.state, queue.pending_count, host.state))
            self.assertEqual(queue.pending_count, 0)

        host = self.make_host(queue, worker_stop=worker_stop)
        host_ref["host"] = host
        host.start()
        calls = []
        operation_id = uuid4()

        def task(*, job):
            calls.append("must-not-run")
            job.start()
            job.finish(JobState.SUCCEEDED)

        pending_job = JobLifecycle(operation_id)
        job_id = queue.submit(host, task, operation_id=operation_id, job=pending_job)
        host.shutdown()

        self.assertEqual(observed, [(WorkerQueueState.CLOSED, 0, HostState.STOPPING)])
        self.assertEqual(pending_job.state, JobState.CANCELLED)
        self.assertEqual(calls, [])
        self.assertEqual(queue.take_next(), None)
        self.assertEqual(queue.state, WorkerQueueState.CLOSED)
        with self.assertRaises(HostJobRejected):
            queue.submit(host, task, operation_id=uuid4())

    def test_queue_capacity_and_close_reject_new_items(self):
        queue = HostWorkerQueue(max_pending=1)
        host = self.make_host(queue, "worker-queue-capacity").start()

        def task(*, job):
            job.start()
            job.finish(JobState.SUCCEEDED)

        first_id = uuid4()
        queue.submit(host, task, operation_id=first_id)
        with self.assertRaises(WorkerQueueFull):
            queue.submit(host, task, operation_id=uuid4())
        cancelled = queue.close()
        self.assertEqual(cancelled, (first_id,))
        self.assertEqual(queue.state, WorkerQueueState.CLOSED)
        with self.assertRaises(WorkerQueueClosed):
            queue.submit(host, task, operation_id=uuid4())
        host.shutdown()

    def test_task_exception_is_finalized_fail_closed(self):
        queue = HostWorkerQueue()
        host = self.make_host(queue, "worker-queue-exception").start()
        operation_id = uuid4()

        def fail_before_mutation(*, job):
            raise RuntimeError("mock task failure")

        queue.submit(host, fail_before_mutation, operation_id=operation_id)
        item = queue.take_next()
        with self.assertRaisesRegex(RuntimeError, "mock task failure"):
            item.run()
        self.assertEqual(item.job.state, JobState.FAILED)

        second_id = uuid4()

        def fail_after_mutation(*, job):
            job.start()
            job.mark_mutation_started()
            raise TimeoutError("mock uncertain result")

        queue.submit(host, fail_after_mutation, operation_id=second_id)
        second_item = queue.take_next()
        with self.assertRaisesRegex(TimeoutError, "mock uncertain result"):
            second_item.run()
        self.assertEqual(second_item.job.state, JobState.UNCERTAIN)
        host.shutdown()


    def test_shutdown_cancels_worker_claimed_item_that_has_not_started(self):
        queue = HostWorkerQueue()
        host = self.make_host(queue, "worker-queue-claimed-race").start()
        calls = []
        operation_id = uuid4()
        lifecycle = JobLifecycle(operation_id)

        def task(*, job):
            calls.append("must-not-run")
            job.start()
            job.finish(JobState.SUCCEEDED)

        queue.submit(host, task, operation_id=operation_id, job=lifecycle)
        claimed = queue.take_next()
        self.assertEqual(queue.claimed_count, 1)
        self.assertEqual(queue.active_count, 0)

        host.shutdown()

        self.assertEqual(lifecycle.state, JobState.CANCELLED)
        self.assertEqual(queue.claimed_count, 0)
        self.assertEqual(queue.active_count, 0)
        with self.assertRaises(WorkerQueueClosed):
            claimed.run()
        self.assertEqual(calls, [])



    def test_shutdown_requests_cancel_for_active_mutating_worker(self):
        queue = HostWorkerQueue()
        entered = threading.Event()
        allow_finish = threading.Event()
        worker_holder = {}
        observed = []
        operation_id = uuid4()
        lifecycle = JobLifecycle(operation_id)

        def worker_stop():
            observed.append(lifecycle.state)
            allow_finish.set()
            worker_holder["thread"].join(2)

        host = self.make_host(
            queue, "worker-queue-active-cancel", worker_stop=worker_stop
        ).start()

        def task(*, job):
            job.start()
            job.mark_mutation_started()
            entered.set()
            if not allow_finish.wait(2):
                raise TimeoutError("worker stop did not release test task")
            self.assertTrue(job.cancel_requested)
            self.assertEqual(job.state, JobState.CANCELLING)
            job.finish(JobState.PARTIAL)
            return "partial"

        queue.submit(host, task, operation_id=operation_id, job=lifecycle)
        item = queue.take_next()
        worker = threading.Thread(target=item.run)
        worker_holder["thread"] = worker
        worker.start()
        self.assertTrue(entered.wait(2))
        self.assertEqual(queue.active_count, 1)

        host.shutdown()
        worker.join(2)

        self.assertFalse(worker.is_alive())
        self.assertEqual(observed, [JobState.CANCELLING])
        self.assertEqual(lifecycle.state, JobState.PARTIAL)
        self.assertTrue(lifecycle.mutation_started)
        self.assertEqual(queue.active_count, 0)



if __name__ == "__main__":
    unittest.main()
