"""Single-instance guard for the local V9 desktop process.

The native backend uses a Windows named mutex. Tests may inject a deterministic
backend; no GitHub or network functionality exists in this module.
"""
from __future__ import annotations

import ctypes
import getpass
import hashlib
import os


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
            self._kernel32.CloseHandle(handle)
            raise InstanceAlreadyRunning("Aplikasi V9 sudah berjalan untuk pengguna ini.")
        self._handle = handle

    def close(self) -> None:
        handle = getattr(self, "_handle", None)
        if handle:
            self._kernel32.ReleaseMutex(handle)
            self._kernel32.CloseHandle(handle)
            self._handle = None


class SingleInstanceGuard:
    """Owns one mutex handle for the lifetime of the application."""

    def __init__(self, name: str | None = None, *, backend_factory=None):
        self.name = name or default_mutex_name()
        self._backend_factory = backend_factory or _WindowsMutexBackend
        self._backend = None

    @property
    def is_held(self) -> bool:
        return self._backend is not None

    def acquire(self) -> "SingleInstanceGuard":
        if self._backend is not None:
            raise RuntimeError("Guard ini sudah diakuisisi.")
        self._backend = self._backend_factory(self.name)
        return self

    def close(self) -> None:
        backend, self._backend = self._backend, None
        if backend is not None:
            backend.close()

    def __enter__(self) -> "SingleInstanceGuard":
        return self.acquire()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
