"""Single-instance guard for the local V9 desktop process.

The native backend uses a Windows named mutex. Tests may inject a deterministic
backend; no GitHub or network functionality exists in this module.
"""
from __future__ import annotations

import ctypes
import getpass
import hashlib
import os
import threading


class InstanceAlreadyRunning(RuntimeError):
    """Another V9 process already owns the per-user mutex."""


def default_mutex_name(username: str | None = None) -> str:
    identity = (username or getpass.getuser()).strip().casefold()
    if not identity:
        raise ValueError("Identitas pengguna tidak boleh kosong.")
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    return "Local\\GitHubTransferTool.V9." + digest


class _WindowsMutexBackend:
    ERROR_ALREADY_EXISTS = 183

    def __init__(self, name: str):
        if os.name != "nt":
            raise OSError("Named mutex native hanya tersedia pada Windows.")
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
        self._kernel32.CreateMutexW.restype = ctypes.c_void_p
        self._kernel32.ReleaseMutex.argtypes = (ctypes.c_void_p,)
        self._kernel32.ReleaseMutex.restype = ctypes.c_bool
        self._kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        self._kernel32.CloseHandle.restype = ctypes.c_bool

        ctypes.set_last_error(0)
        handle = self._kernel32.CreateMutexW(None, True, name)
        error = ctypes.get_last_error()
        if not handle:
            raise OSError(error, "CreateMutexW gagal.")
        if error == self.ERROR_ALREADY_EXISTS:
            # This thread did not acquire ownership. Close only the extra
            # process handle; do not call ReleaseMutex.
            if not self._kernel32.CloseHandle(handle):
                close_error = ctypes.get_last_error()
                raise OSError(close_error, "CloseHandle pada mutex yang sudah ada gagal.")
            raise InstanceAlreadyRunning("Aplikasi V9 sudah berjalan untuk pengguna ini.")
        self._handle = handle
        self._mutex_released = False
        # Windows mutex ownership belongs to the thread that creates it
        # with bInitialOwner=True; ReleaseMutex must run on that same thread.
        self._owner_thread_id = threading.get_ident()

    def close(self) -> None:
        """Release ownership and close the handle, preserving retry state.

        ReleaseMutex and CloseHandle are separate native effects. If the first
        succeeds but the second fails, a retry must not ReleaseMutex again.
        """
        handle = self._handle
        if not handle:
            return
        if not self._mutex_released:
            if threading.get_ident() != self._owner_thread_id:
                raise RuntimeError(
                    "Windows mutex harus dilepas oleh thread yang melakukan acquire."
                )
            if not self._kernel32.ReleaseMutex(handle):
                error = ctypes.get_last_error()
                raise OSError(error, "ReleaseMutex gagal.")
            self._mutex_released = True
        if not self._kernel32.CloseHandle(handle):
            error = ctypes.get_last_error()
            raise OSError(error, "CloseHandle gagal.")
        self._handle = None


class SingleInstanceGuard:
    """Owns one mutex handle for the lifetime of the application."""

    def __init__(self, name: str | None = None, *, backend_factory=None):
        self.name = name or default_mutex_name()
        self._backend_factory = backend_factory or _WindowsMutexBackend
        self._backend = None
        self._ownership_uncertain = False
        self._owner_thread_id = None

    @property
    def owner_thread_id(self) -> int | None:
        """Thread identity that acquired the current backend, if any."""
        return self._owner_thread_id

    @property
    def is_held(self) -> bool:
        # Conservative: a backend reference retained after a failed close is
        # not proof the mutex is still owned, but it is not proof of release.
        return self._backend is not None

    @property
    def ownership_state(self) -> str:
        if self._backend is None:
            return "RELEASED"
        return "UNKNOWN" if self._ownership_uncertain else "HELD"

    def acquire(self) -> "SingleInstanceGuard":
        if self._backend is not None:
            raise RuntimeError("Guard ini sudah diakuisisi.")
        backend = self._backend_factory(self.name)
        # Register only after backend acquisition succeeds. Native Windows
        # mutex ownership is thread-affine; the host uses this identity to
        # validate dispatcher delivery before invoking backend.close().
        self._backend = backend
        self._owner_thread_id = threading.get_ident()
        return self

    def close(self) -> None:
        backend = self._backend
        if backend is None:
            return
        try:
            backend.close()
        except Exception:
            # Keep the exact backend/handle for a safe, idempotent retry.
            self._ownership_uncertain = True
            raise
        else:
            self._backend = None
            self._owner_thread_id = None
            self._ownership_uncertain = False

    def __enter__(self) -> "SingleInstanceGuard":
        return self.acquire()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
