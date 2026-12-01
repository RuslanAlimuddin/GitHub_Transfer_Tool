"""Headless tests for the Tk root / WM_DELETE_WINDOW adapter."""
import threading
import unittest

from engine_v9.tkinter_root_adapter import TkinterRootLifecycleAdapter


class FakeTkRoot:
    def __init__(self):
        self.callbacks = {}
        self.next_id = 0
        self.protocols = {}
        self.cancelled = []
        self.destroy_count = 0
        self.protocol_calls = []

    def after(self, milliseconds, callback):
        self.next_id += 1
        token = f"after-{self.next_id}"
        self.callbacks[token] = (milliseconds, callback)
        return token

    def after_cancel(self, token):
        self.cancelled.append(token)
        self.callbacks.pop(token, None)

    def protocol(self, name, callback):
        self.protocol_calls.append(name)
        self.protocols[name] = callback

    def destroy(self):
        self.destroy_count += 1


class TkinterRootLifecycleAdapterTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeTkRoot()
        self.adapter = TkinterRootLifecycleAdapter(self.root)

    def test_scheduler_methods_delegate_to_single_root(self):
        calls = []
        callback = lambda: calls.append("ran")
        token = self.adapter.after(25, callback)
        scheduled_delay, scheduled_callback = self.root.callbacks[token]
        self.assertEqual(scheduled_delay, 25)
        self.assertIsNot(scheduled_callback, callback)
        scheduled_callback()
        self.assertEqual(calls, ["ran"])
        self.adapter.after_cancel(token)
        self.assertEqual(self.root.cancelled, [token])

    def test_wm_delete_window_dispatches_close_handler(self):
        events = []
        self.adapter.install_close_handler(lambda: events.append("close"))
        self.assertEqual(self.root.protocol_calls, ["WM_DELETE_WINDOW"])
        self.root.protocols["WM_DELETE_WINDOW"]()
        self.assertEqual(events, ["close"])

    def test_repeated_close_requests_are_forwarded_for_controller_retry_policy(self):
        attempts = []
        self.adapter.install_close_handler(lambda: attempts.append("attempt"))
        handler = self.root.protocols["WM_DELETE_WINDOW"]
        handler()
        handler()
        self.assertEqual(attempts, ["attempt", "attempt"])

    def test_close_handler_can_only_be_installed_once(self):
        self.adapter.install_close_handler(lambda: None)
        with self.assertRaises(RuntimeError):
            self.adapter.install_close_handler(lambda: None)
        self.assertEqual(self.root.protocol_calls, ["WM_DELETE_WINDOW"])

    def test_close_handler_can_be_safely_replaced_without_second_protocol_registration(self):
        events = []
        self.adapter.install_close_handler(lambda: events.append("fallback"))
        self.adapter.set_close_handler(lambda: events.append("bootstrap"))
        self.root.protocols["WM_DELETE_WINDOW"]()
        self.assertEqual(events, ["bootstrap"])
        self.assertEqual(self.root.protocol_calls, ["WM_DELETE_WINDOW"])

    def test_destroy_is_idempotent_and_disables_scheduling(self):
        self.adapter.destroy()
        self.adapter.destroy()
        self.assertEqual(self.root.destroy_count, 1)
        self.assertTrue(self.adapter.destroyed)
        with self.assertRaises(RuntimeError):
            self.adapter.after(1, lambda: None)

    def test_already_queued_after_callback_becomes_noop_after_destroy(self):
        calls = []
        token = self.adapter.after(10, lambda: calls.append("ran"))
        scheduled_callback = self.root.callbacks[token][1]
        self.adapter.destroy()
        scheduled_callback()
        self.assertEqual(calls, [])

    def test_after_cancel_after_destroy_is_safe_noop(self):
        self.adapter.destroy()
        self.adapter.after_cancel("stale-token")
        self.assertEqual(self.root.cancelled, [])

    def test_tk_operations_reject_non_main_thread(self):
        failures = []

        def call_after():
            try:
                self.adapter.after(1, lambda: None)
            except Exception as exc:
                failures.append(type(exc).__name__)

        thread = threading.Thread(target=call_after)
        thread.start()
        thread.join()
        self.assertEqual(failures, ["RuntimeError"])
        self.assertEqual(self.root.callbacks, {})

    def test_adapter_does_not_create_or_run_tk_mainloop(self):
        self.assertFalse(hasattr(self.adapter, "mainloop"))
        self.assertFalse(hasattr(self.adapter, "Tk"))
        self.assertEqual(self.root.destroy_count, 0)


if __name__ == "__main__":
    unittest.main()
