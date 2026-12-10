"""Headless async desktop bootstrap and close-during-startup tests."""
import tempfile
import threading
import time
import unittest
from pathlib import Path

from engine_v9.application_host import ApplicationHost
from engine_v9.data_paths import default_v9_data_directory, default_v9_database_path
from engine_v9.desktop_bootstrap import AsyncDesktopBootstrap, DesktopBootstrapState
from engine_v9.desktop_application_factory import create_default_v9_application
from engine_v9.recovery_center_application import RecoveryCenterApplication


class FakeRoot:
    def __init__(self):
        self.callbacks = {}
        self.next_id = 0
        self.close_handler = None
        self.destroyed = False
        self.destroy_thread = None
        self.cancelled = []
        self.calls = []

    def after(self, milliseconds, callback):
        self.next_id += 1
        token = f"after-{self.next_id}"
        self.callbacks[token] = (milliseconds, callback)
        self.calls.append(("after", milliseconds, threading.get_ident()))
        return token

    def after_cancel(self, token):
        self.cancelled.append(token)
        self.callbacks.pop(token, None)
        self.calls.append(("after_cancel", token, threading.get_ident()))

    def install_close_handler(self, callback):
        if self.close_handler is not None:
            raise RuntimeError("close handler already installed")
        self.close_handler = callback
        self.calls.append(("install_close", threading.get_ident()))

    def close(self):
        self.close_handler()

    def fire_one(self):
        token = next(iter(self.callbacks))
        _, callback = self.callbacks.pop(token)
        callback()
        return token

    def destroy(self):
        self.destroyed = True
        self.destroy_thread = threading.get_ident()
        self.calls.append(("destroy", threading.get_ident()))


class PortableGuard:
    def __init__(self, gate=None):
        self.gate = gate
        self.entered = threading.Event()
        self.is_held = False
        self.acquire_thread_id = None
        self.release_thread_id = None

    def acquire(self):
        self.acquire_thread_id = threading.get_ident()
        self.entered.set()
        if self.gate is not None:
            self.gate.wait(2)
        self.is_held = True

    def close(self):
        self.release_thread_id = threading.get_ident()
        self.is_held = False


class AsyncDesktopBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.main_thread = threading.get_ident()
        self.root = FakeRoot()
        self.guard = PortableGuard()
        self.host = ApplicationHost(
            Path(self.temp.name) / "recovery.sqlite3",
            guard_factory=lambda: self.guard,
        )
        self.app = RecoveryCenterApplication(self.root, self.host)
        self.ready = []
        self.blocked = []
        self.closing = []
        self.bootstrap = AsyncDesktopBootstrap(
            self.root,
            self.app,
            on_ready=lambda: self.ready.append(threading.get_ident()),
            on_blocked=lambda message: self.blocked.append((message, threading.get_ident())),
            on_closing=lambda message: self.closing.append((message, threading.get_ident())),
            poll_interval_ms=2,
        )

    def pump_until(self, predicate, timeout=3):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate():
                return
            if self.root.callbacks:
                self.root.fire_one()
            time.sleep(0.001)
        self.fail("Bootstrap tidak mencapai kondisi yang diharapkan.")

    def test_wm_delete_is_installed_before_start_is_scheduled(self):
        self.bootstrap.start()
        self.assertEqual(self.root.calls[0][0], "install_close")
        self.assertEqual(self.root.calls[1][:2], ("after", 0))
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.START_SCHEDULED)

    def test_close_before_start_callback_cancels_start_and_destroys_root(self):
        self.bootstrap.start()
        token = next(iter(self.root.callbacks))
        self.root.close()
        self.assertIn(token, self.root.cancelled)
        self.assertTrue(self.root.destroyed)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)
        self.assertEqual(self.host.state.value, "new")
        self.assertTrue(self.bootstrap._owner_dispatcher.is_closed)

    def test_close_during_startup_is_deferred_until_core_ready_then_shutdown(self):
        gate = threading.Event()
        entered = threading.Event()
        original_factory = self.host._bootstrap_factory
        def blocking_factory(*args):
            entered.set()
            gate.wait(2)
            return original_factory(*args)
        self.host._bootstrap_factory = blocking_factory
        self.bootstrap.start()
        self.root.fire_one()  # root.after(0) launches startup worker
        self.pump_until(entered.is_set)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.STARTING)
        self.root.close()
        self.assertTrue(self.bootstrap.close_requested_during_startup)
        self.assertFalse(self.root.destroyed)
        gate.set()
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)
        self.assertEqual(self.ready, [])
        self.assertEqual(self.root.destroy_thread, self.main_thread)
        self.assertFalse(self.guard.is_held)

    def test_repeated_close_during_startup_is_coalesced_into_one_shutdown(self):
        gate = threading.Event()
        entered = threading.Event()
        original_factory = self.host._bootstrap_factory
        def blocking_factory(*args):
            entered.set()
            gate.wait(2)
            return original_factory(*args)
        self.host._bootstrap_factory = blocking_factory
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(entered.is_set)
        self.root.close()
        self.root.close()
        self.root.close()
        self.assertTrue(self.bootstrap.close_requested_during_startup)
        self.assertFalse(self.root.destroyed)
        gate.set()
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(self.ready, [])
        self.assertEqual(self.root.calls.count(("destroy", self.main_thread)), 1)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)

    def test_repeated_close_while_closing_does_not_start_duplicate_shutdown(self):
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.RUNNING)
        self.root.close()
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSING)
        close_messages = len(self.closing)
        self.root.close()
        self.root.close()
        self.assertEqual(len(self.closing), close_messages)
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(self.root.calls.count(("destroy", self.main_thread)), 1)

    def test_successful_startup_attaches_controller_and_calls_ready_on_main_thread(self):
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.RUNNING)
        self.assertEqual(self.ready, [self.main_thread])
        self.assertEqual(self.app.state.value, "running")
        self.root.close()
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(self.root.destroy_thread, self.main_thread)
        self.assertEqual(self.guard.acquire_thread_id, self.main_thread)
        self.assertEqual(self.guard.release_thread_id, self.main_thread)
        self.assertTrue(self.bootstrap._owner_dispatcher.is_closed)

    def test_startup_exception_cleans_up_in_worker_but_destroys_root_on_main(self):
        self.host._ui_start = lambda: (_ for _ in ()).throw(RuntimeError("injected UI activation failure"))
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(self.bootstrap.state, DesktopBootstrapState.CLOSED)
        self.assertFalse(self.guard.is_held)
        self.assertEqual(self.root.destroy_thread, self.main_thread)
        self.assertEqual(self.ready, [])

    def test_partial_startup_cleanup_failure_keeps_guard_root_and_retries_on_close(self):
        self.app._diagnostics_factory = lambda host: (_ for _ in ()).throw(RuntimeError("injected diagnostics construction failure"))
        original_shutdown = self.host.shutdown
        attempts = []

        def fail_once(*args, **kwargs):
            attempts.append("attempt")
            if len(attempts) == 1:
                raise RuntimeError("injected cleanup failure")
            return original_shutdown(*args, **kwargs)

        self.host.shutdown = fail_once
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.STARTUP_BLOCKED)
        self.assertFalse(self.root.destroyed)
        self.assertTrue(self.guard.is_held)
        self.assertEqual(self.host.state.value, "ready")
        self.assertFalse(self.bootstrap._owner_dispatcher.is_closed)
        self.assertTrue(self.blocked)
        self.root.close()
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(attempts, ["attempt", "attempt"])
        self.assertFalse(self.guard.is_held)
        self.assertTrue(self.bootstrap._owner_dispatcher.is_closed)
        self.assertEqual(self.root.destroy_thread, self.main_thread)

    def test_status_changes_to_closing_before_normal_shutdown_and_retry(self):
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.RUNNING)
        self.root.close()
        self.assertTrue(self.closing)
        self.assertIn("Menutup aplikasi", self.closing[-1][0])
        self.pump_until(lambda: self.root.destroyed)

    def test_startup_cleanup_retry_announces_retry_and_reports_blocked_again(self):
        self.app._diagnostics_factory = lambda host: (_ for _ in ()).throw(RuntimeError("private diagnostic detail"))
        original_shutdown = self.host.shutdown
        attempts = []

        def fail_once(*args, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("private cleanup detail")
            return original_shutdown(*args, **kwargs)

        self.host.shutdown = fail_once
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.STARTUP_BLOCKED)
        self.root.close()
        self.assertIn("Mencoba kembali cleanup startup", self.closing[-1][0])
        self.pump_until(lambda: self.root.destroyed)
        self.assertEqual(len(attempts), 2)

    def test_all_root_callbacks_and_destroy_remain_on_main_thread(self):
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.RUNNING)
        self.root.close()
        self.pump_until(lambda: self.root.destroyed)
        self.assertTrue(all(call[-1] == self.main_thread for call in self.root.calls))



    def test_event_loop_stall_times_out_release_without_destroy_then_retry_succeeds(self):
        self.bootstrap.start()
        self.root.fire_one()
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.RUNNING)
        self.host.shutdown_timeout_seconds = 0.05
        self.app._shutdown_timeout_seconds = 0.05
        self.root.close()
        time.sleep(0.12)
        self.assertFalse(self.root.destroyed)
        self.assertTrue(self.guard.is_held)
        self.assertFalse(self.bootstrap._owner_dispatcher.is_closed)
        self.pump_until(lambda: self.bootstrap.state is DesktopBootstrapState.CLOSE_BLOCKED)
        self.assertFalse(self.root.destroyed)
        self.host.shutdown_timeout_seconds = 1.0
        self.app._shutdown_timeout_seconds = 1.0
        self.root.close()
        self.pump_until(lambda: self.root.destroyed)
        self.assertFalse(self.guard.is_held)
        self.assertTrue(self.bootstrap._owner_dispatcher.is_closed)
        self.assertEqual(self.root.destroy_thread, self.main_thread)
        self.assertEqual(self.root.callbacks, {})

class V9DataPathTests(unittest.TestCase):
    def test_windows_uses_local_appdata(self):
        with tempfile.TemporaryDirectory() as local_app_data:
            path = default_v9_database_path(
                environ={"LOCALAPPDATA": local_app_data},
                home=local_app_data,
                platform="win32",
            )
            expected = Path(local_app_data) / "GitHubTransferTool" / "V9" / "recovery.sqlite3"
            self.assertEqual(path, expected)

    def test_windows_missing_local_appdata_fails_closed(self):
        with self.assertRaises(RuntimeError):
            default_v9_data_directory(environ={}, home=r"C:\Users\Tester", platform="win32")

    def test_default_application_factory_uses_per_user_database_without_opening_it(self):
        with tempfile.TemporaryDirectory() as local_data:
            root = FakeRoot()
            app = create_default_v9_application(
                root,
                environ={"LOCALAPPDATA": local_data},
                platform="win32",
                host_options={"guard_factory": PortableGuard},
            )
            expected = (Path(local_data) / "GitHubTransferTool" / "V9" / "recovery.sqlite3").resolve()
            self.assertEqual(app._host.database_path, expected)
            self.assertFalse(expected.exists())

    def test_linux_respects_xdg_data_home(self):
        with tempfile.TemporaryDirectory() as xdg_data_home:
            path = default_v9_data_directory(
                environ={"XDG_DATA_HOME": xdg_data_home},
                home=xdg_data_home,
                platform="linux",
            )
            self.assertEqual(path, Path(xdg_data_home) / "GitHubTransferTool" / "V9")

    def test_relative_xdg_data_home_fails_closed(self):
        with self.assertRaises(RuntimeError):
            default_v9_data_directory(environ={"XDG_DATA_HOME": "relative-data"}, home="/home/tester", platform="linux")

    def test_linux_default_is_per_user_and_path_resolution_does_not_create_directory(self):
        with tempfile.TemporaryDirectory() as temp_home:
            home = Path(temp_home) / "home"
            path = default_v9_data_directory(environ={}, home=home, platform="linux")
            self.assertEqual(path, home / ".local" / "share" / "GitHubTransferTool" / "V9")
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
