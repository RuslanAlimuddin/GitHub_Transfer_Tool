"""Fail-closed application lifecycle host for the local/mock-only V9 engine."""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from threading import Lock, RLock, get_ident
from typing import Callable

from .concurrency import ConcurrencyCoordinator
from .instance_guard import SingleInstanceGuard
from .recovery_bootstrap import RecoveryBootstrap, RecoveryStartupError
from .recovery_journal import SQLiteRecoveryJournal
from .worker_executor import ShutdownDeadline, ShutdownDeadlineExceeded, WorkerExecutor


class HostState(str, Enum):
    NEW = "new"
    STARTING = "starting"
    READY = "ready"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class ApplicationStartupError(RuntimeError):
    """The host could not complete its fail-closed startup sequence."""


class HostJobRejected(RuntimeError):
    """A job submission was attempted outside the host READY window."""


class ApplicationHost:
    """Owns startup ordering, activation gates, and process-level resource cleanup.

    Startup order:
      1. acquire the per-user process guard;
      2. open/migrate the SQLite journal;
      3. validate and restore unresolved-operation quarantine;
      4. start the UI;
      5. start the worker.
    No UI/worker callback runs before durable recovery has completed.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        coordinator: ConcurrencyCoordinator | None = None,
        guard_factory: Callable[[], SingleInstanceGuard] | None = None,
        bootstrap_factory: Callable[[str | Path, ConcurrencyCoordinator], RecoveryBootstrap] | None = None,
        ui_start: Callable[[], object] | None = None,
        worker_start: Callable[[], object] | None = None,
        ui_stop: Callable[[], object] | None = None,
        worker_stop: Callable[[], object] | None = None,
        job_queue=None,
        worker_executor: WorkerExecutor | None = None,
        guard_release_dispatcher: Callable[[Callable[[], object], float], object] | None = None,
        guard_acquire_dispatcher: Callable[[Callable[[], object], float], object] | None = None,
        shutdown_timeout_seconds: float = 5.0,
        retention_days: int = 90,
    ):
        if isinstance(retention_days, bool) or not isinstance(retention_days, int) or retention_days < 1:
            raise ValueError("retention_days harus bilangan bulat >= 1.")
        self.database_path = Path(database_path).expanduser().resolve()
        self.coordinator = coordinator or ConcurrencyCoordinator()
        self._guard_factory = guard_factory or SingleInstanceGuard
        self._bootstrap_factory = bootstrap_factory or (
            lambda path, coordinator: RecoveryBootstrap.from_path(path, coordinator)
        )
        self._ui_start = ui_start or (lambda: None)
        self._worker_start = worker_start or (lambda: None)
        self._ui_stop = ui_stop or (lambda: None)
        self._worker_stop = worker_stop or (lambda: None)
        if job_queue is not None and not callable(getattr(job_queue, "close", None)):
            raise TypeError("job_queue harus menyediakan close().")
        from math import isfinite
        if isinstance(shutdown_timeout_seconds, bool) or not isinstance(shutdown_timeout_seconds, (int, float)) or not isfinite(float(shutdown_timeout_seconds)) or shutdown_timeout_seconds <= 0:
            raise ValueError("shutdown_timeout_seconds harus finite dan positif.")
        if worker_executor is not None and worker_executor.queue is not job_queue:
            raise ValueError("worker_executor harus memakai job_queue yang sama dengan host.")
        self.job_queue = job_queue
        self.worker_executor = worker_executor
        if guard_release_dispatcher is not None and not callable(guard_release_dispatcher):
            raise TypeError("guard_release_dispatcher harus callable.")
        if guard_acquire_dispatcher is not None and not callable(guard_acquire_dispatcher):
            raise TypeError("guard_acquire_dispatcher harus callable.")
        self.guard_release_dispatcher = guard_release_dispatcher
        self.guard_acquire_dispatcher = guard_acquire_dispatcher
        self.guard_owner_thread_id: int | None = None
        self.shutdown_timeout_seconds = float(shutdown_timeout_seconds)
        self.retention_days = retention_days
        self.state = HostState.NEW
        self.guard = None
        self._guard_acquired = False
        self._guard_owner_thread_id = None
        self.journal: SQLiteRecoveryJournal | None = None
        self.bootstrap: RecoveryBootstrap | None = None
        self.restored_operations = ()
        self.ui_active = False
        self.worker_active = False
        self.failure_reason: str | None = None
        self.startup_cleanup_errors: tuple[str, ...] = ()
        self._lifecycle_lock = RLock()
        self._accepting_jobs = False
        self._job_queue_closed = job_queue is None
        self._shutdown_quarantine_complete = False
        self._shutdown_checkpoint_complete = False

    @property
    def is_ready(self) -> bool:
        snapshot = self.coordinator.snapshot()
        return (
            self.state is HostState.READY
            and self.ui_active
            and self.worker_active
            and not snapshot["safe_mode"]
            and not snapshot["closing"]
        )

    def submit_job(self, submitter: Callable, *args, **kwargs):
        """Atomically admit a worker submission only while the host is READY.

        The submitter should enqueue/hand off work and return promptly; it must
        not be used as a long-running execution wrapper.
        """
        if not callable(submitter):
            raise TypeError("submitter harus callable.")
        with self._lifecycle_lock:
            if not self._accepting_jobs or not self.is_ready:
                raise HostJobRejected(
                    "Pekerjaan ditolak: ApplicationHost belum READY atau sedang shutdown."
                )
            # Keep admission and the STOPPING transition serialized. A shutdown
            # cannot close the gate between this check and the submitter call.
            return submitter(*args, **kwargs)

    def begin_shutdown(self) -> None:
        """Close host job admission before asking the coordinator to stop.

        The local gate is closed first and remains closed even if coordinator
        admission closure raises, so a partial failure cannot admit new jobs.
        """
        with self._lifecycle_lock:
            self._accepting_jobs = False
        self.coordinator.begin_shutdown()

    def start(self) -> "ApplicationHost":
        if self.state is not HostState.NEW:
            raise ApplicationStartupError("ApplicationHost hanya dapat dimulai satu kali.")
        self.state = HostState.STARTING
        try:
            # The mutex is acquired before opening the database to prevent two
            # V9 processes from migrating, restoring, or pruning concurrently.
            self.guard = self._guard_factory()
            if self.guard_acquire_dispatcher is None:
                self.guard.acquire()
            else:
                self.guard_acquire_dispatcher(self.guard.acquire, self.shutdown_timeout_seconds)
            self._guard_acquired = True
            registered_owner = getattr(self.guard, "owner_thread_id", None)
            dispatcher_owner = self.guard_owner_thread_id or getattr(self.guard_acquire_dispatcher, "owner_thread_id", None)
            self._guard_owner_thread_id = registered_owner or dispatcher_owner or get_ident()
            registered_owner = getattr(self.guard, "owner_thread_id", None)
            if registered_owner is not None and registered_owner != self._guard_owner_thread_id:
                raise RuntimeError("Registrasi owner thread guard tidak cocok dengan thread acquire.")

            self.bootstrap = self._bootstrap_factory(self.database_path, self.coordinator)
            self.journal = self.bootstrap.journal
            self.restored_operations = self.bootstrap.initialize()

            # Retention is deliberately after integrity validation and recovery.
            self.journal.prune_terminal_history(older_than_days=self.retention_days)

            # Mark activation as attempted before invoking callbacks so a
            # partially-started component still receives its stop callback.
            self.ui_active = True
            self._ui_start()
            self.worker_active = True
            self._worker_start()
            if self.worker_executor is not None:
                self.worker_executor.start()
            with self._lifecycle_lock:
                self.state = HostState.READY
                self._accepting_jobs = True
            return self
        except Exception as exc:
            with self._lifecycle_lock:
                self._accepting_jobs = False
            self.failure_reason = type(exc).__name__ + ": " + str(exc)
            self.coordinator.enter_safe_mode("Application startup gagal: " + type(exc).__name__)
            cleanup_errors = []
            try:
                self._close_job_queue()
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
            try:
                if self.worker_executor is not None and self.worker_executor.is_started:
                    self.worker_executor.stop(ShutdownDeadline.after(self.shutdown_timeout_seconds))
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
            try:
                self._stop_activated_components()
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
            try:
                self._checkpoint_journal()
            except Exception as cleanup_exc:
                cleanup_errors.append(cleanup_exc)
            # The process guard protects journal ownership as well as live
            # workers. Any failed cleanup phase, including checkpoint, keeps
            # the guard handle for an explicit shutdown retry.
            components_stopped = not self.worker_active and not self.ui_active
            workers_stopped = self.worker_executor is None or not self.worker_executor.alive_workers
            if components_stopped and workers_stopped and not cleanup_errors:
                try:
                    self._release_guard()
                except Exception as cleanup_exc:
                    cleanup_errors.append(cleanup_exc)
            self.startup_cleanup_errors = tuple(type(item).__name__ for item in cleanup_errors)
            with self._lifecycle_lock:
                self.state = HostState.FAILED
            raise ApplicationStartupError(
                "Startup V9 gagal; UI/worker mutasi tidak diizinkan."
            ) from exc

    def _stop_activated_components(self, *, stop_worker: bool = True) -> None:
        # Attempt every independently safe component callback even if another fails.
        errors = []
        if stop_worker and self.worker_active:
            try:
                self._worker_stop()
            except Exception as exc:
                errors.append(exc)
            else:
                self.worker_active = False
        if self.ui_active:
            try:
                self._ui_stop()
            except Exception as exc:
                errors.append(exc)
            else:
                self.ui_active = False
        if errors:
            raise RuntimeError("Komponen UI/worker gagal dihentikan seluruhnya.") from errors[0]

    def _checkpoint_journal(self) -> None:
        if self.journal is not None:
            self.journal.checkpoint()
        self._shutdown_checkpoint_complete = True

    def _close_job_queue(self) -> None:
        if self._job_queue_closed:
            return
        if self.job_queue is not None:
            self.job_queue.close()
        self._job_queue_closed = True

    def _release_guard(self, deadline: ShutdownDeadline | None = None) -> None:
        guard = self.guard
        if guard is not None:
            # A failed acquire never owns the OS mutex. Do not call close on an
            # unowned guard: injected/native backends may treat that as invalid.
            # Retain acquired ownership if close fails so shutdown can retry.
            if self._guard_acquired:
                owner_thread_id = self._guard_owner_thread_id
                if owner_thread_id is None:
                    raise RuntimeError("Identitas owner thread guard tidak tersedia.")
                if self.guard_release_dispatcher is None:
                    # The backend is authoritative when no dispatcher exists.
                    # Native Windows backend enforces its own owner-thread rule;
                    # portable/injected guards may intentionally be thread-safe.
                    guard.close()
                else:
                    timeout = deadline.remaining() if deadline is not None else self.shutdown_timeout_seconds
                    if timeout <= 0:
                        raise TimeoutError("Waktu dispatch guard habis; guard dipertahankan.")

                    # One-shot callback state machine. Identity is checked at
                    # delivery time, not inferred from dispatcher registration.
                    # The lock serializes callback completion against dispatcher
                    # return/timeout handling; late and duplicate delivery cannot
                    # invoke guard.close() a second time.
                    callback_lock = Lock()
                    callback_state = {"state": "PENDING", "error": None}
                    registered_owner = getattr(guard, "owner_thread_id", None)
                    expected_owner = registered_owner if registered_owner is not None else (self.guard_owner_thread_id or owner_thread_id)

                    def release_on_owner_thread():
                        with callback_lock:
                            if callback_state["state"] != "PENDING":
                                raise RuntimeError("Callback guard sudah dibatalkan atau digunakan.")
                            if get_ident() != expected_owner:
                                raise RuntimeError("Dispatcher mengirim callback ke thread yang salah.")
                            callback_state["state"] = "RUNNING"
                            try:
                                guard.close()
                            except BaseException as exc:
                                callback_state["error"] = exc
                                callback_state["state"] = "FAILED"
                                raise
                            callback_state["state"] = "COMPLETED"

                    try:
                        self.guard_release_dispatcher(release_on_owner_thread, timeout)
                    except BaseException:
                        with callback_lock:
                            state = callback_state["state"]
                            if state == "COMPLETED":
                                # The owner-thread release completed; a dispatcher
                                # timeout/exception reported afterward is stale.
                                pass
                            elif state == "PENDING":
                                callback_state["state"] = "CANCELLED"
                                raise
                            elif state == "FAILED":
                                raise callback_state["error"]
                            else:
                                # A synchronous dispatcher must not return while
                                # the callback is running. The lock ensures this
                                # branch is observed only after its terminal state.
                                raise RuntimeError("Dispatcher mengembalikan kontrol sebelum callback selesai.")
                    else:
                        with callback_lock:
                            state = callback_state["state"]
                            if state == "PENDING":
                                callback_state["state"] = "CANCELLED"
                                raise RuntimeError("Dispatcher kembali tanpa menjalankan callback guard.")
                            if state == "FAILED":
                                raise callback_state["error"]
                            if state != "COMPLETED":
                                raise RuntimeError("Status callback guard tidak terminal.")
            self.guard = None
            self._guard_acquired = False
            self._guard_owner_thread_id = None

    def shutdown(
        self,
        timeout_seconds=None,
        *,
        deadline: ShutdownDeadline | None = None,
    ) -> None:
        """Stop the host using the caller's absolute deadline when supplied.

        ``timeout_seconds`` remains for backwards compatibility. Coordinators
        that already own a deadline must pass that exact object via ``deadline``
        so no relative budget is recreated between shutdown phases.
        """
        if deadline is not None and timeout_seconds is not None:
            raise ValueError("Gunakan deadline atau timeout_seconds, bukan keduanya.")
        if deadline is not None and not isinstance(deadline, ShutdownDeadline):
            raise TypeError("deadline harus ShutdownDeadline.")
        if self.state is HostState.STOPPED:
            return
        if self.state is HostState.NEW:
            self.state = HostState.STOPPED
            return
        if deadline is None:
            timeout = self.shutdown_timeout_seconds if timeout_seconds is None else timeout_seconds
            deadline = ShutdownDeadline.after(timeout)
        self.shutdown_deadline = deadline
        deadline_exceeded = False
        with self._lifecycle_lock:
            self._accepting_jobs = False
            self.state = HostState.STOPPING
        errors = []
        # Successful phases are remembered; failed phases remain retryable.
        if not self._job_queue_closed:
            try:
                self._close_job_queue()
            except Exception as exc:
                errors.append(exc)

        try:
            self.coordinator.begin_shutdown()
        except Exception as exc:
            errors.append(exc)

        workers_stopped = self.worker_executor is None or not self.worker_executor.alive_workers
        if self.worker_executor is not None and self.worker_executor.is_started:
            try:
                self.worker_executor.stop(deadline)
            except Exception as exc:
                errors.append(exc)
            workers_stopped = not self.worker_executor.alive_workers

        # UI cleanup is independent after a worker timeout. Defer the worker
        # component callback until executor threads have actually exited.
        if not deadline.expired:
            try:
                self._stop_activated_components(stop_worker=workers_stopped)
            except Exception as exc:
                errors.append(exc)

        if workers_stopped and not deadline.expired:
            if not self._shutdown_quarantine_complete:
                try:
                    self.coordinator.quarantine_unresolved_on_shutdown("application_shutdown")
                    self._shutdown_quarantine_complete = True
                except Exception as exc:
                    errors.append(exc)
            components_stopped = not self.worker_active and not self.ui_active
            if components_stopped and not self._shutdown_checkpoint_complete:
                try:
                    self._checkpoint_journal()
                    self._shutdown_checkpoint_complete = True
                except Exception as exc:
                    errors.append(exc)
                    self.coordinator.enter_safe_mode(
                        "Shutdown journal checkpoint failed: " + type(exc).__name__
                    )

        workers_stopped = self.worker_executor is None or not self.worker_executor.alive_workers
        components_stopped = not self.worker_active and not self.ui_active
        checkpoint_complete = self._shutdown_checkpoint_complete or self.journal is None
        phases_complete = (
            self._job_queue_closed and components_stopped and workers_stopped
            and self._shutdown_quarantine_complete and checkpoint_complete
        )
        if phases_complete and not errors and not deadline.expired:
            try:
                self._release_guard(deadline)
            except Exception as exc:
                errors.append(exc)
                self.coordinator.enter_safe_mode(
                    "Application guard release failed: " + type(exc).__name__
                )

        safe_to_release = (
            phases_complete and not errors and not deadline.expired
            and (self.worker_executor is None or not self.worker_executor.alive_workers)
            and self.guard is None
        )
        self.state = HostState.STOPPED if safe_to_release else HostState.STOPPING
        if safe_to_release:
            self.shutdown_deadline = None
        for error in errors:
            if isinstance(error, ShutdownDeadlineExceeded):
                raise error
        if errors:
            raise RuntimeError("Shutdown V9 belum aman diselesaikan; guard dipertahankan.") from errors[0]
        if not safe_to_release and deadline.expired:
            raise TimeoutError("Shutdown deadline habis; guard dipertahankan.")
        if not safe_to_release:
            raise RuntimeError("Shutdown V9 belum selesai; guard dipertahankan.")
    def __enter__(self) -> "ApplicationHost":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.shutdown()
