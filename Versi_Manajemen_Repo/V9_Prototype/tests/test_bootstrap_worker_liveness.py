"""Deterministic regressions for bootstrap worker liveness and Tk failures."""
import threading
import time
import unittest

from test_desktop_bootstrap import FakeRoot, PortableGuard
from engine_v9.application_host import ApplicationHost
from engine_v9.desktop_bootstrap import AsyncDesktopBootstrap, DesktopBootstrapState
from engine_v9.recovery_center_application import RecoveryCenterApplication


class FaultRoot(FakeRoot):
    def __init__(self, *, fail_after_calls=(), fail_cancel=False):
        super().__init__()
        self.after_calls = 0
        self.fail_after_calls = set(fail_after_calls)
        self.fail_cancel = fail_cancel

    def after(self, milliseconds, callback):
        self.after_calls += 1
        if self.after_calls in self.fail_after_calls:
            raise RuntimeError("injected after failure")
        return super().after(milliseconds, callback)

    def after_cancel(self, token):
        if self.fail_cancel:
            raise RuntimeError("injected after_cancel failure")
        return super().after_cancel(token)


class BootstrapWorkerLivenessTests(unittest.TestCase):
    def setUp(self):
        self.temp = __import__("tempfile").TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = FaultRoot()
        self.guard = PortableGuard()
        self.host = ApplicationHost(
            __import__("pathlib").Path(self.temp.name) / "bootstrap.sqlite3",
            guard_factory=lambda: self.guard,
        )
        self.app = RecoveryCenterApplication(self.root, self.host)
        self.blocked = []
        self.bootstrap = AsyncDesktopBootstrap(
            self.root, self.app,
            on_blocked=lambda message: self.blocked.append(message),
            poll_interval_ms=2,
        )

    def wait_until(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            if self.root.callbacks:
                self.root.fire_one()
            time.sleep(0.001)
        self.fail("Kondisi lifecycle tidak tercapai.")

    def test_stalled_event_loop_keeps_one_live_worker_tracked_until_result(self):
        entered = threading.Event()
        release = threading.Event()
        original = self.host._bootstrap_factory

        def blocked_bootstrap(*args):
            entered.set()
            release.wait(2)
            return original(*args)

        self.host._bootstrap_factory = blocked_bootstrap
        starts = []
        original_factory = self.bootstrap._thread_factory

        def counting_factory(**kwargs):
            starts.append(kwargs["name"])
            return original_factory(**kwargs)

        self.bootstrap._thread_factory = counting_factory
        self.bootstrap.start()
        self.root.fire_one()
        self.wait_until(entered.is_set)

        # Simulate a long event-loop stall: no Tk callback is pumped.
        time.sleep(0.03)
        self.root.close()
        self.root.close()
        self.assertEqual(starts, ["V9DesktopBootstrap"])
        live = self.bootstrap.worker_liveness
        self.assertTrue(live["thread_present"])
        self.assertTrue(live["alive"])
        self.assertEqual(live["operation"], "startup")
        self.assertFalse(self.root.destroyed)

        release.set()
        deadline = time.monotonic() + 2
        while self.bootstrap.worker_liveness["alive"] and time.monotonic() < deadline:
            time.sleep(0.002)
        self.assertFalse(self.bootstrap.worker_liveness["alive"])
        # The next owner-thread event drains the completed result; only then
        # can lifecycle ownership move to shutdown.
        self.root.close()
        self.wait_until(lambda: self.root.destroyed)
        self.assertEqual(starts, ["V9DesktopBootstrap"])
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)

    def test_poll_after_failure_retains_worker_and_close_can_drain_after_exit(self):
        self.root = FaultRoot(fail_after_calls={2})
        self.app = RecoveryCenterApplication(self.root, self.host)
        self.bootstrap = AsyncDesktopBootstrap(self.root, self.app, poll_interval_ms=2)
        entered = threading.Event()
        release = threading.Event()
        original = self.host._bootstrap_factory

        def blocked_bootstrap(*args):
            entered.set()
            release.wait(2)
            return original(*args)

        self.host._bootstrap_factory = blocked_bootstrap
        self.bootstrap.start()
        self.root.fire_one()
        # The poll timer could not be installed. Drain the owner queue directly
        # to let the worker pass its main-thread guard-acquire handoff.
        deadline = time.monotonic() + 1
        while not entered.is_set() and time.monotonic() < deadline:
            self.bootstrap._owner_dispatcher.drain(limit=16)
            time.sleep(0.001)
        self.assertTrue(entered.is_set())
        self.assertEqual(self.bootstrap.worker_liveness["last_error_code"], "POLL_AFTER_FAILED:RuntimeError")
        self.assertTrue(self.bootstrap.worker_liveness["alive"])
        self.assertEqual(self.bootstrap.worker_liveness["operation"], "startup")

        release.set()
        deadline = time.monotonic() + 2
        while self.bootstrap.worker_liveness["alive"] and time.monotonic() < deadline:
            time.sleep(0.002)
        self.root.close()  # manually observes the completed worker
        self.wait_until(lambda: self.root.destroyed)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)

    def test_start_after_failure_is_visible_and_can_close_without_starting_worker(self):
        self.root = FaultRoot(fail_after_calls={1})
        self.app = RecoveryCenterApplication(self.root, self.host)
        self.bootstrap = AsyncDesktopBootstrap(self.root, self.app)
        self.bootstrap.start()
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.STARTUP_BLOCKED)
        self.assertEqual(self.bootstrap.worker_liveness["last_error_code"], "START_AFTER_FAILED:RuntimeError")
        self.assertFalse(self.bootstrap.worker_liveness["thread_present"])
        self.root.close()
        self.assertTrue(self.root.destroyed)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)

    def test_thread_factory_and_thread_start_failures_are_observable_and_retry_safe(self):
        self.bootstrap._thread_factory = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("factory"))
        self.bootstrap.start()
        self.root.fire_one()
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.STARTUP_BLOCKED)
        self.assertEqual(self.bootstrap.worker_liveness["last_error_code"], "WORKER_START_FAILED:RuntimeError")
        self.assertFalse(self.bootstrap.worker_liveness["thread_present"])
        self.root.close()
        self.assertTrue(self.root.destroyed)

        # A separate instance exercises Thread.start() failure.
        root = FaultRoot()
        host = ApplicationHost(
            __import__("pathlib").Path(self.temp.name) / "start-failure.sqlite3",
            guard_factory=PortableGuard,
        )
        app = RecoveryCenterApplication(root, host)

        class StartFailure:
            def __init__(self, **kwargs):
                self.name = kwargs["name"]
            def start(self):
                raise RuntimeError("start")
            def is_alive(self):
                return False

        bootstrap = AsyncDesktopBootstrap(root, app, thread_factory=StartFailure)
        bootstrap.start()
        root.fire_one()
        self.assertEqual(bootstrap.state, DesktopBootstrapState.STARTUP_BLOCKED)
        self.assertEqual(bootstrap.worker_liveness["last_error_code"], "WORKER_START_FAILED:RuntimeError")
        self.assertFalse(bootstrap.worker_liveness["thread_present"])
        root.close()
        self.assertTrue(root.destroyed)

    def test_after_cancel_failure_cannot_run_start_or_schedule_after_closed(self):
        self.root = FaultRoot(fail_cancel=True)
        self.app = RecoveryCenterApplication(self.root, self.host)
        self.bootstrap = AsyncDesktopBootstrap(self.root, self.app)
        self.bootstrap.start()
        token = next(iter(self.root.callbacks))
        self.root.close()
        self.assertTrue(self.root.destroyed)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)
        self.assertEqual(self.bootstrap.worker_liveness["after_cancel_errors"], ("RuntimeError",))
        # Simulate a callback already dequeued by Tk despite after_cancel failure.
        _, callback = self.root.callbacks.pop(token)
        callback()
        self.assertEqual(self.host.state.value, "new")
        self.assertEqual(self.root.callbacks, {})
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)


if __name__ == "__main__":
    unittest.main()
