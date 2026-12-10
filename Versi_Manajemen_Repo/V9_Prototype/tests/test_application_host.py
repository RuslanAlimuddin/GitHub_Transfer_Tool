"""Fail-closed application host startup and shutdown lifecycle tests."""
import tempfile
import threading
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.application_host import (
    ApplicationHost, ApplicationStartupError, HostJobRejected, HostState,
)
from engine_v9.concurrency import (
    BranchResource, ConcurrencyCoordinator, CoordinatorSafeMode,
)
from engine_v9.instance_guard import InstanceAlreadyRunning, SingleInstanceGuard
from engine_v9.recovery_bootstrap import RecoveryBootstrap
from engine_v9.recovery_journal import SQLiteRecoveryJournal


_ACTIVE = set()


class FakeMutexBackend:
    def __init__(self, name):
        if name in _ACTIVE:
            raise InstanceAlreadyRunning(name)
        _ACTIVE.add(name)
        self.name = name

    def close(self):
        _ACTIVE.discard(self.name)


class RecordingGuard:
    def __init__(self, events, name="host-test"):
        self.events = events
        self.guard = SingleInstanceGuard(name, backend_factory=FakeMutexBackend)

    @property
    def is_held(self):
        return self.guard.is_held

    def acquire(self):
        self.guard.acquire()
        self.events.append("guard_acquire")
        return self

    def close(self):
        self.guard.close()
        self.events.append("guard_release")


class ApplicationHostTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "v9.sqlite3"

    def make_unresolved(self):
        journal = SQLiteRecoveryJournal(self.path)
        operation_id = uuid4()
        journal.create_operation(
            operation_id, operation_kind="copy", plan_fingerprint="host-test",
            app_instance_id="prior-process",
            resources=[{"repository_key": "repo:recover", "branch_name": "main"}],
        )
        journal.append_event(
            operation_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED", remote_outcome="not_started",
            resource_state="locked",
        )
        return operation_id


    def test_startup_failure_releases_guard_on_acquiring_thread(self):
        events = []
        owner = threading.get_ident()

        class ThreadRecordingGuard(RecordingGuard):
            def acquire(self):
                super().acquire()
                self.owner = threading.get_ident()
                return self
            def close(self):
                if threading.get_ident() != self.owner:
                    raise RuntimeError("wrong cleanup thread")
                super().close()
                events.append(("release_thread", threading.get_ident()))

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: ThreadRecordingGuard(events, "host-startup-owner-thread"),
            ui_start=lambda: (_ for _ in ()).throw(RuntimeError("startup fault")),
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()
        self.assertEqual(host.state, HostState.FAILED)
        self.assertIn(("release_thread", owner), events)
        self.assertIsNone(host.guard)

    def test_context_manager_releases_guard_on_owner_thread(self):
        events = []
        owner = threading.get_ident()

        class ThreadRecordingGuard(RecordingGuard):
            def acquire(self):
                super().acquire()
                self.owner = threading.get_ident()
                return self
            def close(self):
                if threading.get_ident() != self.owner:
                    raise RuntimeError("wrong context cleanup thread")
                super().close()
                events.append(("release_thread", threading.get_ident()))

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: ThreadRecordingGuard(events, "host-context-owner-thread"),
        )
        with host as entered:
            self.assertIs(entered, host)
            self.assertEqual(host.state, HostState.READY)
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertIn(("release_thread", owner), events)

    def test_startup_sequence_recovers_before_ui_and_worker_activation(self):
        operation_id = self.make_unresolved()
        events = []
        coordinator = ConcurrencyCoordinator()

        def bootstrap_factory(path, target_coordinator):
            events.append("recovery")
            return RecoveryBootstrap.from_path(path, target_coordinator)

        def ui_start():
            events.append("ui_start")
            self.assertEqual(len(coordinator.snapshot()["quarantined_resources"]), 1)

        def worker_start():
            events.append("worker_start")
            self.assertEqual(len(coordinator.snapshot()["quarantined_resources"]), 1)

        host = ApplicationHost(
            self.path, coordinator=coordinator,
            guard_factory=lambda: RecordingGuard(events),
            bootstrap_factory=bootstrap_factory,
            ui_start=ui_start, worker_start=worker_start,
            ui_stop=lambda: events.append("ui_stop"),
            worker_stop=lambda: events.append("worker_stop"),
        ).start()

        self.assertEqual(events, ["guard_acquire", "recovery", "ui_start", "worker_start"])
        self.assertEqual(host.restored_operations, (operation_id,))
        self.assertTrue(host.is_ready)
        self.assertEqual(host.state, HostState.READY)
        host.shutdown()
        self.assertEqual(events[-3:], ["worker_stop", "ui_stop", "guard_release"])
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertFalse(host.ui_active)
        self.assertFalse(host.worker_active)

    def test_corrupt_journal_prevents_ui_and_worker_and_releases_guard(self):
        self.path.write_bytes(b"corrupt journal")
        events = []
        coordinator = ConcurrencyCoordinator()
        host = ApplicationHost(
            self.path, coordinator=coordinator,
            guard_factory=lambda: RecordingGuard(events),
            ui_start=lambda: events.append("ui_start"),
            worker_start=lambda: events.append("worker_start"),
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()
        self.assertEqual(events, ["guard_acquire", "guard_release"])
        self.assertEqual(host.state, HostState.FAILED)
        self.assertFalse(host.ui_active)
        self.assertFalse(host.worker_active)
        self.assertTrue(coordinator.snapshot()["safe_mode"])
        with self.assertRaises(CoordinatorSafeMode):
            coordinator.acquire(uuid4(), [BranchResource("repo:any", "main")])

    def test_guard_contention_stops_before_database_or_ui(self):
        events = []
        first = RecordingGuard(events, "contended-host").acquire()
        self.addCleanup(first.close)
        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "contended-host"),
            ui_start=lambda: events.append("ui_start"),
            worker_start=lambda: events.append("worker_start"),
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()
        self.assertEqual(events, ["guard_acquire"])
        self.assertFalse(self.path.exists())
        self.assertEqual(host.state, HostState.FAILED)
        self.assertIsNone(host.guard)

    def test_worker_start_failure_stops_ui_and_releases_guard(self):
        events = []
        coordinator = ConcurrencyCoordinator()

        def fail_worker():
            events.append("worker_start")
            raise RuntimeError("worker failed")

        host = ApplicationHost(
            self.path, coordinator=coordinator,
            guard_factory=lambda: RecordingGuard(events),
            ui_start=lambda: events.append("ui_start"),
            worker_start=fail_worker,
            ui_stop=lambda: events.append("ui_stop"),
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()
        self.assertEqual(
            events,
            ["guard_acquire", "ui_start", "worker_start", "ui_stop", "guard_release"],
        )
        self.assertFalse(host.ui_active)
        self.assertFalse(host.worker_active)
        self.assertTrue(coordinator.snapshot()["safe_mode"])

    def test_shutdown_quarantines_active_coordinator_lease(self):
        events = []
        coordinator = ConcurrencyCoordinator()
        host = ApplicationHost(
            self.path, coordinator=coordinator,
            guard_factory=lambda: RecordingGuard(events),
        ).start()
        resource = BranchResource("repo:active", "main")
        coordinator.acquire(uuid4(), [resource])
        host.shutdown()
        snapshot = coordinator.snapshot()
        # Keep the active lease ownership as an additional fail-safe while
        # the coordinator is closing; the process is not allowed to grant work.
        self.assertEqual(snapshot["active_leases"], 1)
        self.assertTrue(snapshot["closing"])
        self.assertIn(resource, snapshot["quarantined_resources"])
        self.assertEqual(events[-1], "guard_release")

    def test_component_stop_failure_retains_guard_and_retries_component_cleanup(self):
        events = []
        attempts = []

        def fail_ui_once():
            attempts.append("stop")
            if len(attempts) == 1:
                raise RuntimeError("injected UI stop failure")
            events.append("ui_stopped")

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-ui-stop-failure"),
            ui_start=lambda: events.append("ui_started"),
            ui_stop=fail_ui_once,
        ).start()
        guard = host.guard
        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()
        self.assertEqual(host.state, HostState.STOPPING)
        self.assertTrue(host.ui_active)
        self.assertIs(host.guard, guard)
        self.assertTrue(guard.is_held)

        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertFalse(host.ui_active)
        self.assertIsNone(host.guard)
        self.assertFalse(guard.is_held)
        self.assertEqual(attempts, ["stop", "stop"])

    def test_startup_cleanup_failure_keeps_guard_until_shutdown_retry(self):
        events = []
        stop_attempts = []

        def fail_worker_start():
            events.append("worker_start")
            raise RuntimeError("injected worker start failure")

        def fail_worker_stop_once():
            stop_attempts.append("stop")
            if len(stop_attempts) == 1:
                raise RuntimeError("injected worker stop failure")
            events.append("worker_stopped")

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-start-cleanup-failure"),
            worker_start=fail_worker_start,
            worker_stop=fail_worker_stop_once,
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()
        guard = host.guard
        self.assertIsNotNone(guard)
        self.assertTrue(guard.is_held)
        self.assertTrue(host.worker_active)
        self.assertEqual(host.state, HostState.FAILED)

        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertFalse(host.worker_active)
        self.assertIsNone(host.guard)
        self.assertFalse(guard.is_held)
        self.assertEqual(stop_attempts, ["stop", "stop"])

    def test_startup_checkpoint_failure_retains_guard_until_shutdown_retry(self):
        events = []
        checkpoint_attempts = []

        def bootstrap_factory(path, coordinator):
            bootstrap = RecoveryBootstrap.from_path(path, coordinator)
            original = bootstrap.journal.checkpoint

            def fail_once():
                checkpoint_attempts.append("attempt")
                if len(checkpoint_attempts) == 1:
                    raise RuntimeError("injected startup cleanup checkpoint failure")
                return original()

            bootstrap.journal.checkpoint = fail_once
            return bootstrap

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-start-checkpoint-failure"),
            bootstrap_factory=bootstrap_factory,
            worker_start=lambda: (_ for _ in ()).throw(RuntimeError("worker start failed")),
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()

        guard = host.guard
        self.assertIsNotNone(guard)
        self.assertTrue(guard.is_held)
        self.assertEqual(host.state, HostState.FAILED)
        self.assertEqual(host.startup_cleanup_errors, ("RuntimeError",))
        self.assertEqual(events, ["guard_acquire"])

        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)
        self.assertIsNone(host.guard)
        self.assertEqual(len(checkpoint_attempts), 2)
        self.assertEqual(events[-1], "guard_release")

    def test_checkpoint_failure_retains_guard_and_retry_completes_shutdown(self):
        events = []
        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-checkpoint-failure"),
        ).start()
        guard = host.guard
        original_checkpoint = host.journal.checkpoint
        attempts = []

        def fail_once():
            attempts.append("failed")
            if len(attempts) == 1:
                raise RuntimeError("injected WAL checkpoint failure")
            return original_checkpoint()

        host.journal.checkpoint = fail_once
        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()
        self.assertEqual(host.state, HostState.STOPPING)
        self.assertIs(host.guard, guard)
        self.assertTrue(guard.is_held)
        self.assertTrue(host.coordinator.snapshot()["safe_mode"])
        self.assertEqual(events, ["guard_acquire"])

        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertIsNone(host.guard)
        self.assertFalse(guard.is_held)
        self.assertEqual(attempts, ["failed", "failed"])

    def test_guard_close_partial_release_keeps_unknown_handle_until_retry(self):
        events = []
        close_attempts = []
        name = "host-guard-partial-release"

        class ReleaseThenRaiseBackend:
            def __init__(self, mutex_name):
                if mutex_name in _ACTIVE:
                    raise InstanceAlreadyRunning(mutex_name)
                self.name = mutex_name
                self.released = False
                _ACTIVE.add(mutex_name)

            def close(self):
                close_attempts.append("close")
                if not self.released:
                    _ACTIVE.discard(self.name)
                    self.released = True
                    raise OSError("injected close failure after release")
                # Idempotent retry only completes the old backend cleanup.

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: SingleInstanceGuard(
                name, backend_factory=ReleaseThenRaiseBackend
            ),
        ).start()
        guard = host.guard
        journal = host.journal
        checkpoint_calls = []
        quarantine_calls = []
        original_checkpoint = journal.checkpoint
        original_quarantine = host.coordinator.quarantine_unresolved_on_shutdown

        def counted_checkpoint():
            checkpoint_calls.append("checkpoint")
            return original_checkpoint()

        def counted_quarantine(reason):
            quarantine_calls.append(reason)
            return original_quarantine(reason)

        journal.checkpoint = counted_checkpoint
        host.coordinator.quarantine_unresolved_on_shutdown = counted_quarantine

        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()

        self.assertEqual(host.state, HostState.STOPPING)
        self.assertIs(host.guard, guard)
        self.assertIs(host.journal, journal)
        self.assertEqual(guard.ownership_state, "UNKNOWN")
        self.assertTrue(guard.is_held)
        self.assertNotIn(name, _ACTIVE)
        self.assertEqual(close_attempts, ["close"])
        self.assertEqual(checkpoint_calls, ["checkpoint"])
        self.assertEqual(len(quarantine_calls), 1)

        # ReleaseMutex already succeeded before CloseHandle failed. A second
        # process may therefore acquire the mutex. It may open the same journal;
        # the old host's retry must perform handle cleanup only, with no further
        # journal/coordinator activity and no second ReleaseMutex.
        competitor = ApplicationHost(
            self.path,
            guard_factory=lambda: SingleInstanceGuard(
                name, backend_factory=FakeMutexBackend
            ),
        ).start()
        self.assertTrue(competitor.is_ready)
        self.assertIn(name, _ACTIVE)
        host.shutdown()

        self.assertEqual(host.state, HostState.STOPPED)
        self.assertIsNone(host.guard)
        self.assertIs(host.journal, journal)
        self.assertEqual(close_attempts, ["close", "close"])
        self.assertEqual(checkpoint_calls, ["checkpoint"])
        self.assertEqual(len(quarantine_calls), 1)
        self.assertTrue(competitor.guard.is_held)
        self.assertIn(name, _ACTIVE)
        competitor.shutdown()

    def test_shutdown_retries_only_incomplete_phases_after_combined_failures(self):
        events = []
        class FailOnceQueue:
            def __init__(self):
                self.attempts = 0
            def close(self):
                self.attempts += 1
                events.append("queue_close")
                if self.attempts == 1:
                    raise RuntimeError("queue close injected")

        queue = FailOnceQueue()
        worker_attempts = []
        def stop_worker():
            worker_attempts.append("stop")
            if len(worker_attempts) == 1:
                raise RuntimeError("worker component injected")
            events.append("worker_stopped")

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-combined-shutdown-failure"),
            job_queue=queue,
            worker_stop=stop_worker,
            ui_stop=lambda: events.append("ui_stopped"),
        ).start()
        guard = host.guard
        checkpoint_attempts = []
        original_checkpoint = host.journal.checkpoint
        def checkpoint():
            checkpoint_attempts.append("checkpoint")
            return original_checkpoint()
        host.journal.checkpoint = checkpoint

        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()
        self.assertEqual(host.state, HostState.STOPPING)
        self.assertTrue(guard.is_held)
        self.assertEqual(queue.attempts, 1)
        self.assertEqual(worker_attempts, ["stop"])
        self.assertEqual(events.count("ui_stopped"), 1)
        self.assertEqual(checkpoint_attempts, [])

        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertFalse(guard.is_held)
        self.assertEqual(queue.attempts, 2)
        self.assertEqual(worker_attempts, ["stop", "stop"])
        self.assertEqual(events.count("ui_stopped"), 1)
        self.assertEqual(checkpoint_attempts, ["checkpoint"])
        host.shutdown()
        self.assertEqual(queue.attempts, 2)
        self.assertEqual(worker_attempts, ["stop", "stop"])
        self.assertEqual(checkpoint_attempts, ["checkpoint"])

    def test_host_stops_admitting_jobs_when_coordinator_enters_safe_mode(self):
        events = []
        coordinator = ConcurrencyCoordinator()
        host = ApplicationHost(
            self.path,
            coordinator=coordinator,
            guard_factory=lambda: RecordingGuard(events, "host-runtime-safe-mode"),
        ).start()
        self.assertTrue(host.is_ready)
        coordinator.enter_safe_mode("injected durable journal failure")
        self.assertFalse(host.is_ready)
        with self.assertRaises(HostJobRejected):
            host.submit_job(lambda: events.append("must_not_enqueue"))
        self.assertEqual(events, ["guard_acquire"])
        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)

    def test_shutdown_before_start_is_safe_and_idempotent(self):
        host = ApplicationHost(self.path)
        host.shutdown()
        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertFalse(self.path.exists())


    def test_job_submission_is_rejected_until_ready_and_after_shutdown_begins(self):
        events = []
        host_ref = {}

        def worker_start():
            events.append("worker_start")
            with self.assertRaises(HostJobRejected):
                host_ref["host"].submit_job(lambda: events.append("too_early"))

        def worker_stop():
            events.append("worker_stop")
            with self.assertRaises(HostJobRejected):
                host_ref["host"].submit_job(lambda: events.append("too_late"))

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-job-gate"),
            worker_start=worker_start,
            worker_stop=worker_stop,
        )
        host_ref["host"] = host
        host.start()
        self.assertTrue(host.is_ready)
        self.assertEqual(events, ["guard_acquire", "worker_start"])
        self.assertEqual(host.submit_job(lambda value: value + 1, 40), 41)
        host.shutdown()
        self.assertEqual(events[-2:], ["worker_stop", "guard_release"])
        self.assertFalse(host.is_ready)
        with self.assertRaises(HostJobRejected):
            host.submit_job(lambda: None)

    def test_migration_or_bootstrap_failure_is_fail_closed(self):
        events = []
        coordinator = ConcurrencyCoordinator()

        def fail_bootstrap(path, target_coordinator):
            events.append("bootstrap")
            raise RuntimeError("injected migration failure")

        host = ApplicationHost(
            self.path,
            coordinator=coordinator,
            guard_factory=lambda: RecordingGuard(events, "host-migration-failure"),
            bootstrap_factory=fail_bootstrap,
            ui_start=lambda: events.append("ui_start"),
            worker_start=lambda: events.append("worker_start"),
        )
        with self.assertRaises(ApplicationStartupError):
            host.start()
        self.assertEqual(events, ["guard_acquire", "bootstrap", "guard_release"])
        self.assertEqual(host.state, HostState.FAILED)
        self.assertFalse(host.is_ready)
        self.assertTrue(coordinator.snapshot()["safe_mode"])
        with self.assertRaises(CoordinatorSafeMode):
            coordinator.acquire(uuid4(), [BranchResource("repo:migration", "main")])


    def test_shutdown_waits_for_in_progress_job_handoff_then_closes_gate(self):
        events = []
        host_ref = {}
        handoff_entered = threading.Event()
        allow_handoff_return = threading.Event()
        shutdown_started = threading.Event()
        submit_results = []
        submit_errors = []

        def worker_stop():
            events.append(("worker_stop", host_ref["host"].state))

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-submit-shutdown-race"),
            worker_stop=worker_stop,
        )
        host_ref["host"] = host
        host.start()

        def handoff():
            handoff_entered.set()
            if not allow_handoff_return.wait(2):
                raise TimeoutError("handoff test timed out")
            return "enqueued"

        def submit_thread():
            try:
                submit_results.append(host.submit_job(handoff))
            except Exception as exc:
                submit_errors.append(exc)

        def shutdown_thread():
            shutdown_started.set()
            host.shutdown()

        submitter = threading.Thread(target=submit_thread)
        submitter.start()
        self.assertTrue(handoff_entered.wait(2))

        stopper = threading.Thread(target=shutdown_thread)
        stopper.start()
        self.assertTrue(shutdown_started.wait(2))
        # submit_job owns the lifecycle lock until handoff returns, so the
        # STOPPING transition cannot overtake a submission already in progress.
        self.assertEqual(host.state, HostState.READY)

        allow_handoff_return.set()
        submitter.join(2)
        stopper.join(2)
        self.assertFalse(submitter.is_alive())
        self.assertFalse(stopper.is_alive())
        self.assertEqual(submit_errors, [])
        self.assertEqual(submit_results, ["enqueued"])
        self.assertEqual(events[-2][0], "worker_stop")
        self.assertEqual(events[-2][1], HostState.STOPPING)
        self.assertEqual(host.state, HostState.STOPPED)
        with self.assertRaises(HostJobRejected):
            host.submit_job(lambda: None)


    def test_guard_release_dispatcher_marshals_background_shutdown_to_owner_thread(self):
        import queue
        events = []
        pending = queue.Queue()
        shutdown_errors = []
        owner_thread_id = threading.get_ident()

        def dispatcher(callback, timeout):
            self.assertGreater(timeout, 0)
            completed = threading.Event()
            pending.put((callback, completed))
            if not completed.wait(timeout):
                raise TimeoutError("owner thread dispatch timed out")

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-dispatched-release"),
            guard_release_dispatcher=dispatcher,
        ).start()

        def stop():
            try:
                host.shutdown()
            except Exception as exc:
                shutdown_errors.append(exc)

        thread = threading.Thread(target=stop)
        thread.start()
        callback, completed = pending.get(timeout=2)
        self.assertEqual(threading.get_ident(), owner_thread_id)
        callback()
        completed.set()
        thread.join(2)

        self.assertFalse(thread.is_alive())
        self.assertEqual(shutdown_errors, [])
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertEqual(events[-1], "guard_release")

    def test_wrong_thread_dispatch_is_rejected_and_guard_is_retained(self):
        events = []
        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-wrong-thread-dispatch"),
            guard_release_dispatcher=lambda callback, timeout: self._run_callback_on_thread(callback),
        ).start()
        guard = host.guard
        journal = host.journal

        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()
        self.assertEqual(host.state, HostState.STOPPING)
        self.assertIs(host.guard, guard)
        self.assertIs(host.journal, journal)
        self.assertTrue(guard.is_held)
        self.assertEqual(events.count("guard_release"), 0)

    @staticmethod
    def _run_callback_on_thread(callback):
        errors = []
        thread = threading.Thread(target=lambda: ApplicationHostTests._capture_callback(callback, errors))
        thread.start()
        thread.join(2)
        if errors:
            raise errors[0]

    @staticmethod
    def _capture_callback(callback, errors):
        try:
            callback()
        except Exception as exc:
            errors.append(exc)

    def test_cancelled_callback_cannot_release_guard_late(self):
        events = []
        callbacks = []
        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-late-callback"),
            guard_release_dispatcher=lambda callback, timeout: callbacks.append(callback),
        ).start()
        guard = host.guard
        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()
        self.assertEqual(host.state, HostState.STOPPING)
        with self.assertRaisesRegex(RuntimeError, "dibatalkan"):
            callbacks[0]()
        self.assertTrue(guard.is_held)
        self.assertEqual(events.count("guard_release"), 0)

        host.guard_release_dispatcher = lambda callback, timeout: callback()
        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertEqual(events.count("guard_release"), 1)

    def test_duplicate_callback_is_one_shot_and_completion_wins_dispatch_timeout(self):
        events = []
        duplicate_errors = []
        def dispatcher(callback, timeout):
            callback()
            try:
                callback()
            except Exception as exc:
                duplicate_errors.append(exc)
            raise TimeoutError("dispatcher reported timeout after callback completion")

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-duplicate-callback"),
            guard_release_dispatcher=dispatcher,
        ).start()
        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertEqual(events.count("guard_release"), 1)
        self.assertEqual(len(duplicate_errors), 1)
        self.assertIsInstance(duplicate_errors[0], RuntimeError)


    def test_guard_dispatch_timeout_retains_guard_and_journal_until_retry(self):
        events = []
        dispatch_attempts = []

        def dispatcher(callback, timeout):
            dispatch_attempts.append(timeout)
            raise TimeoutError("owner thread did not accept dispatch")

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-dispatch-timeout"),
            guard_release_dispatcher=dispatcher,
        ).start()
        guard = host.guard
        journal = host.journal

        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown(timeout_seconds=1)

        self.assertEqual(host.state, HostState.STOPPING)
        self.assertIs(host.guard, guard)
        self.assertIs(host.journal, journal)
        self.assertTrue(guard.is_held)
        self.assertEqual(events.count("guard_release"), 0)
        self.assertEqual(len(dispatch_attempts), 1)

        host.guard_release_dispatcher = lambda callback, timeout: callback()
        host.shutdown(timeout_seconds=1)
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertIsNone(host.guard)
        self.assertIs(host.journal, journal)
        self.assertEqual(events.count("guard_release"), 1)

    def test_guard_dispatch_callback_failure_is_retryable_and_keeps_same_guard(self):
        events = []
        attempts = []

        def dispatcher(callback, timeout):
            attempts.append(timeout)
            if len(attempts) == 1:
                raise RuntimeError("owner callback failed")
            callback()

        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-dispatch-callback-failure"),
            guard_release_dispatcher=dispatcher,
        ).start()
        guard = host.guard
        journal = host.journal

        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()
        self.assertEqual(host.state, HostState.STOPPING)
        self.assertIs(host.guard, guard)
        self.assertIs(host.journal, journal)
        self.assertTrue(guard.is_held)

        host.shutdown()
        self.assertEqual(host.state, HostState.STOPPED)
        self.assertIsNone(host.guard)
        self.assertIs(host.journal, journal)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(events.count("guard_release"), 1)


    def test_guard_dispatcher_return_without_callback_is_not_treated_as_release(self):
        events = []
        host = ApplicationHost(
            self.path,
            guard_factory=lambda: RecordingGuard(events, "host-dispatch-no-callback"),
            guard_release_dispatcher=lambda callback, timeout: None,
        ).start()
        guard = host.guard
        journal = host.journal

        with self.assertRaisesRegex(RuntimeError, "belum aman"):
            host.shutdown()

        self.assertEqual(host.state, HostState.STOPPING)
        self.assertIs(host.guard, guard)
        self.assertIs(host.journal, journal)
        self.assertTrue(guard.is_held)
        self.assertEqual(events.count("guard_release"), 0)




if __name__ == "__main__":
    unittest.main()
