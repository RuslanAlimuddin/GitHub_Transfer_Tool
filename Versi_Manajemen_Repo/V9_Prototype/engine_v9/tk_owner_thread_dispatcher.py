"""Bounded, main-thread Tk callback dispatcher for blocking lifecycle workers.

The Tk event loop is the only thread that drains callbacks. Worker threads
enqueue a request and wait; they never call root.after() themselves.
"""
from __future__ import annotations

from threading import Event, Lock, get_ident
from collections import deque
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
        self._running = 0
        self._closed = False

    @property
    def is_closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def pending_count(self) -> int:
        with self._lock:
            return sum(task["state"] == "PENDING" for task in self._pending)

    @property
    def running_count(self) -> int:
        with self._lock:
            return self._running

    def dispatch(self, callback: Callable[[], object], timeout_seconds: float):
        if not callable(callback):
            raise TypeError("callback harus callable.")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds harus positif.")
        # Closed is checked before the owner-thread fast path as well: no
        # callback may run after teardown has committed.
        with self._lock:
            if self._closed:
                raise RuntimeError("Owner-thread dispatcher sudah ditutup.")
            if get_ident() == self.owner_thread_id:
                inline = True
            else:
                inline = False
                if sum(item["state"] == "PENDING" for item in self._pending) >= self._max_pending:
                    raise RuntimeError("Antrean owner-thread dispatcher penuh.")
                task = {"callback": callback, "state": "PENDING", "error": None, "done": Event()}
                self._pending.append(task)
        if inline:
            return callback()

        if not task["done"].wait(float(timeout_seconds)):
            with self._lock:
                if task["state"] == "PENDING":
                    task["state"] = "CANCELLED"
                    raise TimeoutError("Callback owner-thread timeout dan dibatalkan.")
                # RUNNING callbacks are synchronous on the owner thread.
                # Once started, wait for the actual terminal result.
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
                if self._closed or not self._pending:
                    break
                task = self._pending.popleft()
                if task["state"] != "PENDING":
                    continue
                task["state"] = "RUNNING"
                self._running += 1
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
                with self._lock:
                    self._running -= 1
                task["done"].set()
            processed += 1
        return processed

    def close_after_drain(self) -> None:
        """Atomically close admission only when no callback is pending/running."""
        if get_ident() != self.owner_thread_id:
            raise RuntimeError("Dispatcher hanya dapat ditutup owner thread.")
        with self._lock:
            if self._closed:
                return
            if self._running or any(task["state"] == "PENDING" for task in self._pending):
                raise RuntimeError("Dispatcher masih memiliki callback yang belum selesai.")
            self._closed = True

    def close(self) -> None:
        if get_ident() != self.owner_thread_id:
            raise RuntimeError("Dispatcher hanya dapat ditutup owner thread.")
        with self._lock:
            if self._closed:
                return
            if self._running:
                raise RuntimeError("Dispatcher tidak dapat ditutup saat callback masih berjalan.")
            self._closed = True
            while self._pending:
                task = self._pending.popleft()
                if task["state"] == "PENDING":
                    task["state"] = "CANCELLED"
                    task["done"].set()
