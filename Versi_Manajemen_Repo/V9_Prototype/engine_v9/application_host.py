"""Fail-closed application lifecycle host for the local/mock-only V9 engine."""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Callable

from .concurrency import ConcurrencyCoordinator
from .instance_guard import SingleInstanceGuard
from .recovery_bootstrap import RecoveryBootstrap, RecoveryStartupError
from .recovery_journal import SQLiteRecoveryJournal


class HostState(str, Enum):
    NEW = "new"
    STARTING = "starting"
    READY = "ready"
    STOPPING = "stopping"
    STOPPED = "stopped"
    FAILED = "failed"


class ApplicationStartupError(RuntimeError):
    """The host could not complete its fail-closed startup sequence."""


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
        self.retention_days = retention_days
        self.state = HostState.NEW
        self.guard = None
        self.journal: SQLiteRecoveryJournal | None = None
        self.bootstrap: RecoveryBootstrap | None = None
        self.restored_operations = ()
        self.ui_active = False
        self.worker_active = False
        self.failure_reason: str | None = None

    @property
    def is_ready(self) -> bool:
        return self.state is HostState.READY and self.ui_active and self.worker_active

    def start(self) -> "ApplicationHost":
        if self.state is not HostState.NEW:
            raise ApplicationStartupError("ApplicationHost hanya dapat dimulai satu kali.")
        self.state = HostState.STARTING
        try:
            # The mutex is acquired before opening the database to prevent two
            # V9 processes from migrating, restoring, or pruning concurrently.
            self.guard = self._guard_factory()
            self.guard.acquire()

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
            self.state = HostState.READY
            return self
        except Exception as exc:
            self.failure_reason = type(exc).__name__ + ": " + str(exc)
            self.coordinator.enter_safe_mode("Application startup gagal: " + type(exc).__name__)
            try:
                self._stop_activated_components()
            except Exception:
                pass
            try:
                self._release_guard()
            except Exception:
                pass
            self.state = HostState.FAILED
            raise ApplicationStartupError(
                "Startup V9 gagal; UI/worker mutasi tidak diizinkan."
            ) from exc

    def _stop_activated_components(self) -> None:
        # Attempt both cleanup callbacks even if one of them fails.
        errors = []
        if self.worker_active:
            try:
                self._worker_stop()
            except Exception as exc:
                errors.append(exc)
            finally:
                self.worker_active = False
        if self.ui_active:
            try:
                self._ui_stop()
            except Exception as exc:
                errors.append(exc)
            finally:
                self.ui_active = False
        if errors:
            raise RuntimeError("Komponen UI/worker gagal dihentikan seluruhnya.") from errors[0]

    def _release_guard(self) -> None:
        guard, self.guard = self.guard, None
        if guard is not None:
            guard.close()

    def shutdown(self) -> None:
        if self.state is HostState.STOPPED:
            return
        if self.state is HostState.NEW:
            self.state = HostState.STOPPED
            return
        self.state = HostState.STOPPING
        errors = []
        try:
            self.coordinator.begin_shutdown()
            try:
                self._stop_activated_components()
            except Exception as exc:
                errors.append(exc)
            # Any lease that did not finish by shutdown remains quarantined in
            # memory. Its durable unresolved journal row is recovered next launch.
            self.coordinator.quarantine_unresolved_on_shutdown("application_shutdown")
        finally:
            try:
                self._release_guard()
            except Exception as exc:
                errors.append(exc)
            self.state = HostState.STOPPED
        if errors:
            raise RuntimeError("Shutdown V9 selesai dengan error cleanup.") from errors[0]

    def __enter__(self) -> "ApplicationHost":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.shutdown()
