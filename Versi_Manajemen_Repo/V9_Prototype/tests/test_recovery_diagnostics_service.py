"""Concurrency, coalescing, bounded-result, and shutdown tests."""
import threading
import time
import unittest
from engine_v9.recovery_diagnostics import RecoveryDiagnosticReport

from engine_v9.recovery_diagnostics_service import (
    RecoveryDiagnosticsService,
    RecoveryDiagnosticsServiceError,
    RecoveryDiagnosticsShutdownTimeout,
)
from engine_v9.worker_executor import ShutdownDeadline


def make_report():
    return RecoveryDiagnosticReport(
        contract_version=1,
        host_state="ready",
        safe_mode=False,
        safe_reason_code="NONE",
        journal_available=True,
        journal_error_code="NONE",
        unresolved_operations=(),
        quarantined_resources=(),
        next_action="NO_RECOVERY_ACTION_REQUIRED",
    )


class BlockingDiagnostics:
    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.calls = 0
        self.active = 0
        self.max_active = 0

    def snapshot(self):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            call = self.calls
        self.entered.set()
        if call == 1:
            self.release.wait(2)
        with self.lock:
            self.active -= 1
        return make_report()


class ImmediateDiagnostics:
    def __init__(self):
        self.calls = 0

    def snapshot(self):
        self.calls += 1
        return make_report()


class RecoveryDiagnosticsServiceTests(unittest.TestCase):
    def test_requires_read_only_snapshot_provider(self):
        with self.assertRaises(TypeError):
            RecoveryDiagnosticsService(object())

    def test_single_worker_and_burst_requests_coalesce_to_latest(self):
        diagnostics = BlockingDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        self.addCleanup(lambda: service.stop(ShutdownDeadline.after(2)))
        first = service.request_refresh()
        self.assertTrue(diagnostics.entered.wait(1))
        burst = [service.request_refresh() for _ in range(25)]
        self.assertEqual(first, 1)
        self.assertEqual(service.active_request_id, first)
        diagnostics.release.set()
        latest = burst[-1]
        deadline = time.monotonic() + 2
        result = None
        while time.monotonic() < deadline:
            result = service.poll_result()
            if result is not None:
                break
            time.sleep(0.005)
        self.assertIsNotNone(result)
        self.assertEqual(result.request_id, latest)
        self.assertEqual(result.status, "ok")
        self.assertEqual(diagnostics.calls, 2)
        self.assertEqual(diagnostics.max_active, 1)

    def test_only_one_result_is_buffered_and_new_request_discards_old_result(self):
        diagnostics = ImmediateDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        self.addCleanup(lambda: service.stop(ShutdownDeadline.after(2)))
        ids = [service.request_refresh() for _ in range(12)]
        deadline = time.monotonic() + 2
        result = None
        while time.monotonic() < deadline:
            result = service.poll_result()
            if result is not None:
                break
            time.sleep(0.005)
        self.assertIsNotNone(result)
        self.assertEqual(result.request_id, ids[-1])
        self.assertIsNone(service.poll_result())


    def test_new_request_discards_already_published_older_result(self):
        diagnostics = ImmediateDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        self.addCleanup(lambda: service.stop(ShutdownDeadline.after(2)))
        first = service.request_refresh()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if service._results.qsize():
                break
            time.sleep(0.005)
        self.assertEqual(service._results.qsize(), 1)
        second = service.request_refresh()
        self.assertGreater(second, first)
        self.assertIsNone(service.poll_result())
        deadline = time.monotonic() + 2
        result = None
        while time.monotonic() < deadline:
            result = service.poll_result()
            if result is not None:
                break
            time.sleep(0.005)
        self.assertIsNotNone(result)
        self.assertEqual(result.request_id, second)
        self.assertEqual(diagnostics.calls, 2)

    def test_error_is_sanitized_and_does_not_kill_worker(self):
        class Broken:
            def __init__(self):
                self.calls = 0

            def snapshot(self):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("C:\private\token=SECRET")
                return make_report()

        diagnostics = Broken()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        self.addCleanup(lambda: service.stop(ShutdownDeadline.after(2)))
        failed_id = service.request_refresh()
        deadline = time.monotonic() + 2
        failed = None
        while time.monotonic() < deadline:
            failed = service.poll_result()
            if failed is not None:
                break
            time.sleep(0.005)
        self.assertEqual(failed.request_id, failed_id)
        self.assertEqual(failed.status, "error")
        self.assertIsNone(failed.view)
        self.assertEqual(failed.error_code, "DIAGNOSTICS_REFRESH_FAILED")
        next_id = service.request_refresh()
        deadline = time.monotonic() + 2
        recovered = None
        while time.monotonic() < deadline:
            recovered = service.poll_result()
            if recovered is not None:
                break
            time.sleep(0.005)
        self.assertEqual(recovered.request_id, next_id)
        self.assertEqual(recovered.status, "ok")

    def test_stop_discards_pending_request_and_rejects_new_requests(self):
        diagnostics = BlockingDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        service.request_refresh()
        self.assertTrue(diagnostics.entered.wait(1))
        service.request_refresh()
        diagnostics.release.set()
        service.stop(ShutdownDeadline.after(2))
        self.assertFalse(service.is_alive)
        self.assertIsNone(service.poll_result())
        with self.assertRaises(RecoveryDiagnosticsServiceError):
            service.request_refresh()


    def test_begin_shutdown_closes_admission_and_suppresses_active_and_pending_results(self):
        diagnostics = BlockingDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        first = service.request_refresh()
        self.assertTrue(diagnostics.entered.wait(1))
        pending = service.request_refresh()
        self.assertGreater(pending, first)

        service.begin_shutdown()
        self.assertTrue(service.is_stopping)
        self.assertEqual(service.active_request_id, first)
        with self.assertRaises(RecoveryDiagnosticsServiceError):
            service.request_refresh()
        self.assertIsNone(service.poll_result())

        diagnostics.release.set()
        service.stop(ShutdownDeadline.after(2))
        self.assertFalse(service.is_alive)
        self.assertIsNone(service.poll_result())
        self.assertEqual(diagnostics.calls, 1)

    def test_shutdown_deadline_timeout_can_be_retried(self):
        diagnostics = BlockingDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        service.request_refresh()
        self.assertTrue(diagnostics.entered.wait(1))
        with self.assertRaises(RecoveryDiagnosticsShutdownTimeout):
            service.stop(ShutdownDeadline.after(0.03))
        self.assertTrue(service.is_alive)
        self.assertTrue(service.is_stopping)
        with self.assertRaises(RecoveryDiagnosticsServiceError):
            service.request_refresh()
        diagnostics.release.set()
        service.stop(ShutdownDeadline.after(2))
        self.assertFalse(service.is_alive)

    def test_result_and_view_are_immutable(self):
        diagnostics = ImmediateDiagnostics()
        service = RecoveryDiagnosticsService(diagnostics)
        service.start()
        self.addCleanup(lambda: service.stop(ShutdownDeadline.after(2)))
        service.request_refresh()
        deadline = time.monotonic() + 2
        result = None
        while time.monotonic() < deadline:
            result = service.poll_result()
            if result is not None:
                break
            time.sleep(0.005)
        self.assertEqual(result.status, "ok")
        with self.assertRaises(Exception):
            result.request_id = 99
        with self.assertRaises(Exception):
            result.view.available_actions = ("retry",)


if __name__ == "__main__":
    unittest.main()
