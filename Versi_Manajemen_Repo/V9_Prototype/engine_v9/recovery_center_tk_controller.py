"""Tk-main-thread polling and asynchronous shutdown controller.

This module deliberately has no tkinter import. A real Tk root is supplied as
a scheduler adapter; tests use a deterministic fake scheduler.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from queue import Empty, Queue
from threading import Thread, get_ident
from typing import Callable, Protocol

from .recovery_diagnostics_adapter import RecoveryDiagnosticsReadPort
from .recovery_diagnostics_service import RecoveryDiagnosticsResult
from .recovery_center_presentation import RecoveryCenterView
from .worker_executor import ShutdownDeadline


class TkSchedulerPort(Protocol):
    def after(self, milliseconds: int, callback: Callable[[], object]): ...
    def after_cancel(self, after_id) -> None: ...


class RecoveryCenterRefreshState(str, Enum):
    IDLE = "idle"
    LOADING = "loading"
    LOADED = "loaded"
    ERROR = "error"
    STALE = "stale"
    CLOSING = "closing"
    CLOSED = "closed"


class RecoveryCenterControllerState(str, Enum):
    RUNNING = "running"
    CLOSING = "closing"
    CLOSE_BLOCKED = "close_blocked"
    CLOSED = "closed"


@dataclass(frozen=True)
class _ShutdownResult:
    success: bool
    error_code: str


class RecoveryCenterTkController:
    """Own UI timer tokens; never let a worker call a Tk callback.

    All public methods and scheduled callbacks belong to the Tk main thread.
    The shutdown thread only invokes the orchestrator and writes one bounded
    result to a queue. The main thread alone reports status and destroys root.
    """

    def __init__(
        self,
        diagnostics: RecoveryDiagnosticsReadPort,
        shutdown_orchestrator,
        scheduler: TkSchedulerPort,
        *,
        on_result: Callable[[RecoveryDiagnosticsResult], object],
        on_shutdown_blocked: Callable[[str], object],
        on_destroy: Callable[[], object],
        on_owner_dispatch: Callable[[], object] | None = None,
        poll_interval_ms: int = 150,
        shutdown_poll_interval_ms: int = 50,
        thread_factory=Thread,
    ):
        if not isinstance(diagnostics, RecoveryDiagnosticsReadPort):
            raise TypeError("diagnostics harus memenuhi RecoveryDiagnosticsReadPort.")
        for callback in (on_result, on_shutdown_blocked, on_destroy):
            if not callable(callback):
                raise TypeError("Callback controller harus callable.")
        if poll_interval_ms < 1 or shutdown_poll_interval_ms < 1:
            raise ValueError("Interval polling harus positif.")
        self._diagnostics = diagnostics
        self._orchestrator = shutdown_orchestrator
        self._scheduler = scheduler
        self._on_result = on_result
        self._on_shutdown_blocked = on_shutdown_blocked
        self._on_destroy = on_destroy
        if on_owner_dispatch is not None and not callable(on_owner_dispatch):
            raise TypeError("on_owner_dispatch harus callable.")
        self._on_owner_dispatch = on_owner_dispatch or (lambda: None)
        self._poll_interval_ms = poll_interval_ms
        self._shutdown_poll_interval_ms = shutdown_poll_interval_ms
        self._thread_factory = thread_factory
        self._main_thread_id = get_ident()
        self._poll_after_id = None
        self._shutdown_after_id = None
        self._generation = 0
        self._latest_request_id = None
        self._refresh_state = RecoveryCenterRefreshState.IDLE
        self._last_good_result = None
        self._last_consumed_request_id = 0
        self._state = RecoveryCenterControllerState.RUNNING
        self._shutdown_results = Queue(maxsize=1)
        self._shutdown_thread = None
        self._shutdown_terminal_result = None
        self._shutdown_error_code = "NONE"
        self._shutdown_scheduler_errors = []
        self._shutdown_after_cancel_errors = []

    @property
    def state(self) -> RecoveryCenterControllerState:
        return self._state

    @property
    def refresh_state(self) -> RecoveryCenterRefreshState:
        return self._refresh_state

    @property
    def last_good_result(self):
        return self._last_good_result

    @property
    def poll_after_id(self):
        return self._poll_after_id

    @property
    def shutdown_after_id(self):
        return self._shutdown_after_id

    @property
    def shutdown_worker_liveness(self):
        worker = self._shutdown_thread
        return {"thread_present": worker is not None,
                "alive": bool(worker is not None and worker.is_alive()),
                "result_ready": not self._shutdown_results.empty(),
                "state": self._state.value,
                "terminal_success": bool(self._shutdown_terminal_result is not None and self._shutdown_terminal_result.success),
                "error_code": self._shutdown_error_code,
                "scheduler_errors": tuple(self._shutdown_scheduler_errors),
                "after_cancel_errors": tuple(self._shutdown_after_cancel_errors)}

    def _assert_main_thread(self) -> None:
        if get_ident() != self._main_thread_id:
            raise RuntimeError("Operasi controller UI hanya boleh dari Tk main thread.")

    def request_refresh(self) -> int:
        self._assert_main_thread()
        if self._state is not RecoveryCenterControllerState.RUNNING:
            raise RuntimeError("Refresh ditolak karena aplikasi sedang ditutup.")
        request_id = self._diagnostics.request_refresh()
        if type(request_id) is not int or request_id <= 0 or (
            self._latest_request_id is not None and request_id <= self._latest_request_id
        ):
            raise RuntimeError("Diagnostics menghasilkan request_id yang tidak monoton.")
        self._latest_request_id = request_id
        self._refresh_state = RecoveryCenterRefreshState.LOADING
        return request_id

    def start_polling(self) -> None:
        self._assert_main_thread()
        if self._state is RecoveryCenterControllerState.RUNNING:
            self._schedule_poll()

    def invalidate_view(self) -> None:
        """Invalidate callbacks/results targeting widgets from an old page/skin."""
        self._assert_main_thread()
        self._generation += 1

    def cancel_polling(self) -> None:
        self._assert_main_thread()
        token = self._poll_after_id
        self._poll_after_id = None
        if token is not None:
            try:
                self._scheduler.after_cancel(token)
            except Exception:
                # The callback may already have fired and cleared its token.
                pass

    def _schedule_poll(self) -> None:
        if self._poll_after_id is not None or self._state is not RecoveryCenterControllerState.RUNNING:
            return
        generation = self._generation
        token_holder = []
        token = self._scheduler.after(
            self._poll_interval_ms,
            lambda: self._poll(generation, token_holder[0]),
        )
        token_holder.append(token)
        self._poll_after_id = token

    def _poll(self, scheduled_generation: int, scheduled_token) -> None:
        self._assert_main_thread()
        self._on_owner_dispatch()
        # A cancelled callback may still be dispatched by an event loop. It
        # must not clear or replace a newer timer's token.
        if self._poll_after_id != scheduled_token:
            return
        self._poll_after_id = None
        if self._state is not RecoveryCenterControllerState.RUNNING:
            return
        # A callback scheduled for an obsolete page/skin must not consume the
        # result queue. Re-arm under the current generation instead.
        if scheduled_generation != self._generation:
            self._schedule_poll()
            return
        try:
            result = self._diagnostics.poll_result()
        except Exception:
            self._refresh_state = RecoveryCenterRefreshState.ERROR
            self._schedule_poll()
            return
        if (
            result is not None
            and isinstance(result, RecoveryDiagnosticsResult)
            and type(result.request_id) is int
            and result.request_id == self._latest_request_id
            and result.request_id > self._last_consumed_request_id
            and scheduled_generation == self._generation
        ):
            # A request result is single-use. Replayed/duplicate queue entries
            # must never render twice or replace the last-good snapshot.
            self._last_consumed_request_id = result.request_id
            valid_success = (
                result.status == "ok"
                and isinstance(result.view, RecoveryCenterView)
                and result.error_code == "NONE"
            )
            valid_error = (
                result.status == "error"
                and result.view is None
                and result.error_code == "DIAGNOSTICS_REFRESH_FAILED"
            )
            if valid_success:
                # Keep LOADING while the consumer is running. LOADED means the
                # consumer has returned successfully, not merely that a result
                # was dequeued and validated.
                if self._notify_result(result):
                    # The callback may synchronously trigger a newer refresh.
                    # Never let this older completion overwrite that LOADING state.
                    if result.request_id == self._latest_request_id:
                        self._last_good_result = result
                        self._refresh_state = RecoveryCenterRefreshState.LOADED
                elif result.request_id == self._latest_request_id:
                    self._refresh_state = RecoveryCenterRefreshState.ERROR
            elif valid_error:
                self._deliver_stale_or_error(result.request_id, result.error_code)
            else:
                # Never forward malformed payloads or their arbitrary fields.
                self._deliver_stale_or_error(
                    result.request_id, "DIAGNOSTICS_RESULT_INVALID"
                )
        self._schedule_poll()

    def _deliver_stale_or_error(self, request_id: int, error_code: str) -> None:
        if self._last_good_result is not None:
            # Preserve the last trusted snapshot, but never label it current.
            from dataclasses import replace
            stale = replace(
                self._last_good_result,
                request_id=request_id,
                status="stale",
                error_code=error_code,
            )
            # Do not publish STALE until the consumer has accepted it.
            if self._notify_result(stale):
                if request_id == self._latest_request_id:
                    self._refresh_state = RecoveryCenterRefreshState.STALE
            elif request_id == self._latest_request_id:
                self._refresh_state = RecoveryCenterRefreshState.ERROR
            return
        error_result = RecoveryDiagnosticsResult(
            request_id, "error", None, error_code
        )
        # ERROR is committed only after the consumer callback returns. During
        # callback execution the request remains LOADING.
        # A failed consumer is also an ERROR; callback acceptance cannot
        # turn a failed diagnostics request into a successful refresh.
        self._notify_result(error_result)
        if request_id == self._latest_request_id:
            self._refresh_state = RecoveryCenterRefreshState.ERROR

    def _notify_result(self, result: RecoveryDiagnosticsResult) -> bool:
        """Contain consumer failures; never leak callback exception details."""
        try:
            self._on_result(result)
        except Exception:
            return False
        return True

    def begin_shutdown(self, timeout_seconds: float = 5.0) -> None:
        self._assert_main_thread()
        if self._state is RecoveryCenterControllerState.CLOSED:
            return
        if self._state is RecoveryCenterControllerState.CLOSING:
            self.observe_shutdown()
            return
        if self._state is RecoveryCenterControllerState.CLOSE_BLOCKED:
            worker = self._shutdown_thread
            if worker is not None and worker.is_alive():
                self._state = RecoveryCenterControllerState.CLOSING
                self.observe_shutdown()
                return
            if self._shutdown_terminal_result is not None and self._shutdown_terminal_result.success:
                self.observe_shutdown()
                return
        self._state = RecoveryCenterControllerState.CLOSING
        self._refresh_state = RecoveryCenterRefreshState.CLOSING
        try:
            self._orchestrator.begin_shutdown()
        except BaseException:
            self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
            self._shutdown_error_code = "SHUTDOWN_ADMISSION_FAILED"
            self._on_shutdown_blocked(
                "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
            )
            return
        self.cancel_polling()
        deadline = ShutdownDeadline.after(timeout_seconds)
        self._shutdown_results = Queue(maxsize=1)
        self._shutdown_terminal_result = None

        def run_shutdown():
            try:
                self._orchestrator.shutdown(deadline)
            except BaseException as exc:
                result = _ShutdownResult(False, type(exc).__name__)
            else:
                result = _ShutdownResult(True, "NONE")
            self._shutdown_results.put_nowait(result)

        try:
            self._shutdown_thread = self._thread_factory(
                target=run_shutdown,
                name="V9RecoveryCenterShutdown",
                daemon=True,
            )
            self._shutdown_thread.start()
        except BaseException as exc:
            self._shutdown_error_code = "SHUTDOWN_WORKER_START_FAILED:" + type(exc).__name__
            worker = self._shutdown_thread
            if worker is None or not worker.is_alive():
                self._shutdown_thread = None
                self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
                self._on_shutdown_blocked(
                    "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
                )
                return
        self._schedule_shutdown_poll()

    def _schedule_shutdown_poll(self) -> None:
        if self._state is not RecoveryCenterControllerState.CLOSING or self._shutdown_after_id is not None:
            return
        try:
            token_holder = []
            token = self._scheduler.after(
                self._shutdown_poll_interval_ms,
                lambda: self._poll_shutdown(token_holder[0]),
            )
            token_holder.append(token)
            self._shutdown_after_id = token
        except BaseException as exc:
            self._shutdown_error_code = "SHUTDOWN_AFTER_FAILED:" + type(exc).__name__
            self._shutdown_scheduler_errors.append(type(exc).__name__)

    def _poll_shutdown(self, scheduled_token) -> None:
        self._assert_main_thread()
        if self._state is RecoveryCenterControllerState.CLOSED:
            return
        if self._shutdown_after_id != scheduled_token:
            return
        self._shutdown_after_id = None
        self.observe_shutdown()

    def observe_shutdown(self) -> None:
        """Owner-thread observation/retry point; never starts a second worker."""
        self._assert_main_thread()
        if self._state is RecoveryCenterControllerState.CLOSED:
            return
        try:
            self._on_owner_dispatch()
        except BaseException:
            self._shutdown_error_code = "OWNER_DISPATCH_DRAIN_FAILED"
            self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
            self._on_shutdown_blocked(
                "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
            )
            return

        worker = self._shutdown_thread
        if worker is not None and worker.is_alive():
            self._state = RecoveryCenterControllerState.CLOSING
            self._schedule_shutdown_poll()
            return

        if worker is not None:
            try:
                self._shutdown_terminal_result = self._shutdown_results.get_nowait()
            except Empty:
                self._shutdown_thread = None
                self._shutdown_error_code = "SHUTDOWN_WORKER_EXITED_WITHOUT_RESULT"
                self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
                self._on_shutdown_blocked(
                    "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
                )
                return
            self._shutdown_thread = None

        result = self._shutdown_terminal_result
        if result is None:
            self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
            self._shutdown_error_code = "SHUTDOWN_RESULT_MISSING"
            self._on_shutdown_blocked(
                "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
            )
            return
        if not result.success:
            self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
            self._shutdown_error_code = "SHUTDOWN_FAILED:" + result.error_code
            self._shutdown_terminal_result = None
            self._on_shutdown_blocked(
                "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
            )
            return

        dispatcher = getattr(self._on_owner_dispatch, "__self__", None)
        if dispatcher is not None and (
            getattr(dispatcher, "pending_count", 0) or getattr(dispatcher, "running_count", 0)
        ):
            self._state = RecoveryCenterControllerState.CLOSING
            self._schedule_shutdown_poll()
            return
        try:
            self._state = RecoveryCenterControllerState.CLOSED
            self._refresh_state = RecoveryCenterRefreshState.CLOSED
            self._on_destroy()
        except BaseException:
            self._state = RecoveryCenterControllerState.CLOSE_BLOCKED
            self._refresh_state = RecoveryCenterRefreshState.CLOSING
            self._shutdown_error_code = "FINAL_DISPOSAL_BLOCKED"
            self._on_shutdown_blocked(
                "Penutupan belum aman. Resources dan guard dipertahankan; coba tutup kembali."
            )
            return
