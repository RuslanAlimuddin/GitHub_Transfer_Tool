"""Asynchronous desktop bootstrap with main-thread-only Tk integration.

The bootstrap does not create a Tk root or run mainloop. The caller creates
one root/shell, installs this lifecycle on that root, then runs one mainloop.
"""
from __future__ import annotations

from enum import Enum
from queue import Empty, Queue
from threading import Thread, get_ident
from typing import Callable

from .tk_owner_thread_dispatcher import TkOwnerThreadDispatcher

from .recovery_center_application import (
    RecoveryCenterApplication,
    RecoveryCenterApplicationState,
)


class DesktopBootstrapState(str, Enum):
    NEW = "new"
    START_SCHEDULED = "start_scheduled"
    STARTING = "starting"
    RUNNING = "running"
    STARTUP_BLOCKED = "startup_blocked"
    CLOSING = "closing"
    CLOSE_BLOCKED = "close_blocked"
    CLOSED = "closed"


class _WorkerResult:
    def __init__(self, operation: str, success: bool, error_code: str = "NONE"):
        self.operation = operation
        self.success = success
        self.error_code = error_code


class AsyncDesktopBootstrap:
    """Run blocking composition startup/partial cleanup off the Tk thread.

    Only scheduled callbacks on the root's creating thread may attach the
    controller, call UI callbacks, cancel timers, or destroy the root.
    """

    def __init__(
        self,
        root,
        application: RecoveryCenterApplication,
        *,
        on_ready: Callable[[], object] = lambda: None,
        on_blocked: Callable[[str], object] = lambda message: None,
        on_closing: Callable[[str], object] = lambda message: None,
        poll_interval_ms: int = 25,
        thread_factory=Thread,
    ):
        for name in ("after", "after_cancel", "destroy", "install_close_handler"):
            if not callable(getattr(root, name, None)):
                raise TypeError(f"root harus menyediakan {name}().")
        if not isinstance(application, RecoveryCenterApplication):
            raise TypeError("application harus RecoveryCenterApplication.")
        if poll_interval_ms < 1:
            raise ValueError("poll_interval_ms harus positif.")
        self._root = root
        self._application = application
        self._on_ready = on_ready
        self._on_blocked = on_blocked
        self._on_closing = on_closing
        self._poll_interval_ms = poll_interval_ms
        self._thread_factory = thread_factory
        self._main_thread_id = get_ident()
        self._owner_dispatcher = TkOwnerThreadDispatcher(owner_thread_id=self._main_thread_id)
        self._application.configure_owner_thread_dispatcher(self._owner_dispatcher)
        self._state = DesktopBootstrapState.NEW
        self._start_after_id = None
        self._poll_after_id = None
        self._worker = None
        self._worker_results = Queue(maxsize=1)
        self._worker_operation: str | None = None
        self._close_requested = False
        self._last_error_code = "NONE"
        self._scheduler_errors = []
        self._after_cancel_errors = []

    @property
    def state(self) -> DesktopBootstrapState:
        if self._state in {
            DesktopBootstrapState.RUNNING,
            DesktopBootstrapState.CLOSING,
            DesktopBootstrapState.CLOSE_BLOCKED,
        }:
            app_state = self._application.sync_controller_state()
            if app_state is RecoveryCenterApplicationState.CLOSE_BLOCKED:
                return DesktopBootstrapState.CLOSE_BLOCKED
            if app_state is RecoveryCenterApplicationState.CLOSED:
                return DesktopBootstrapState.CLOSED
            if app_state is RecoveryCenterApplicationState.CLOSING:
                return DesktopBootstrapState.CLOSING
        return self._state

    @property
    def close_requested_during_startup(self) -> bool:
        return self._close_requested

    @property
    def worker_liveness(self):
        worker = self._worker
        return {"operation": self._worker_operation, "thread_present": worker is not None,
                "alive": bool(worker is not None and worker.is_alive()),
                "result_ready": not self._worker_results.empty(), "state": self._state.value,
                "last_error_code": self._last_error_code,
                "scheduler_errors": tuple(self._scheduler_errors),
                "after_cancel_errors": tuple(self._after_cancel_errors)}

    def _assert_main_thread(self) -> None:
        if get_ident() != self._main_thread_id:
            raise RuntimeError("Bootstrap UI hanya boleh diakses dari main thread.")

    def start(self) -> None:
        self._assert_main_thread()
        if self._state is not DesktopBootstrapState.NEW:
            raise RuntimeError("Desktop bootstrap hanya dapat dimulai sekali.")
        # Install WM_DELETE_WINDOW before scheduling any potentially slow work.
        if getattr(self._root, "close_handler_installed", False):
            self._root.set_close_handler(self.request_close)
        else:
            self._root.install_close_handler(self.request_close)
        self._state = DesktopBootstrapState.START_SCHEDULED
        try:
            self._start_after_id = self._root.after(0, self._launch_startup)
        except BaseException as exc:
            self._last_error_code = "START_AFTER_FAILED:" + type(exc).__name__
            self._state = DesktopBootstrapState.STARTUP_BLOCKED
            self._on_blocked("Startup belum dijalankan karena penjadwalan Tk gagal. Aplikasi tetap terbuka.")

    def _launch_startup(self) -> None:
        self._assert_main_thread()
        self._start_after_id = None
        if self._state is not DesktopBootstrapState.START_SCHEDULED:
            return
        self._state = DesktopBootstrapState.STARTING
        self._start_worker("startup")

    def _start_worker(self, operation: str) -> bool:
        if self._worker_operation is not None:
            raise RuntimeError("Bootstrap worker masih menjalankan pekerjaan.")
        self._worker_operation = operation
        self._worker_results = Queue(maxsize=1)

        def run():
            try:
                if operation == "startup":
                    self._application.start(defer_ui=True)
                elif operation == "partial_cleanup":
                    self._application.retry_partial_startup_cleanup()
                else:
                    raise RuntimeError("Unknown bootstrap operation")
            except BaseException as exc:
                result = _WorkerResult(operation, False, type(exc).__name__)
            else:
                result = _WorkerResult(operation, True)
            self._worker_results.put_nowait(result)

        try:
            worker = self._thread_factory(target=run, name="V9DesktopBootstrap", daemon=True)
            self._worker = worker
            worker.start()
        except BaseException as exc:
            self._last_error_code = "WORKER_START_FAILED:" + type(exc).__name__
            # A custom factory may raise after starting; retain that live thread.
            if self._worker is None or not self._worker.is_alive():
                self._worker = None
                self._worker_operation = None
                self._state = DesktopBootstrapState.STARTUP_BLOCKED
                self._on_blocked("Worker tidak berhasil dimulai. Resources dipertahankan untuk pemeriksaan aman.")
                return False
        self._schedule_result_poll()
        return True


    def _destroy_after_terminal_cleanup(self) -> bool:
        """Cancel Tk timers and dispose dispatcher only after safe terminal cleanup."""
        self._assert_main_thread()
        if self._worker is not None and self._worker.is_alive():
            self._state = DesktopBootstrapState.CLOSE_BLOCKED
            self._last_error_code = "WORKER_STILL_ALIVE"
            self._on_blocked("Worker masih aktif. Jendela dan resources tetap dipertahankan.")
            return False
        try:
            self._application.dispose_owner_thread_dispatcher()
        except BaseException:
            self._state = DesktopBootstrapState.CLOSE_BLOCKED
            self._on_blocked("Cleanup belum terkonfirmasi. Jendela dan resources tetap dipertahankan.")
            return False
        # Commit CLOSED before cancellation; dequeued callbacks become inert.
        self._state = DesktopBootstrapState.CLOSED
        for attribute in ("_start_after_id", "_poll_after_id"):
            token = getattr(self, attribute)
            setattr(self, attribute, None)
            if token is not None:
                try:
                    self._root.after_cancel(token)
                except Exception as exc:
                    self._after_cancel_errors.append(type(exc).__name__)
        self._root.destroy()
        return True

    def _schedule_result_poll(self) -> None:
        if self._state is DesktopBootstrapState.CLOSED or self._poll_after_id is not None:
            return
        try:
            self._poll_after_id = self._root.after(self._poll_interval_ms, self._poll_worker_result)
        except BaseException as exc:
            self._last_error_code = "POLL_AFTER_FAILED:" + type(exc).__name__
            self._scheduler_errors.append(type(exc).__name__)
            # Preserve the worker/operation references for explicit owner-thread observation.

    def _poll_worker_result(self) -> None:
        self._assert_main_thread()
        if self._state is DesktopBootstrapState.CLOSED:
            return
        self._poll_after_id = None
        # Drain owner-thread requests even while the worker is alive: startup
        # and shutdown workers may be waiting for one of these callbacks.
        self._owner_dispatcher.drain(limit=16)
        worker = self._worker
        if worker is not None and worker.is_alive():
            self._schedule_result_poll()
            return
        try:
            result = self._worker_results.get_nowait()
        except Empty:
            if self._worker_operation is not None and worker is not None:
                self._last_error_code = "WORKER_EXITED_WITHOUT_RESULT"
                self._state = DesktopBootstrapState.STARTUP_BLOCKED
                self._worker = None
                self._worker_operation = None
                self._on_blocked("Worker berhenti tanpa hasil lifecycle. Resources tetap dipertahankan.")
                return
            self._schedule_result_poll()
            return
        operation = self._worker_operation
        # A result is not worker termination; clear the lifecycle slot only
        # after is_alive() is false, preventing overlapping retries.
        self._worker_operation = None
        self._worker = None
        if result.operation != operation:
            self._state = DesktopBootstrapState.STARTUP_BLOCKED
            self._on_blocked("Status startup tidak konsisten. Jendela dan resources dipertahankan.")
            return

        if operation == "startup":
            if result.success:
                try:
                    self._application.attach_ui_controller()
                except BaseException:
                    self._application.mark_ui_attachment_failed()
                    self._state = DesktopBootstrapState.CLOSING
                    self._start_worker("partial_cleanup")
                    return
                self._state = DesktopBootstrapState.RUNNING
                if self._close_requested:
                    self._on_closing("Startup selesai. Menutup aplikasi dengan aman...")
                    self._application.begin_shutdown()
                    self._state = DesktopBootstrapState.CLOSING
                else:
                    self._on_ready()
            elif self._application.state is RecoveryCenterApplicationState.CLOSED:
                self._destroy_after_terminal_cleanup()
            else:
                self._state = DesktopBootstrapState.STARTUP_BLOCKED
                self._on_blocked("Startup gagal dan cleanup belum aman. Jendela, journal, dan guard dipertahankan.")
        elif operation == "partial_cleanup":
            if self._application.state is RecoveryCenterApplicationState.CLOSED:
                self._destroy_after_terminal_cleanup()
            else:
                self._state = DesktopBootstrapState.STARTUP_BLOCKED
                self._on_blocked("Cleanup startup belum aman. Jendela, journal, dan guard tetap dipertahankan.")

    def request_close(self) -> None:
        self._assert_main_thread()
        state = self.state
        if state is DesktopBootstrapState.CLOSED:
            return
        if state is DesktopBootstrapState.START_SCHEDULED:
            token = self._start_after_id
            self._start_after_id = None
            if token is not None:
                try:
                    self._root.after_cancel(token)
                except Exception as exc:
                    self._after_cancel_errors.append(type(exc).__name__)
            self._destroy_after_terminal_cleanup()
            return
        if state is DesktopBootstrapState.STARTING:
            self._close_requested = True
            # A close event is also an owner-thread admission point for work
            # queued before an after() scheduling failure.
            self._owner_dispatcher.drain(limit=16)
            worker = self._worker
            # A failed after() leaves no poll timer; a close event can safely
            # consume a result once the worker is confirmed terminated.
            if worker is not None and not worker.is_alive():
                self._poll_worker_result()
            return
        if state is DesktopBootstrapState.STARTUP_BLOCKED:
            if self._worker_operation is not None:
                worker = self._worker
                if worker is not None and worker.is_alive():
                    self._close_requested = True
                    return
                self._poll_worker_result()
                if self._worker_operation is not None:
                    return
            if self._application.state is RecoveryCenterApplicationState.NEW:
                self._destroy_after_terminal_cleanup()
                return
            self._state = DesktopBootstrapState.CLOSING
            self._on_closing("Mencoba kembali cleanup startup. Jangan matikan proses secara paksa...")
            self._start_worker("partial_cleanup")
            return
        if state in {DesktopBootstrapState.RUNNING, DesktopBootstrapState.CLOSE_BLOCKED}:
            self._on_closing("Menutup aplikasi dengan aman. Resources lokal sedang diperiksa...")
            self._application.begin_shutdown()
            self._state = DesktopBootstrapState.CLOSING
            return
        if state is DesktopBootstrapState.CLOSING:
            # Manual observation path when root.after() could not be scheduled.
            self._application.begin_shutdown()
            return
        # Repeated close requests while CLOSING are intentionally ignored.

