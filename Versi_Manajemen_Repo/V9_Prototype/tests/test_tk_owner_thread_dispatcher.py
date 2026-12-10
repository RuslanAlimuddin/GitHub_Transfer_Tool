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
        while self.dispatcher._pending == () and time.monotonic() < deadline:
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


if __name__ == "__main__":
    unittest.main()
