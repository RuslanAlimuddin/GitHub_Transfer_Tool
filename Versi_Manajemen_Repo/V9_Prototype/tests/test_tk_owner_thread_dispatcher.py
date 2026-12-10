"""Deterministic tests for the Tk owner-thread dispatch queue."""
import threading
import time
import unittest

from engine_v9.tk_owner_thread_dispatcher import TkOwnerThreadDispatcher


class TkOwnerThreadDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.owner = threading.get_ident()
        self.dispatcher = TkOwnerThreadDispatcher(owner_thread_id=self.owner)

    def test_worker_callback_is_executed_only_when_owner_drains(self):
        seen = []
        returned = threading.Event()
        worker = threading.Thread(
            target=lambda: (self.dispatcher.dispatch(lambda: seen.append(threading.get_ident()), 1), returned.set())
        )
        worker.start()
        deadline = time.monotonic() + 1
        while not self.dispatcher._pending and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertFalse(returned.is_set())
        self.assertEqual(self.dispatcher.drain(), 1)
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(seen, [self.owner])

    def test_owner_thread_dispatch_executes_inline(self):
        seen = []
        self.dispatcher.dispatch(lambda: seen.append(threading.get_ident()), 1)
        self.assertEqual(seen, [self.owner])

    def test_timeout_cancels_pending_callback_and_late_drain_skips_it(self):
        seen = []
        errors = []
        def run():
            try:
                self.dispatcher.dispatch(lambda: seen.append("late"), 0.02)
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TimeoutError)
        self.assertEqual(self.dispatcher.drain(), 0)
        self.assertEqual(seen, [])

    def test_dispatcher_rejects_wrong_thread_drain_and_close(self):
        errors = []
        def run():
            for action in (self.dispatcher.drain, self.dispatcher.close):
                try:
                    action()
                except Exception as exc:
                    errors.append(exc)
        worker = threading.Thread(target=run)
        worker.start()
        worker.join(1)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all(isinstance(item, RuntimeError) for item in errors))

    def test_close_cancels_pending_requests(self):
        errors = []
        worker = threading.Thread(
            target=lambda: self._dispatch_capture(lambda: None, errors)
        )
        worker.start()
        deadline = time.monotonic() + 1
        while not self.dispatcher._pending and time.monotonic() < deadline:
            time.sleep(0.001)
        self.dispatcher.close()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TimeoutError)

    def _dispatch_capture(self, callback, errors):
        try:
            self.dispatcher.dispatch(callback, 1)
        except Exception as exc:
            errors.append(exc)


    def test_queue_saturation_fails_closed_without_growing_queue(self):
        dispatcher = TkOwnerThreadDispatcher(owner_thread_id=self.owner, max_pending=1)
        errors = []
        worker = threading.Thread(target=lambda: self._dispatch_capture_with(dispatcher, errors))
        worker.start()
        deadline = time.monotonic() + 1
        while dispatcher.pending_count == 0 and time.monotonic() < deadline:
            time.sleep(0.001)
        overflow_errors = []
        overflow = threading.Thread(target=lambda: self._dispatch_capture_with(dispatcher, overflow_errors))
        overflow.start()
        overflow.join(1)
        self.assertFalse(overflow.is_alive())
        self.assertEqual(len(overflow_errors), 1)
        self.assertIsInstance(overflow_errors[0], RuntimeError)
        self.assertEqual(dispatcher.pending_count, 1)
        dispatcher.close()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], TimeoutError)

    def test_close_after_drain_refuses_pending_then_atomically_closes_admission(self):
        errors = []
        worker = threading.Thread(target=lambda: self._dispatch_capture(lambda: None, errors))
        worker.start()
        deadline = time.monotonic() + 1
        while self.dispatcher.pending_count == 0 and time.monotonic() < deadline:
            time.sleep(0.001)
        with self.assertRaises(RuntimeError):
            self.dispatcher.close_after_drain()
        self.assertFalse(self.dispatcher.is_closed)
        self.assertEqual(self.dispatcher.drain(), 1)
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.dispatcher.close_after_drain()
        self.assertTrue(self.dispatcher.is_closed)
        with self.assertRaises(RuntimeError):
            self.dispatcher.dispatch(lambda: None, 1)

    def test_close_is_idempotent_and_rejects_dispatch_afterward(self):
        self.dispatcher.close()
        self.dispatcher.close()
        self.assertTrue(self.dispatcher.is_closed)
        with self.assertRaises(RuntimeError):
            self.dispatcher.dispatch(lambda: self.fail("callback ran after close"), 1)
        self.assertEqual(self.dispatcher.drain(), 0)

    def test_timeout_after_callback_started_waits_for_terminal_completion(self):
        entered = threading.Event()
        release = threading.Event()
        returned = threading.Event()
        errors = []
        def callback():
            entered.set()
            release.wait(1)
        def worker_call():
            try:
                self.dispatcher.dispatch(callback, 0.02)
                returned.set()
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=worker_call)
        worker.start()
        deadline = time.monotonic() + 1
        while self.dispatcher.pending_count == 0 and time.monotonic() < deadline:
            time.sleep(0.001)
        def release_after_timeout():
            entered.wait(1)
            time.sleep(0.05)
            release.set()
        releaser = threading.Thread(target=release_after_timeout)
        releaser.start()
        self.assertEqual(self.dispatcher.drain(), 1)
        worker.join(1)
        releaser.join(1)
        self.assertFalse(worker.is_alive())
        self.assertTrue(returned.is_set())
        self.assertEqual(errors, [])
        self.assertEqual(self.dispatcher.running_count, 0)

    def _dispatch_capture_with(self, dispatcher, errors):
        try:
            dispatcher.dispatch(lambda: None, 1)
        except Exception as exc:
            errors.append(exc)


if __name__ == "__main__":
    unittest.main()
