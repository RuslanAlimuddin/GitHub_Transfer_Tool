"""Composition root for the future read-only Recovery Center lifecycle.

Core startup may run on a bootstrap worker. Tk controller attachment and every
root/UI callback are explicitly main-thread operations.
"""
from __future__ import annotations

from enum import Enum
from typing import Callable, Protocol
from threading import get_ident

from .application_host import ApplicationHost, HostState
from .recovery_diagnostics import RecoveryDiagnostics
from .recovery_diagnostics_adapter import (
    RecoveryCenterShutdownOrchestrator,
    RecoveryDiagnosticsClient,
    RecoveryDiagnosticsReadPort,
)
from .recovery_diagnostics_service import RecoveryDiagnosticsService, RecoveryDiagnosticsResult
from .recovery_center_tk_controller import RecoveryCenterTkController, TkSchedulerPort
from .worker_executor import ShutdownDeadline


class RecoveryCenterRootPort(TkSchedulerPort, Protocol):
    def destroy(self) -> None: ...


class RecoveryCenterApplicationState(str, Enum):
    NEW = "new"
    STARTING = "starting"
    RUNNING = "running"
    STARTUP_BLOCKED = "startup_blocked"
    CLOSING = "closing"
    CLOSE_BLOCKED = "close_blocked"
    CLOSED = "closed"


class RecoveryCenterApplicationStartupError(RuntimeError):
    """Startup failed; cleanup may be complete or safely blocked."""


class RecoveryCenterApplication:
    """Own internal dependencies; inject only the narrow diagnostics port."""

    def __init__(
        self,
        root: RecoveryCenterRootPort,
        host: ApplicationHost,
        *,
        diagnostics_factory: Callable[[ApplicationHost], object] = RecoveryDiagnostics,
        service_factory: Callable[[object], RecoveryDiagnosticsService] = RecoveryDiagnosticsService,
        on_result: Callable[[RecoveryDiagnosticsResult], object] = lambda result: None,
        on_shutdown_blocked: Callable[[str], object] = lambda message: None,
        shutdown_timeout_seconds: float = 5.0,
    ):
        if not callable(getattr(root, "after", None)) or not callable(getattr(root, "after_cancel", None)) or not callable(getattr(root, "destroy", None)):
            raise TypeError("root harus menyediakan after(), after_cancel(), dan destroy().")
        if not isinstance(host, ApplicationHost):
            raise TypeError("host harus ApplicationHost.")
        self._root = root
        self._host = host
        self._ui_thread_id = get_ident()
        self._diagnostics_factory = diagnostics_factory
        self._service_factory = service_factory
        self._on_result = on_result
        self._on_shutdown_blocked = on_shutdown_blocked
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._diagnostics = None
        self._service: RecoveryDiagnosticsService | None = None
        self._client: RecoveryDiagnosticsClient | None = None
        self._orchestrator: RecoveryCenterShutdownOrchestrator | None = None
        self._controller: RecoveryCenterTkController | None = None
        self._owner_dispatcher = None
        self._state = RecoveryCenterApplicationState.NEW
        self._startup_cleanup_error_codes: tuple[str, ...] = ()

    @property
    def state(self) -> RecoveryCenterApplicationState:
        return self._state

    @property
    def diagnostics_port(self) -> RecoveryDiagnosticsReadPort:
        if self._client is None:
            raise RuntimeError("Diagnostics UI port belum tersedia.")
        return self._client

    @property
    def controller(self) -> RecoveryCenterTkController:
        if self._controller is None:
            raise RuntimeError("Recovery Center controller belum tersedia.")
        return self._controller

    @property
    def startup_cleanup_error_codes(self) -> tuple[str, ...]:
        return self._startup_cleanup_error_codes

    def configure_owner_thread_dispatcher(self, dispatcher) -> None:
        """Route native guard acquire/release through the Tk owner event loop."""
        if get_ident() != self._ui_thread_id:
            raise RuntimeError("Dispatcher owner hanya dapat dikonfigurasi dari thread UI.")
        if self._state is not RecoveryCenterApplicationState.NEW:
            raise RuntimeError("Dispatcher harus dikonfigurasi sebelum startup.")
        dispatch = getattr(dispatcher, "dispatch", None)
        if not callable(dispatch) or getattr(dispatcher, "owner_thread_id", None) != self._ui_thread_id:
            raise TypeError("Dispatcher harus terikat pada thread UI saat ini.")
        self._host.guard_acquire_dispatcher = dispatch
        self._host.guard_release_dispatcher = dispatch
        self._host.guard_owner_thread_id = self._ui_thread_id
        self._owner_dispatcher = dispatcher

    def set_lifecycle_status_callback(self, callback: Callable[[str], object]) -> None:
        """Connect generic lifecycle feedback before startup, on the UI thread."""
        if get_ident() != self._ui_thread_id:
            raise RuntimeError("Callback status UI hanya boleh diatur dari main thread.")
        if self._state is not RecoveryCenterApplicationState.NEW:
            raise RuntimeError("Callback status harus diatur sebelum startup.")
        if not callable(callback):
            raise TypeError("Callback status harus callable.")
        self._on_shutdown_blocked = callback

    def start(self, *, defer_ui: bool = False) -> "RecoveryCenterApplication":
        """Start durable host/diagnostics; optionally defer Tk binding to main thread."""
        if self._state is not RecoveryCenterApplicationState.NEW:
            raise RecoveryCenterApplicationStartupError("Application composition hanya dapat dimulai sekali.")
        self._state = RecoveryCenterApplicationState.STARTING
        try:
            # Durable recovery and host activation always precede diagnostics.
            self._host.start()
            self._diagnostics = self._diagnostics_factory(self._host)
            self._service = self._service_factory(self._diagnostics)
            self._service.start()
            self._client = RecoveryDiagnosticsClient(self._service)
            self._orchestrator = RecoveryCenterShutdownOrchestrator(self._service, self._host)
            if not defer_ui:
                self.attach_ui_controller()
            return self
        except BaseException as exc:
            self._state = RecoveryCenterApplicationState.STARTUP_BLOCKED
            self._cleanup_partial_startup(notify_ui=not defer_ui)
            raise RecoveryCenterApplicationStartupError(
                "Startup Recovery Center gagal; status cleanup harus diperiksa."
            ) from exc

    def attach_ui_controller(self) -> None:
        """Bind Tk callbacks on the caller thread after background startup succeeds."""
        if self._state is not RecoveryCenterApplicationState.STARTING:
            raise RecoveryCenterApplicationStartupError("UI controller hanya dapat dipasang setelah core startup.")
        if self._client is None or self._orchestrator is None:
            raise RecoveryCenterApplicationStartupError("Diagnostics belum siap untuk UI.")
        self._controller = RecoveryCenterTkController(
            self._client,
            self._orchestrator,
            self._root,
            on_result=self._on_result,
            on_shutdown_blocked=self._controller_shutdown_blocked,
            on_destroy=self._controller_destroy,
            on_owner_dispatch=(self._owner_dispatcher.drain if self._owner_dispatcher is not None else None),
        )
        self._state = RecoveryCenterApplicationState.RUNNING

    def mark_ui_attachment_failed(self) -> None:
        """Allow ordered background cleanup if main-thread UI binding fails."""
        if self._controller is None and self._state is RecoveryCenterApplicationState.STARTING:
            self._state = RecoveryCenterApplicationState.STARTUP_BLOCKED

    def _cleanup_partial_startup(self, *, notify_ui: bool) -> None:
        deadline = ShutdownDeadline.after(self._shutdown_timeout_seconds)
        errors = []
        # Stop a partially-created diagnostics reader before host journal close.
        if self._service is not None:
            try:
                self._service.shutdown(deadline)
            except BaseException as exc:
                errors.append(type(exc).__name__)
        if not errors and self._host.state is not HostState.STOPPED:
            try:
                self._host.shutdown(deadline=deadline)
            except BaseException as exc:
                errors.append(type(exc).__name__)
        self._startup_cleanup_error_codes = tuple(errors)
        if not errors:
            self._state = RecoveryCenterApplicationState.CLOSED
            if notify_ui:
                self._destroy_root()
        else:
            self._state = RecoveryCenterApplicationState.STARTUP_BLOCKED
            if notify_ui:
                self._on_shutdown_blocked(
                    "Startup gagal dan cleanup belum aman. Jendela, journal, dan guard dipertahankan."
                )

    def retry_partial_startup_cleanup(self) -> RecoveryCenterApplicationState:
        """Retry cleanup on a background thread; never calls Tk or UI callbacks."""
        if self._controller is not None:
            raise RuntimeError("Gunakan controller shutdown setelah UI controller tersedia.")
        if self._state is not RecoveryCenterApplicationState.STARTUP_BLOCKED:
            return self._state
        self._cleanup_partial_startup(notify_ui=False)
        return self._state

    def finish_partial_startup_cleanup_on_ui(self) -> None:
        """Deliver the result of background cleanup on the Tk main thread."""
        if self._state is RecoveryCenterApplicationState.CLOSED:
            self._destroy_root()
        elif self._state is RecoveryCenterApplicationState.STARTUP_BLOCKED:
            self._on_shutdown_blocked(
                "Startup gagal dan cleanup belum aman. Jendela, journal, dan guard dipertahankan."
            )

    def dispose_owner_thread_dispatcher(self) -> None:
        """Dispose only after application shutdown has reached CLOSED."""
        if get_ident() != self._ui_thread_id:
            raise RuntimeError("Dispatcher hanya dapat ditutup dari thread UI.")
        if self._state not in {RecoveryCenterApplicationState.NEW, RecoveryCenterApplicationState.CLOSED}:
            raise RuntimeError("Dispatcher tidak boleh ditutup sebelum cleanup terminal.")
        if self._owner_dispatcher is not None and not self._owner_dispatcher.is_closed:
            close_after_drain = getattr(self._owner_dispatcher, "close_after_drain", None)
            if callable(close_after_drain):
                close_after_drain()
            else:
                self._owner_dispatcher.close()

    def _destroy_root(self) -> None:
        # The root is the event-loop owner. Dispose only after host shutdown
        # has confirmed guard release and journal closure.
        self.dispose_owner_thread_dispatcher()
        self._root.destroy()

    def _controller_destroy(self) -> None:
        # The disposal guard requires CLOSED; roll back to blocked if the
        # atomic dispatcher close detects a late pending callback.
        self._state = RecoveryCenterApplicationState.CLOSED
        try:
            self._destroy_root()
        except BaseException:
            self._state = RecoveryCenterApplicationState.CLOSE_BLOCKED
            raise

    def _controller_shutdown_blocked(self, message: str) -> None:
        self._state = RecoveryCenterApplicationState.CLOSE_BLOCKED
        self._on_shutdown_blocked(message)

    def begin_shutdown(self, timeout_seconds: float | None = None) -> None:
        if self._state is RecoveryCenterApplicationState.CLOSED:
            return
        if self._controller is None:
            # Compatibility path for synchronous/headless callers. A desktop
            # bootstrap must use retry_partial_startup_cleanup on its worker.
            self._cleanup_partial_startup(notify_ui=True)
            return
        controller_state = self._controller.state.value
        if controller_state == "closing":
            self._controller.observe_shutdown()
            return
        if controller_state not in {"running", "close_blocked"}:
            return
        self._state = RecoveryCenterApplicationState.CLOSING
        self._controller.begin_shutdown(
            self._shutdown_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        if self._controller.state.value == "close_blocked":
            self._state = RecoveryCenterApplicationState.CLOSE_BLOCKED

    def sync_controller_state(self) -> RecoveryCenterApplicationState:
        if self._controller is None:
            return self._state
        controller_state = self._controller.state.value
        if controller_state == "closed":
            self._state = RecoveryCenterApplicationState.CLOSED
        elif controller_state == "close_blocked":
            self._state = RecoveryCenterApplicationState.CLOSE_BLOCKED
        elif controller_state == "closing":
            self._state = RecoveryCenterApplicationState.CLOSING
        return self._state
