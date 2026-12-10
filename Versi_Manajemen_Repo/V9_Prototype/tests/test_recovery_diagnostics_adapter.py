"""End-to-end Recovery Center service port and shutdown orchestration tests."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.application_host import ApplicationHost, HostJobRejected, HostState
from engine_v9.recovery_diagnostics import RecoveryDiagnostics
from engine_v9.recovery_diagnostics_adapter import (
    RecoveryCenterShutdownOrchestrator,
    RecoveryDiagnosticsClient,
    RecoveryDiagnosticsReadPort,
)
from engine_v9.recovery_diagnostics_service import (
    RecoveryDiagnosticsService,
    RecoveryDiagnosticsShutdownTimeout,
    RecoveryDiagnosticsServiceError,
)
from engine_v9.recovery_journal import JournalIntegrityError
from engine_v9.worker_executor import ShutdownDeadline


class PortableTestGuard:
    def __init__(self):
        self.is_held = False

    def acquire(self):
        self.is_held = True
        return self

    def close(self):
        self.is_held = False


class RecoveryDiagnosticsAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "v9.sqlite3"
        self.host = ApplicationHost(self.path, guard_factory=PortableTestGuard).start()
        self.addCleanup(self._cleanup_host)

    def _cleanup_host(self):
        if self.host.state is not HostState.STOPPED:
            self.host.shutdown()

    def make_service(self):
        return RecoveryDiagnosticsService(RecoveryDiagnostics(self.host))

    def wait_result(self, client, timeout=2):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            result = client.poll_result()
            if result is not None:
                return result
            time.sleep(0.003)
        self.fail("Diagnostics result tidak tersedia sebelum timeout.")

    def test_ui_client_exposes_only_narrow_port(self):
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        self.assertIsInstance(client, RecoveryDiagnosticsReadPort)
        self.assertEqual(
            {name for name in dir(client) if not name.startswith("_")},
            {"request_refresh", "poll_result"},
        )
        self.assertFalse(hasattr(client, "journal"))
        self.assertFalse(hasattr(client, "coordinator"))
        self.assertFalse(hasattr(client, "shutdown"))
        service.shutdown(ShutdownDeadline.after(2))

    def test_service_uses_real_diagnostics_and_sqlite_journal(self):
        operation_id = uuid4()
        self.host.journal.create_operation(
            operation_id, operation_kind="copy", plan_fingerprint="service-real",
            app_instance_id="service-tests",
            resources=[{"repository_key": "repo:service", "branch_name": "main"}],
        )
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        self.addCleanup(lambda: service.shutdown(ShutdownDeadline.after(2)))
        request_id = client.request_refresh()
        result = self.wait_result(client)
        self.assertEqual(result.request_id, request_id)
        self.assertEqual(result.status, "ok")
        self.assertTrue(result.view.journal_status_label == "Tersedia dan dapat dibaca")
        self.assertEqual(len(result.view.operations), 1)
        self.assertEqual(result.view.operations[0].operation_id, str(operation_id))

    def test_service_snapshot_remains_consistent_during_sqlite_writer(self):
        operation_id = uuid4()
        self.host.journal.create_operation(
            operation_id, operation_kind="copy", plan_fingerprint="service-race",
            app_instance_id="service-tests",
            resources=[{"repository_key": "repo:race", "branch_name": "main"}],
        )
        self.host.journal.append_event(
            operation_id, idempotency_key="lease", event_type="lease",
            stage="lease", new_state="LEASED", resource_state="locked",
        )
        journal = self.host.journal
        gate = threading.Event()
        failures = []

        def writer():
            try:
                gate.wait(1)
                for index in range(20):
                    journal.append_event(
                        operation_id, idempotency_key=f"mutation-{index}",
                        event_type="mutation-progress", stage="copy",
                        new_state="MUTATION_STARTED", resource_state="quarantined",
                    )
            except BaseException as exc:
                failures.append(type(exc).__name__)

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        self.addCleanup(lambda: service.shutdown(ShutdownDeadline.after(2)))
        gate.set()
        observed = 0
        for _ in range(10):
            client.request_refresh()
            result = self.wait_result(client)
            self.assertEqual(result.status, "ok")
            self.assertEqual(len(result.view.operations), 1)
            op = result.view.operations[0]
            if op.state_label == "Resource sedang dikunci":
                self.assertEqual({r.state_label for r in op.resources}, {"Terkunci"})
            elif op.state_label == "Perubahan mungkin sudah dimulai":
                self.assertEqual({r.state_label for r in op.resources}, {"Dikarantina"})
            observed += 1
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(observed, 10)

    def test_corrupt_read_path_is_reported_without_exposing_exception(self):
        journal = self.host.journal

        def corrupt_read():
            raise JournalIntegrityError("private path C:\\secret\\journal.sqlite3")

        journal.list_unresolved_operations_snapshot = corrupt_read
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        self.addCleanup(lambda: service.shutdown(ShutdownDeadline.after(2)))
        client.request_refresh()
        result = self.wait_result(client)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.view.journal_status_label, "Tidak tersedia atau gagal dibaca")
        self.assertEqual(result.view.journal_status_label, "Tidak tersedia atau gagal dibaca")
        self.assertNotIn("secret", repr(result))


    def test_orchestrator_begin_shutdown_closes_service_admission_synchronously(self):
        entered = threading.Event()
        release = threading.Event()

        class BlockingProvider:
            def snapshot(inner_self):
                entered.set()
                release.wait(2)
                return RecoveryDiagnostics(self.host).snapshot()

        service = RecoveryDiagnosticsService(BlockingProvider())
        service.start()
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        service.request_refresh()
        self.assertTrue(entered.wait(1))
        orchestrator.begin_shutdown()
        self.assertTrue(service.is_stopping)
        self.assertFalse(self.host.is_ready)
        with self.assertRaises(RecoveryDiagnosticsServiceError):
            service.request_refresh()
        self.assertIsNone(service.poll_result())
        release.set()
        orchestrator.shutdown(ShutdownDeadline.after(2))
        self.assertFalse(service.is_alive)
        self.assertEqual(self.host.state, HostState.STOPPED)

    def test_diagnostics_timeout_aborts_before_host_shutdown_and_can_retry(self):
        entered = threading.Event()
        release = threading.Event()

        class BlockingProvider:
            def snapshot(self):
                entered.set()
                release.wait(2)
                return RecoveryDiagnostics(self.host).snapshot()

        service = RecoveryDiagnosticsService(BlockingProvider())
        service.start()
        client = RecoveryDiagnosticsClient(service)
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        service.request_refresh()
        self.assertTrue(entered.wait(1))
        guard = self.host.guard
        journal = self.host.journal
        with self.assertRaises(RecoveryDiagnosticsShutdownTimeout):
            orchestrator.shutdown(ShutdownDeadline.after(0.03))
        self.assertEqual(self.host.state, HostState.READY)
        self.assertFalse(self.host.is_ready)
        with self.assertRaises(HostJobRejected):
            self.host.submit_job(lambda: None)
        self.assertIs(self.host.guard, guard)
        self.assertTrue(guard.is_held)
        self.assertIs(self.host.journal, journal)
        release.set()
        orchestrator.shutdown(ShutdownDeadline.after(2))
        self.assertEqual(self.host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)

    def test_expired_deadline_after_diagnostics_stop_does_not_repeat_completed_phase(self):
        class CompletedDiagnosticsLifecycle:
            def __init__(self):
                self.calls = 0
                self.admission_closed = False
            def begin_shutdown(self):
                self.admission_closed = True
            def shutdown(self, deadline):
                self.calls += 1
                # This fake deterministically represents a worker that has
                # already joined even though the shared deadline is expired.
                return None

        diagnostics = CompletedDiagnosticsLifecycle()
        orchestrator = RecoveryCenterShutdownOrchestrator(diagnostics, self.host)
        guard = self.host.guard
        journal = self.host.journal

        expired = ShutdownDeadline(time.monotonic() - 1)
        with self.assertRaises(TimeoutError):
            orchestrator.shutdown(expired)

        self.assertTrue(orchestrator.diagnostics_stopped)
        self.assertEqual(diagnostics.calls, 1)
        self.assertTrue(diagnostics.admission_closed)
        self.assertEqual(self.host.state, HostState.READY)
        self.assertFalse(self.host.is_ready)
        self.assertIs(self.host.guard, guard)
        self.assertTrue(guard.is_held)
        self.assertIs(self.host.journal, journal)

        orchestrator.shutdown(ShutdownDeadline.after(2))
        self.assertEqual(diagnostics.calls, 1)
        self.assertEqual(self.host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)
        self.assertIsNone(self.host.guard)

    def test_host_shutdown_failure_after_service_stop_keeps_guard(self):
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        guard = self.host.guard
        original_checkpoint = self.host.journal.checkpoint

        def fail_checkpoint():
            raise RuntimeError("injected checkpoint failure")

        self.host.journal.checkpoint = fail_checkpoint
        with self.assertRaises(RuntimeError):
            orchestrator.shutdown(ShutdownDeadline.after(2))
        self.assertEqual(self.host.state, HostState.STOPPING)
        self.assertTrue(guard.is_held)
        self.host.journal.checkpoint = original_checkpoint
        self.host.shutdown()
        self.assertEqual(self.host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)


    def test_admission_close_host_failure_still_closes_diagnostics(self):
        service = self.make_service()
        service.start()
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        original = self.host.coordinator.begin_shutdown
        calls = []

        def fail_once():
            calls.append("host")
            if len(calls) == 1:
                raise RuntimeError("private coordinator failure")
            return original()

        self.host.coordinator.begin_shutdown = fail_once
        with self.assertRaisesRegex(RuntimeError, "admission"):
            orchestrator.begin_shutdown()
        self.assertTrue(service.is_stopping)
        with self.assertRaises(HostJobRejected):
            self.host.submit_job(lambda: None)
        with self.assertRaises(RecoveryDiagnosticsServiceError):
            service.request_refresh()
        guard = self.host.guard
        orchestrator.shutdown(ShutdownDeadline.after(2))
        self.assertEqual(self.host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)
        self.assertIsNone(self.host.guard)

    def test_admission_close_service_failure_still_closes_host(self):
        service = self.make_service()
        service.start()
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        original = service.begin_shutdown
        calls = []

        def fail_once():
            calls.append("service")
            if len(calls) == 1:
                raise RuntimeError("private service failure")
            return original()

        service.begin_shutdown = fail_once
        with self.assertRaisesRegex(RuntimeError, "admission"):
            orchestrator.begin_shutdown()
        self.assertFalse(self.host.is_ready)
        with self.assertRaises(HostJobRejected):
            self.host.submit_job(lambda: None)
        orchestrator.shutdown(ShutdownDeadline.after(2))
        self.assertTrue(service.is_stopping)
        self.assertEqual(self.host.state, HostState.STOPPED)

    def test_orchestrator_retry_after_host_checkpoint_failure_uses_new_deadline(self):
        service = self.make_service()
        service.start()
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        guard = self.host.guard
        journal = self.host.journal
        original = journal.checkpoint
        attempts = []

        def fail_once():
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("injected checkpoint failure")
            return original()

        journal.checkpoint = fail_once
        first_deadline = ShutdownDeadline.after(2)
        with self.assertRaises(RuntimeError):
            orchestrator.shutdown(first_deadline)
        self.assertTrue(service.is_stopping)
        self.assertFalse(service.is_alive)
        self.assertEqual(self.host.state, HostState.STOPPING)
        self.assertIs(self.host.guard, guard)
        self.assertIs(self.host.journal, journal)
        self.assertTrue(guard.is_held)
        journal.checkpoint = original

        second_deadline = ShutdownDeadline.after(2)
        orchestrator.shutdown(second_deadline)
        self.assertEqual(self.host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)
        self.assertIsNone(self.host.guard)
        self.assertIsNone(self.host.shutdown_deadline)

    def test_orchestrator_passes_the_exact_same_absolute_deadline_to_host(self):
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        orchestrator = RecoveryCenterShutdownOrchestrator(service, self.host)
        original_shutdown = self.host.shutdown
        observed = []

        def capture_deadline(*args, **kwargs):
            observed.append(kwargs.get("deadline"))
            return original_shutdown(*args, **kwargs)

        self.host.shutdown = capture_deadline
        deadline = ShutdownDeadline.after(2)
        orchestrator.shutdown(deadline)
        self.assertEqual(len(observed), 1)
        self.assertIs(observed[0], deadline)
        self.assertEqual(self.host.state, HostState.STOPPED)

    def test_expired_absolute_deadline_keeps_guard_and_retry_can_finish(self):
        guard = self.host.guard
        journal = self.host.journal
        expired = ShutdownDeadline(time.monotonic() - 1)
        with self.assertRaises(TimeoutError):
            self.host.shutdown(deadline=expired)
        self.assertEqual(self.host.state, HostState.STOPPING)
        self.assertIs(self.host.guard, guard)
        self.assertTrue(guard.is_held)
        self.assertIs(self.host.journal, journal)
        self.host.shutdown(deadline=ShutdownDeadline.after(2))
        self.assertEqual(self.host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)

    def test_internal_service_shutdown_is_idempotent(self):
        service = self.make_service()
        service.start()
        client = RecoveryDiagnosticsClient(service)
        deadline = ShutdownDeadline.after(2)
        service.shutdown(deadline)
        service.shutdown(ShutdownDeadline.after(2))


if __name__ == "__main__":
    unittest.main()
