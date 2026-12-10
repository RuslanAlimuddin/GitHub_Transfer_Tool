"""Single-worker, coalescing, read-only Recovery Center diagnostics service.

The worker never calls Tkinter or application callbacks. Results are immutable
presentation models delivered through a one-item, latest-result queue.
"""
from __future__ import annotations

from dataclasses import dataclass
from queue import Empty, Queue
from threading import Condition, Thread, current_thread
from typing import Callable

from .recovery_center_presentation import RecoveryCenterView, build_recovery_center_view
from .worker_executor import ShutdownDeadline


class RecoveryDiagnosticsServiceError(RuntimeError):
    """Invalid diagnostics service lifecycle or request."""


class RecoveryDiagnosticsShutdownTimeout(RecoveryDiagnosticsServiceError):
    """Diagnostics worker did not stop before the shared shutdown deadline."""

    def __init__(self, worker_name: str):
        self.worker_name = worker_name
        super().__init__("Diagnostics worker belum berhenti sebelum shutdown deadline.")


@dataclass(frozen=True)
class RecoveryDiagnosticsResult:
    request_id: int
    status: str
    view: RecoveryCenterView | None
    error_code: str


class RecoveryDiagnosticsService:
    """Own one background reader and coalesce refresh requests to the newest one.

    `diagnostics` must expose a synchronous, read-only `snapshot()` method.
    It is called only by this service's dedicated worker thread. No Tkinter
    objects, callbacks, journal handles, or mutation methods are exposed here.
    """

    def __init__(self, diagnostics, *, thread_name: str = "V9RecoveryDiagnostics"):
        snapshot = getattr(diagnostics, "snapshot", None)
        if not callable(snapshot):
            raise TypeError("diagnostics harus menyediakan snapshot() read-only.")
        if not isinstance(thread_name, str) or not thread_name.strip():
            raise ValueError("thread_name wajib berupa teks.")
        self._diagnostics = diagnostics
        self._thread_name = thread_name
        self._condition = Condition()
        self._results: Queue[RecoveryDiagnosticsResult] = Queue(maxsize=1)
        self._thread: Thread | None = None
        self._started = False
        self._stopping = False
        self._pending_request_id: int | None = None
        self._latest_request_id = 0
        self._active_request_id: int | None = None

    @property
    def is_alive(self) -> bool:
        with self._condition:
            return self._thread is not None and self._thread.is_alive()

    @property
    def is_stopping(self) -> bool:
        with self._condition:
            return self._stopping

    @property
    def latest_request_id(self) -> int:
        with self._condition:
            return self._latest_request_id

    @property
    def active_request_id(self) -> int | None:
        with self._condition:
            return self._active_request_id

    def start(self) -> None:
        with self._condition:
            if self._started or self._stopping:
                raise RecoveryDiagnosticsServiceError("Service sudah dimulai atau sudah dihentikan.")
            self._started = True
            self._thread = Thread(
                target=self._run,
                name=self._thread_name,
                daemon=True,
            )
            self._thread.start()

    def request_refresh(self) -> int:
        """Request a refresh; pending requests are replaced by the newest ID."""
        with self._condition:
            if not self._started or self._stopping:
                raise RecoveryDiagnosticsServiceError("Service tidak menerima refresh baru.")
            self._latest_request_id += 1
            request_id = self._latest_request_id
            self._pending_request_id = request_id
            # A queued result for an older request is no longer useful.
            self._discard_queued_result_locked()
            self._condition.notify()
            return request_id

    def poll_result(self) -> RecoveryDiagnosticsResult | None:
        """Return the newest completed result without blocking."""
        with self._condition:
            try:
                return self._results.get_nowait()
            except Empty:
                return None

    def begin_shutdown(self) -> None:
        """Close refresh admission immediately without waiting for active I/O.

        Any pending request and queued result are discarded. An active snapshot
        may finish, but _run will not publish it after this transition.
        """
        with self._condition:
            self._stopping = True
            self._pending_request_id = None
            self._discard_queued_result_locked()
            self._condition.notify_all()

    def stop(self, deadline: ShutdownDeadline) -> None:
        """Close admission, then join only for the remaining shared deadline."""
        if not isinstance(deadline, ShutdownDeadline):
            raise TypeError("deadline harus ShutdownDeadline.")
        self.begin_shutdown()
        with self._condition:
            thread = self._thread
        if thread is None:
            return
        if thread is current_thread():
            raise RecoveryDiagnosticsServiceError("Worker tidak dapat menghentikan dirinya sendiri.")
        thread.join(deadline.remaining())
        if thread.is_alive():
            raise RecoveryDiagnosticsShutdownTimeout(thread.name)

    def shutdown(self, deadline: ShutdownDeadline) -> None:
        """Named lifecycle entry point used by the application shutdown orchestrator."""
        self.stop(deadline)

    def _discard_queued_result_locked(self) -> None:
        try:
            self._results.get_nowait()
        except Empty:
            pass

    def _publish_locked(self, result: RecoveryDiagnosticsResult) -> None:
        self._discard_queued_result_locked()
        self._results.put_nowait(result)

    def _run(self) -> None:
        while True:
            with self._condition:
                while self._pending_request_id is None and not self._stopping:
                    self._condition.wait()
                if self._stopping:
                    return
                request_id = self._pending_request_id
                self._pending_request_id = None
                self._active_request_id = request_id

            try:
                report = self._diagnostics.snapshot()
                view = build_recovery_center_view(report)
                result = RecoveryDiagnosticsResult(request_id, "ok", view, "NONE")
            except Exception:
                # Never expose exception messages/types to the UI; they may
                # contain paths, SQL text, or private implementation details.
                result = RecoveryDiagnosticsResult(
                    request_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
                )

            with self._condition:
                self._active_request_id = None
                if not self._stopping and request_id == self._latest_request_id:
                    self._publish_locked(result)
                self._condition.notify_all()
