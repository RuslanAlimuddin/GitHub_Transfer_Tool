"""Narrow UI-facing port and shutdown orchestration for Recovery Center."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .application_host import ApplicationHost
from .recovery_diagnostics_service import RecoveryDiagnosticsResult, RecoveryDiagnosticsService
from .worker_executor import ShutdownDeadline


@runtime_checkable
class RecoveryDiagnosticsReadPort(Protocol):
    """Least-privilege interface exposed to a page/controller."""

    def request_refresh(self) -> int: ...
    def poll_result(self) -> RecoveryDiagnosticsResult | None: ...


@runtime_checkable
class RecoveryDiagnosticsLifecyclePort(Protocol):
    """Internal composition-root capability; never injected into a page."""

    def begin_shutdown(self) -> None: ...
    def shutdown(self, deadline: ShutdownDeadline) -> None: ...


class RecoveryDiagnosticsClient:
    """Small facade; intentionally hides service lifecycle and engine references."""

    def __init__(self, service: RecoveryDiagnosticsService):
        if not isinstance(service, RecoveryDiagnosticsService):
            raise TypeError("service harus RecoveryDiagnosticsService.")
        self.__service = service

    def request_refresh(self) -> int:
        return self.__service.request_refresh()

    def poll_result(self) -> RecoveryDiagnosticsResult | None:
        return self.__service.poll_result()



class RecoveryCenterShutdownOrchestrator:
    """Stop diagnostics first, then let ApplicationHost close its journal/guard.

    A single absolute monotonic deadline is created by the caller and shared
    with both phases. A diagnostics timeout aborts before host shutdown begins.
    """

    def __init__(self, diagnostics: RecoveryDiagnosticsLifecyclePort, host: ApplicationHost):
        if not isinstance(diagnostics, RecoveryDiagnosticsLifecyclePort):
            raise TypeError("diagnostics harus memenuhi RecoveryDiagnosticsLifecyclePort.")
        if not isinstance(host, ApplicationHost):
            raise TypeError("host harus ApplicationHost.")
        self._diagnostics = diagnostics
        self._host = host
        # A completed phase is durable lifecycle evidence. Do not repeat a
        # successful diagnostics stop merely because the shared deadline
        # expired before the host phase could begin.
        self._diagnostics_stopped = False

    @property
    def diagnostics_stopped(self) -> bool:
        return self._diagnostics_stopped

    def begin_shutdown(self) -> None:
        """Attempt both admission closures, even if one boundary fails.

        Shutdown is fail-closed: a failure is reported to the caller, but it
        must not prevent the other subsystem from rejecting new work.
        Repeated calls are expected to be idempotent at both boundaries.
        """
        errors = []
        for close_admission in (
            self._host.begin_shutdown,
            self._diagnostics.begin_shutdown,
        ):
            try:
                close_admission()
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise RuntimeError(
                "Shutdown admission belum dapat dipastikan tertutup seluruhnya."
            ) from errors[0]

    def shutdown(self, deadline: ShutdownDeadline) -> None:
        if not isinstance(deadline, ShutdownDeadline):
            raise TypeError("deadline harus ShutdownDeadline.")
        # Idempotently close admission before waiting for diagnostics. The
        # composition root may call begin_shutdown on the Tk main thread first.
        self.begin_shutdown()
        if not self._diagnostics_stopped:
            self._diagnostics.shutdown(deadline)
            # shutdown() returning successfully is the lifecycle port's
            # contract that its worker is joined, not merely signalled.
            self._diagnostics_stopped = True
        if deadline.expired:
            # Never enter ApplicationHost shutdown with an exhausted budget.
            # Keep the completed diagnostics phase recorded for a fresh retry.
            raise TimeoutError("Shutdown deadline habis setelah diagnostics berhenti.")
        # Pass the same absolute deadline object. ApplicationHost must not
        # manufacture a fresh relative deadline from the remaining duration.
        self._host.shutdown(deadline=deadline)
