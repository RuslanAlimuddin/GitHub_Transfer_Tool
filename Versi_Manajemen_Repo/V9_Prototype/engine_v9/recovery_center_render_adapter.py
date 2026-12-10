"""Transactional boundary for read-only Recovery Center view rendering.

The UI toolkit adapter is responsible for staging detached widgets and making
commit/rollback atomic from the user's perspective. This module owns lifecycle
and safe outcomes, not toolkit-specific widget construction.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Protocol

from .recovery_center_presentation import RecoveryCenterView


class RecoveryCenterRenderPort(Protocol):
    def prepare(self, view: RecoveryCenterView) -> object: ...
    def commit(self, prepared: object) -> None: ...
    def rollback(self, prepared: object) -> None: ...


class RecoveryCenterRenderStatus(str, Enum):
    COMMITTED = "committed"
    FAILED_ROLLED_BACK = "failed_rolled_back"
    STATE_UNKNOWN = "state_unknown"


@dataclass(frozen=True)
class RecoveryCenterRenderResult:
    status: RecoveryCenterRenderStatus
    error_code: str
    current_view: RecoveryCenterView | None
    last_good_view: RecoveryCenterView | None


class RecoveryCenterRenderAdapter:
    """Prepare/commit/rollback boundary with a retained trusted view.

    A render port must stage changes without touching the visible view during
    prepare(). commit() must publish the staged view as one logical replacement.
    If commit fails, rollback() must restore the previously visible view.
    """

    def __init__(self, port: RecoveryCenterRenderPort):
        for name in ("prepare", "commit", "rollback"):
            if not callable(getattr(port, name, None)):
                raise TypeError("Render port harus menyediakan prepare/commit/rollback.")
        self._port = port
        self._last_good_view: RecoveryCenterView | None = None
        self._current_view: RecoveryCenterView | None = None
        self._state_unknown = False

    @property
    def last_good_view(self) -> RecoveryCenterView | None:
        return self._last_good_view

    @property
    def current_view(self) -> RecoveryCenterView | None:
        return self._current_view

    @property
    def state_unknown(self) -> bool:
        return self._state_unknown

    def present(self, view: RecoveryCenterView) -> RecoveryCenterRenderResult:
        if not isinstance(view, RecoveryCenterView):
            return self._result(
                RecoveryCenterRenderStatus.FAILED_ROLLED_BACK,
                "PRESENTATION_PAYLOAD_INVALID",
            )
        try:
            prepared = self._port.prepare(view)
        except Exception:
            return self._result(
                RecoveryCenterRenderStatus.FAILED_ROLLED_BACK,
                "PRESENTATION_PREPARE_FAILED",
            )
        try:
            self._port.commit(prepared)
        except Exception:
            try:
                self._port.rollback(prepared)
            except Exception:
                self._current_view = None
                self._state_unknown = True
                return self._result(
                    RecoveryCenterRenderStatus.STATE_UNKNOWN,
                    "PRESENTATION_ROLLBACK_FAILED",
                )
            # A rollback after an already-unknown state only restores that
            # unknown prior state; it cannot prove the last-good view is visible.
            if self._state_unknown:
                self._current_view = None
                return self._result(
                    RecoveryCenterRenderStatus.STATE_UNKNOWN,
                    "PRESENTATION_STATE_REMAINS_UNKNOWN",
                )
            # In a known state, successful rollback restores the prior view.
            self._current_view = self._last_good_view
            return self._result(
                RecoveryCenterRenderStatus.FAILED_ROLLED_BACK,
                "PRESENTATION_COMMIT_FAILED",
            )
        self._current_view = view
        self._last_good_view = view
        self._state_unknown = False
        return self._result(RecoveryCenterRenderStatus.COMMITTED, "NONE")

    def _result(self, status, error_code):
        return RecoveryCenterRenderResult(
            status=status,
            error_code=error_code,
            current_view=self._current_view,
            last_good_view=self._last_good_view,
        )
