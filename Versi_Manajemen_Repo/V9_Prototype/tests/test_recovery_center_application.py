"""Headless composition-root lifecycle integration tests."""
import tempfile
import threading
import time
import unittest
from pathlib import Path

from engine_v9.application_host import ApplicationHost, HostState
from engine_v9.recovery_center_application import (
    RecoveryCenterApplication,
    RecoveryCenterApplicationStartupError,
    RecoveryCenterApplicationState,
)
from engine_v9.recovery_diagnostics import RecoveryDiagnostics
from engine_v9.recovery_diagnostics_service import RecoveryDiagnosticsService
from engine_v9.worker_executor import ShutdownDeadline


class FakeRoot:
    def __init__(self, events):
        self.events = events
        self.next_id = 0
        self.callbacks = {}
        self.cancelled = []
        self.destroyed = False
        self.destroy_thread = None

    def after(self, milliseconds, callback):
        self.next_id += 1
        token = f"root-after-{self.next_id}"
        self.callbacks[token] = callback
        self.events.append(("after", milliseconds))
        return token

    def after_cancel(self, token):
        self.cancelled.append(token)
        self.callbacks.pop(token, None)
        self.events.append(("after_cancel", token))

    def fire_one(self):
        token = next(iter(self.callbacks))
        callback = self.callbacks.pop(token)
        callback()
        return token

    def destroy(self):
        self.destroyed = True
        self.destroy_thread = threading.get_ident()
        self.events.append("root_destroy")


class PortableGuard:
    def __init__(self, events):
        self.events = events
        self.is_held = False

    def acquire(self):
        self.is_held = True
        self.events.append("guard_acquire")

    def close(self):
        self.is_held = False
        self.events.append("guard_release")


class RecoveryCenterApplicationLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.events = []
        self.root = FakeRoot(self.events)
        self.host = ApplicationHost(
            Path(self.temp.name) / "recovery.sqlite3",
            guard_factory=lambda: PortableGuard(self.events),
            ui_start=lambda: self.events.append("ui_start"),
            worker_start=lambda: self.events.append("worker_start"),
            ui_stop=lambda: self.events.append("ui_stop"),
            worker_stop=lambda: self.events.append("worker_stop"),
        )
        self.services = []

    def make_app(self, diagnostics_factory=None, service_factory=None, on_blocked=None, on_result=None):
        def create_service(diagnostics):
            service = RecoveryDiagnosticsService(diagnostics)
            original_start = service.start
            original_shutdown = service.shutdown

            def start():
                self.events.append("diagnostics_start")
                return original_start()

            def shutdown(deadline):
                self.events.append("diagnostics_stop")
                return original_shutdown(deadline)

            service.start = start
            service.shutdown = shutdown
            self.services.append(service)
            return service

        return RecoveryCenterApplication(
            self.root,
            self.host,
            diagnostics_factory=diagnostics_factory or RecoveryDiagnostics,
            service_factory=service_factory or create_service,
            on_result=on_result or (lambda result: self.events.append("result")),
            on_shutdown_blocked=on_blocked or (lambda message: self.events.append(("blocked", message))),
            shutdown_timeout_seconds=0.5,
        )

    def pump_until(self, predicate, timeout=2):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate():
                return
            if self.root.callbacks:
                self.root.fire_one()
            time.sleep(0.002)
        self.fail("Lifecycle tidak mencapai kondisi yang diharapkan.")

    def test_lifecycle_status_callback_receives_close_blocked_without_private_details(self):
        statuses = []
        app = self.make_app(on_blocked=lambda message: statuses.append(message))
        app.set_lifecycle_status_callback(lambda message: statuses.append(message))
        app.start(defer_ui=True)
        app.attach_ui_controller()
        app._controller_shutdown_blocked("Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali.")
        self.assertEqual(app.state, RecoveryCenterApplicationState.CLOSE_BLOCKED)
        self.assertEqual(len(statuses), 1)
        self.assertIn("Penutupan belum aman", statuses[0])
        self.assertNotIn("RuntimeError", statuses[0])
        self.assertNotIn(str(self.host.database_path), statuses[0])
        app.begin_shutdown(1)
        self.pump_until(lambda: self.root.destroyed)

    def test_lifecycle_status_callback_must_be_configured_before_startup_on_ui_thread(self):
        app = self.make_app()
        app.start(defer_ui=True)
        with self.assertRaises(RuntimeError):
            app.set_lifecycle_status_callback(lambda message: None)
        app.retry_partial_startup_cleanup()

    def test_startup_order_and_narrow_ui_dependency_boundary(self):
        app = self.make_app().start()
        self.assertEqual(
            self.events[:4],
            ["guard_acquire", "ui_start", "worker_start", "diagnostics_start"],
        )
        self.assertTrue(app.diagnostics_port)
        self.assertFalse(hasattr(app.diagnostics_port, "journal"))
        self.assertFalse(hasattr(app.diagnostics_port, "coordinator"))
        self.assertFalse(hasattr(app.diagnostics_port, "shutdown"))
        self.assertTrue(hasattr(app.diagnostics_port, "request_refresh"))
        self.assertTrue(hasattr(app.diagnostics_port, "poll_result"))
        self.assertEqual(app.state, RecoveryCenterApplicationState.RUNNING)
        app.begin_shutdown()
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(app.state, RecoveryCenterApplicationState.CLOSED)

    def test_polling_and_full_shutdown_order_on_fake_root(self):
        app = self.make_app().start()
        # Instrument the actual host/journal boundaries after startup.
        original_begin = self.host.coordinator.begin_shutdown

        def close_admission():
            self.events.append("admission_close")
            return original_begin()

        self.host.coordinator.begin_shutdown = close_admission
        original_checkpoint = self.host.journal.checkpoint

        def checkpoint():
            self.events.append("journal_checkpoint")
            return original_checkpoint()

        self.host.journal.checkpoint = checkpoint
        app.controller.request_refresh()
        app.controller.start_polling()
        self.pump_until(lambda: "result" in self.events)
        active_poll_token = app.controller.poll_after_id
        app.begin_shutdown()
        self.pump_until(lambda: self.root.destroyed)
        self.assertIn(("after_cancel", active_poll_token), self.events)
        ordered = [
            "admission_close", "diagnostics_stop", "worker_stop",
            "ui_stop", "journal_checkpoint", "guard_release", "root_destroy",
        ]
        positions = [self.events.index(item) for item in ordered]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(self.root.destroy_thread, threading.get_ident())

    def test_active_snapshot_timeout_keeps_root_guard_and_journal_then_retry(self):
        entered = threading.Event()
        release = threading.Event()
        real_diagnostics = RecoveryDiagnostics(self.host)

        class BlockingDiagnostics:
            def snapshot(inner_self):
                entered.set()
                release.wait(2)
                return real_diagnostics.snapshot()

        app = self.make_app(diagnostics_factory=lambda host: BlockingDiagnostics()).start()
        app.diagnostics_port.request_refresh()
        self.assertTrue(entered.wait(1))
        guard = self.host.guard
        journal = self.host.journal
        app.begin_shutdown(0.03)
        self.pump_until(lambda: app.state is RecoveryCenterApplicationState.CLOSE_BLOCKED)
        self.assertFalse(self.root.destroyed)
        self.assertTrue(guard.is_held)
        self.assertIs(self.host.guard, guard)
        self.assertIs(self.host.journal, journal)
        self.assertEqual(self.host.state, HostState.READY)
        release.set()
        app.begin_shutdown(1)
        self.pump_until(lambda: self.root.destroyed)
        self.assertFalse(guard.is_held)
        self.assertEqual(self.host.state, HostState.STOPPED)

    def test_host_checkpoint_failure_keeps_root_and_guard_until_retry(self):
        app = self.make_app().start()
        guard = self.host.guard
        original = self.host.journal.checkpoint
        attempts = []

        def fail_once():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("injected checkpoint failure")
            return original()

        self.host.journal.checkpoint = fail_once
        app.begin_shutdown()
        self.pump_until(lambda: app.state is RecoveryCenterApplicationState.CLOSE_BLOCKED)
        self.assertFalse(self.root.destroyed)
        self.assertTrue(guard.is_held)
        app.begin_shutdown()
        self.pump_until(lambda: self.root.destroyed)
        self.assertFalse(guard.is_held)
        self.assertEqual(len(attempts), 2)

    def test_partial_startup_failure_stops_service_before_host_and_root(self):
        app_holder = {}

        def create_service(diagnostics):
            service = RecoveryDiagnosticsService(diagnostics)
            original_start = service.start
            original_shutdown = service.shutdown

            def start_then_fail():
                self.events.append("diagnostics_start")
                original_start()
                raise RuntimeError("injected post-start composition failure")

            def shutdown(deadline):
                self.events.append("diagnostics_stop")
                return original_shutdown(deadline)

            service.start = start_then_fail
            service.shutdown = shutdown
            self.services.append(service)
            return service

        app = self.make_app(service_factory=create_service)
        with self.assertRaises(RecoveryCenterApplicationStartupError):
            app.start()
        self.assertEqual(app.state, RecoveryCenterApplicationState.CLOSED)
        self.assertTrue(self.root.destroyed)
        self.assertLess(self.events.index("diagnostics_stop"), self.events.index("worker_stop"))
        self.assertLess(self.events.index("worker_stop"), self.events.index("guard_release"))
        self.assertLess(self.events.index("guard_release"), self.events.index("root_destroy"))

    def test_partial_startup_cleanup_timeout_retains_root_and_guard_for_retry(self):
        attempts = []

        def create_service(diagnostics):
            service = RecoveryDiagnosticsService(diagnostics)
            original_start = service.start
            original_shutdown = service.shutdown

            def start_then_fail():
                original_start()
                raise RuntimeError("injected failure after diagnostics worker started")

            def fail_stop_once(deadline):
                attempts.append(1)
                if len(attempts) == 1:
                    raise TimeoutError("injected stop timeout")
                return original_shutdown(deadline)

            service.start = start_then_fail
            service.shutdown = fail_stop_once
            self.services.append(service)
            return service

        blocked = []
        app = self.make_app(service_factory=create_service, on_blocked=blocked.append)
        with self.assertRaises(RecoveryCenterApplicationStartupError):
            app.start()
        guard = self.host.guard
        self.assertEqual(app.state, RecoveryCenterApplicationState.STARTUP_BLOCKED)
        self.assertFalse(self.root.destroyed)
        self.assertTrue(guard.is_held)
        self.assertEqual(self.host.state, HostState.READY)
        app.begin_shutdown()
        self.assertEqual(app.state, RecoveryCenterApplicationState.CLOSED)
        self.assertTrue(self.root.destroyed)
        self.assertFalse(guard.is_held)
        self.assertEqual(len(attempts), 2)
        self.assertTrue(blocked)


if __name__ == "__main__":
    unittest.main()
