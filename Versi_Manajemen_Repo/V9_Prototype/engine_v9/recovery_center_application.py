"""Composition root for the future read-only Recovery Center lifecycle.

No Tkinter import is required: the real Tk root is injected through its tiny
scheduler/destroy port. This keeps lifecycle ordering testable headlessly.
"""
from __future__ import annotations

from enum import Enum
from typing import Callable, Protocol

from .application_host import ApplicationHost, HostState
from .recovery_diagnostics import RecoveryDiagnostics
from .recovery_diagnostics_adapter import (
    RecoveryCenterShutdownOrchestrator,
    RecoveryDiagnosticsClient,
    RecoveryDiagnosticsPort,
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
        self._state = RecoveryCenterApplicationState.NEW
        self._startup_cleanup_error_codes: tuple[str, ...] = ()

    @property
    def state(self) -> RecoveryCenterApplicationState:
        return self._state

    @property
    def diagnostics_port(self) -> RecoveryDiagnosticsPort:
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

    def start(self) -> "RecoveryCenterApplication":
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
            self._orchestrator = RecoveryCenterShutdownOrchestrator(self._client, self._host)
            self._controller = RecoveryCenterTkController(
                self._client,
                self._orchestrator,
                self._root,
                on_result=self._on_result,
                on_shutdown_blocked=self._controller_shutdown_blocked,
                on_destroy=self._controller_destroy,
            )
            self._state = RecoveryCenterApplicationState.RUNNING
            return self
        except BaseException as exc:
            self._state = RecoveryCenterApplicationState.STARTUP_BLOCKED
            self._cleanup_partial_startup()
            raise RecoveryCenterApplicationStartupError(
                "Startup Recovery Center gagal; status cleanup harus diperiksa."
            ) from exc

    def _cleanup_partial_startup(self) -> None:
        deadline = ShutdownDeadline.after(self._shutdown_timeout_seconds)
        errors = []
        # A service may have been partially constructed/started. Stop it before
        # allowing ApplicationHost to checkpoint or close its journal.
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
            self._destroy_root()
        else:
            self._state = RecoveryCenterApplicationState.STARTUP_BLOCKED
            self._on_shutdown_blocked(
                "Startup gagal dan cleanup belum aman. Jendela, journal, dan guard dipertahankan."
            )

    def _destroy_root(self) -> None:
        # Called synchronously during startup cleanup on the thread that
        # created the root, or by the controller on the Tk main thread.
        self._root.destroy()

    def _controller_destroy(self) -> None:
        self._state = RecoveryCenterApplicationState.CLOSED
        self._destroy_root()

    def _controller_shutdown_blocked(self, message: str) -> None:
        self._state = RecoveryCenterApplicationState.CLOSE_BLOCKED
        self._on_shutdown_blocked(message)

    def begin_shutdown(self, timeout_seconds: float | None = None) -> None:
        if self._state is RecoveryCenterApplicationState.CLOSED:
            return
        if self._controller is None:
            # Partial startup has no UI controller; retry ordered cleanup.
            self._cleanup_partial_startup()
            return
        controller_state = self._controller.state.value
        if controller_state == "closing":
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
