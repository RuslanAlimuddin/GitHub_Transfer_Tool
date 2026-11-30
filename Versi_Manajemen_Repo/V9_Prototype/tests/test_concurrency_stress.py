"""Deterministic threaded regression tests for coordinator contention and shutdown."""
import threading
import time
import unittest
from uuid import uuid4

from engine_v9.concurrency import (
    BranchResource, ConcurrencyCoordinator, CoordinatorBusy, CoordinatorClosing,
)
from engine_v9.contracts import OperationStatus


class CoordinatorConcurrencyStressTests(unittest.TestCase):
    def setUp(self):
        self.coordinator = ConcurrencyCoordinator(max_active=4)
        self.a = BranchResource("repo:A", "main")
        self.b = BranchResource("repo:B", "main")
        self.c = BranchResource("repo:C", "main")

    def _wait_for_queue(self, expected):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if len(self.coordinator.snapshot()["queued_operations"]) == expected:
                return
            time.sleep(0.002)
        self.fail("Waiter tidak masuk antrean sesuai batas waktu.")

    def test_independent_resources_are_granted_concurrently(self):
        first = self.coordinator.acquire(uuid4(), [self.a])
        second = self.coordinator.acquire(uuid4(), [self.b])
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 2)
        self.coordinator.release(first, OperationStatus.SUCCESS)
        self.coordinator.release(second, OperationStatus.SUCCESS)

    def test_opposite_direction_contenders_do_not_deadlock_or_partially_lock(self):
        barrier = threading.Barrier(3)
        outcomes = []
        guard = threading.Lock()

        def contender(resources):
            barrier.wait()
            try:
                lease = self.coordinator.acquire(uuid4(), resources, wait_timeout=1)
                with guard:
                    outcomes.append(("acquired", lease))
                time.sleep(0.02)
                self.coordinator.release(lease, OperationStatus.SUCCESS)
            except Exception as exc:
                with guard:
                    outcomes.append(("error", type(exc)))

        threads = [
            threading.Thread(target=contender, args=([self.a, self.b],)),
            threading.Thread(target=contender, args=([self.b, self.a],)),
        ]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join(2)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(sum(kind == "acquired" for kind, _ in outcomes), 2)
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)
        self.assertEqual(self.coordinator.snapshot()["locked_resources"], ())

    def test_multiple_waiters_are_served_in_fifo_order(self):
        held = self.coordinator.acquire(uuid4(), [self.a])
        order = []
        release_gates = [threading.Event() for _ in range(3)]
        operation_ids = [uuid4() for _ in range(3)]

        def waiter(index):
            lease = self.coordinator.acquire(operation_ids[index], [self.a], wait_timeout=3)
            order.append(index)
            release_gates[index].wait(2)
            self.coordinator.release(lease, OperationStatus.SUCCESS)

        threads = []
        for index in range(3):
            thread = threading.Thread(target=waiter, args=(index,))
            thread.start()
            threads.append(thread)
            self._wait_for_queue(index + 1)

        self.coordinator.release(held, OperationStatus.SUCCESS)
        for index in range(3):
            deadline = time.monotonic() + 2
            while len(order) <= index and time.monotonic() < deadline:
                time.sleep(0.002)
            self.assertEqual(order, list(range(index + 1)))
            release_gates[index].set()

        for thread in threads:
            thread.join(2)
        self.assertTrue(all(not thread.is_alive() for thread in threads))
        snapshot = self.coordinator.snapshot()
        self.assertEqual(snapshot["active_leases"], 0)
        self.assertEqual(snapshot["queued_operations"], ())

    def test_shutdown_with_active_and_queued_jobs_preserves_active_lock(self):
        active = self.coordinator.acquire(uuid4(), [self.a, self.b])
        queued_id = uuid4()
        outcome = []

        def waiter():
            try:
                self.coordinator.acquire(queued_id, [self.a], wait_timeout=3)
            except Exception as exc:
                outcome.append(type(exc))

        thread = threading.Thread(target=waiter)
        thread.start()
        self._wait_for_queue(1)
        self.assertEqual(self.coordinator.begin_shutdown(), (queued_id,))
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(outcome, [CoordinatorClosing])
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 1)

        records = self.coordinator.quarantine_unresolved_on_shutdown("active mock stage")
        self.assertEqual(len(records), 1)
        snapshot = self.coordinator.snapshot()
        self.assertEqual(set(snapshot["quarantined_resources"]), {self.a, self.b})
        self.assertEqual(snapshot["active_leases"], 1)
        with self.assertRaises(CoordinatorClosing):
            self.coordinator.acquire(uuid4(), [self.c])

        self.coordinator.reconcile(self.a, "source checked", "safe")
        self.coordinator.reconcile(self.b, "destination checked", "safe")
        self.assertEqual(self.coordinator.snapshot()["active_leases"], 0)


if __name__ == "__main__":
    unittest.main()
