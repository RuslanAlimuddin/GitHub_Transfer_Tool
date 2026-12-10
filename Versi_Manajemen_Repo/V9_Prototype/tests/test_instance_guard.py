"""Deterministic native Windows mutex lifecycle contract tests."""
import threading
import unittest
from unittest.mock import patch

from engine_v9.instance_guard import SingleInstanceGuard, _WindowsMutexBackend


class FakeKernel32:
    def __init__(self, *, release=True, close=True):
        self.release_result = release
        self.close_result = close
        self.calls = []

    def ReleaseMutex(self, handle):
        self.calls.append(("release", handle))
        return self.release_result

    def CloseHandle(self, handle):
        self.calls.append(("close", handle))
        return self.close_result


def make_backend(kernel):
    backend = _WindowsMutexBackend.__new__(_WindowsMutexBackend)
    backend._kernel32 = kernel
    backend._handle = 123
    backend._mutex_released = False
    backend._owner_thread_id = threading.get_ident()
    return backend


class WindowsMutexThreadAffinityTests(unittest.TestCase):
    def test_release_from_non_owner_thread_is_rejected_without_native_calls(self):
        kernel = FakeKernel32()
        backend = make_backend(kernel)
        errors = []

        def close_from_other_thread():
            try:
                backend.close()
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=close_from_other_thread)
        thread.start()
        thread.join(2)

        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], RuntimeError)
        self.assertEqual(kernel.calls, [])
        self.assertEqual(backend._handle, 123)
        self.assertFalse(backend._mutex_released)

    def test_close_handle_retry_may_run_on_other_thread_after_owner_released_mutex(self):
        kernel = FakeKernel32(close=False)
        backend = make_backend(kernel)

        with patch("engine_v9.instance_guard.ctypes.get_last_error", return_value=5, create=True):
            with self.assertRaises(OSError):
                backend.close()
        self.assertEqual(kernel.calls, [("release", 123), ("close", 123)])
        self.assertTrue(backend._mutex_released)
        self.assertEqual(backend._handle, 123)

        kernel.close_result = True
        errors = []

        def retry_close():
            try:
                backend.close()
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=retry_close)
        thread.start()
        thread.join(2)

        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(
            kernel.calls,
            [("release", 123), ("close", 123), ("close", 123)],
        )
        self.assertIsNone(backend._handle)

    def test_release_failure_retains_mutex_state_and_does_not_close_handle(self):
        kernel = FakeKernel32(release=False)
        backend = make_backend(kernel)

        with patch("engine_v9.instance_guard.ctypes.get_last_error", return_value=5, create=True):
            with self.assertRaises(OSError):
                backend.close()

        self.assertEqual(kernel.calls, [("release", 123)])
        self.assertFalse(backend._mutex_released)
        self.assertEqual(backend._handle, 123)



class GuardOwnerRegistrationTests(unittest.TestCase):
    def test_owner_thread_is_registered_only_after_successful_acquire(self):
        backend = type("Backend", (), {"close": lambda self: None})()
        guard = SingleInstanceGuard("owner-registration", backend_factory=lambda name: backend)
        self.assertIsNone(guard.owner_thread_id)
        owner = threading.get_ident()
        guard.acquire()
        self.assertEqual(guard.owner_thread_id, owner)
        guard.close()
        self.assertIsNone(guard.owner_thread_id)
        self.assertEqual(guard.ownership_state, "RELEASED")

    def test_failed_acquire_does_not_register_owner_thread(self):
        def fail(name):
            raise OSError("injected acquire failure")
        guard = SingleInstanceGuard("failed-owner-registration", backend_factory=fail)
        with self.assertRaises(OSError):
            guard.acquire()
        self.assertIsNone(guard.owner_thread_id)
        self.assertFalse(guard.is_held)

if __name__ == "__main__":
    unittest.main()
