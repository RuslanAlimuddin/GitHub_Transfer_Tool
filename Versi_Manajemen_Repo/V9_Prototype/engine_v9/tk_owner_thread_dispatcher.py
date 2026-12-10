"""Bounded, main-thread Tk callback dispatcher for blocking lifecycle workers.

The Tk event loop is the only thread that drains callbacks. Worker threads
enqueue a request and wait; they never call root.after() themselves.
"""
from __future__ import annotations

from collections import deque
from threading import Event, Lock, get_ident
from typing import Callable


class TkOwnerThreadDispatcher:
    def __init__(self, *, owner_thread_id: int | None = None, max_pending: int = 16):
        if isinstance(max_pending, bool) or not isinstance(max_pending, int) or max_pending < 1:
            raise ValueError("max_pending harus bilangan bulat positif.")
        self.owner_thread_id = get_ident() if owner_thread_id is None else owner_thread_id
        if isinstance(self.owner_thread_id, bool) or not isinstance(self.owner_thread_id, int):
            raise TypeError("owner_thread_id harus integer.")
        self._max_pending = max_pending
        self._lock = Lock()
        self._pending = deque()
        self._closed = False

    def dispatch(self, callback: Callable[[], object], timeout_seconds: float):
        if not callable(callback):
            raise TypeError("callback harus callable.")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds harus positif.")
        if get_ident() == self.owner_thread_id:
            return callback()

        task = {"callback": callback, "state": "PENDING", "error": None, "done": Event()}
        with self._lock:
            if self._closed:
                raise RuntimeError("Owner-thread dispatcher sudah ditutup.")
            if len(self._pending) >= self._max_pending:
                raise RuntimeError("Antrean owner-thread dispatcher penuh.")
            self._pending.append(task)

        if not task["done"].wait(float(timeout_seconds)):
            with self._lock:
                if task["state"] == "PENDING":
                    task["state"] = "CANCELLED"
                    raise TimeoutError("Callback owner-thread timeout dan dibatalkan.")
                # Once execution starts it must reach a terminal state. The
                # callback is synchronous and must not yield to arbitrary UI work.
            task["done"].wait()
        if task["state"] == "FAILED":
            raise RuntimeError("Callback owner-thread gagal.") from task["error"]
        if task["state"] == "CANCELLED":
            raise TimeoutError("Callback owner-thread dibatalkan.")
        if task["state"] != "COMPLETED":
            raise RuntimeError("Status callback owner-thread tidak terminal.")
        return None

    def drain(self, *, limit: int | None = None) -> int:
        if get_ident() != self.owner_thread_id:
            raise RuntimeError("Queue dispatcher hanya boleh diproses owner thread.")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
            raise ValueError("limit harus integer positif.")
        processed = 0
        while limit is None or processed < limit:
            with self._lock:
                if not self._pending:
                    break
                task = self._pending.popleft()
                if task["state"] != "PENDING":
                    continue
                task["state"] = "RUNNING"
            try:
                task["callback"]()
            except BaseException as exc:
                with self._lock:
                    task["error"] = exc
                    task["state"] = "FAILED"
            else:
                with self._lock:
                    task["state"] = "COMPLETED"
            finally:
                task["done"].set()
            processed += 1
        return processed

    def close(self) -> None:
        if get_ident() != self.owner_thread_id:
            raise RuntimeError("Dispatcher hanya dapat ditutup owner thread.")
        with self._lock:
            self._closed = True
            while self._pending:
                task = self._pending.popleft()
                if task["state"] == "PENDING":
                    task["state"] = "CANCELLED"
                    task["done"].set()
