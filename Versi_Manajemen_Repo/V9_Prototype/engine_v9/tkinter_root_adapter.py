"""Thin, headless-testable adapter around a real Tk root.

The adapter owns only Tk root scheduling, WM_DELETE_WINDOW registration and
root destruction. It does not create a Tk instance or run mainloop().
"""
from __future__ import annotations

from threading import get_ident
from typing import Callable, Protocol


class TkRootPort(Protocol):
    def after(self, milliseconds: int, callback: Callable[[], object]): ...
    def after_cancel(self, after_id) -> None: ...
    def protocol(self, name: str, callback: Callable[[], object]) -> object: ...
    def destroy(self) -> None: ...


class TkinterRootLifecycleAdapter:
    """Expose the root port consumed by RecoveryCenterApplication.

    The application bootstrap remains the sole owner of Tk() and mainloop().
    All methods are main-thread-only because Tk is not thread-safe.
    """

    def __init__(self, root: TkRootPort):
        required = ("after", "after_cancel", "protocol", "destroy")
        if any(not callable(getattr(root, name, None)) for name in required):
            raise TypeError("root harus menyediakan after(), after_cancel(), protocol(), dan destroy().")
        self._root = root
        self._main_thread_id = get_ident()
        self._close_handler: Callable[[], object] | None = None
        self._close_installed = False
        self._destroyed = False

    def _assert_main_thread(self) -> None:
        if get_ident() != self._main_thread_id:
            raise RuntimeError("Operasi Tk root hanya boleh dari main thread.")

    def after(self, milliseconds: int, callback: Callable[[], object]):
        self._assert_main_thread()
        if self._destroyed:
            raise RuntimeError("Root sudah dihancurkan.")
        if not callable(callback):
            raise TypeError("callback after harus callable.")

        def guarded_callback():
            self._assert_main_thread()
            if not self._destroyed:
                callback()

        return self._root.after(milliseconds, guarded_callback)

    def after_cancel(self, after_id) -> None:
        self._assert_main_thread()
        if self._destroyed:
            return
        self._root.after_cancel(after_id)

    def install_close_handler(self, callback: Callable[[], object]) -> None:
        self._assert_main_thread()
        if not callable(callback):
            raise TypeError("close handler harus callable.")
        if self._destroyed:
            raise RuntimeError("Tidak dapat memasang handler pada root yang sudah dihancurkan.")
        if self._close_installed:
            raise RuntimeError("WM_DELETE_WINDOW handler hanya boleh dipasang sekali.")
        self._close_handler = callback
        self._root.protocol("WM_DELETE_WINDOW", self._dispatch_close)
        self._close_installed = True

    def set_close_handler(self, callback: Callable[[], object]) -> None:
        """Replace the active callback without registering WM_DELETE_WINDOW twice.

        The entrypoint installs a safe root-destroy fallback before constructing
        the application. Bootstrap later replaces that fallback with its
        coordinated shutdown handler.
        """
        self._assert_main_thread()
        if not callable(callback):
            raise TypeError("close handler harus callable.")
        if self._destroyed:
            raise RuntimeError("Tidak dapat mengubah handler pada root yang sudah dihancurkan.")
        if not self._close_installed:
            raise RuntimeError("WM_DELETE_WINDOW handler belum dipasang.")
        self._close_handler = callback

    def _dispatch_close(self) -> None:
        self._assert_main_thread()
        if self._destroyed or self._close_handler is None:
            return
        # Repeated close requests are intentionally forwarded. The lifecycle
        # controller ignores duplicates while CLOSING and permits retry from
        # CLOSE_BLOCKED after the user closes again.
        self._close_handler()

    def destroy(self) -> None:
        self._assert_main_thread()
        if self._destroyed:
            return
        self._root.destroy()
        self._destroyed = True

    @property
    def destroyed(self) -> bool:
        return self._destroyed

    @property
    def close_handler_installed(self) -> bool:
        return self._close_installed
