"""Threaded executor for the local/mock-only V9 HostWorkerQueue."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Event, Lock, Thread
from math import isfinite
from time import monotonic
from typing import Callable

from .worker_queue import HostWorkerQueue, QueuedJob, WorkerQueueState


class WorkerExecutorError(RuntimeError):
    """Invalid executor lifecycle or configuration."""


class ShutdownDeadlineExceeded(WorkerExecutorError):
    """One or more worker threads did not stop before the deadline."""

    def __init__(self, alive_workers: tuple[str, ...], active_jobs: tuple[str, ...]):
        self.alive_workers = alive_workers
        self.active_jobs = active_jobs
        super().__init__(
            "Shutdown deadline terlewati; worker masih aktif: "
            + ", ".join(alive_workers)
        )


@dataclass(frozen=True)
class ShutdownDeadline:
    """Absolute monotonic deadline shared by all shutdown/join operations."""

    expires_at: float

    @classmethod
    def after(cls, timeout_seconds: float) -> "ShutdownDeadline":
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise ValueError("timeout_seconds harus angka positif.")
        if not isfinite(float(timeout_seconds)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds harus finite dan lebih besar dari nol.")
        return cls(monotonic() + float(timeout_seconds))

    def remaining(self) -> float:
        return max(0.0, self.expires_at - monotonic())

    @property
    def expired(self) -> bool:
        return self.remaining() <= 0


class WorkerExecutor:
    """Consumes queued jobs on bounded worker threads.

    Tasks are cooperative: Python threads cannot safely be force-killed. On a
    deadline miss the executor reports live workers; ApplicationHost must keep
    its single-instance guard and journal open until those workers stop.
    """

    def __init__(
        self,
        queue: HostWorkerQueue,
        *,
        max_workers: int = 1,
        idle_poll_seconds: float = 0.025,
        on_error: Callable[[QueuedJob, BaseException], object] | None = None,
    ):
        if not isinstance(queue, HostWorkerQueue):
            raise TypeError("queue harus HostWorkerQueue.")
        if isinstance(max_workers, bool) or not isinstance(max_workers, int) or max_workers < 1:
            raise ValueError("max_workers harus bilangan bulat positif.")
        if isinstance(idle_poll_seconds, bool) or not isinstance(idle_poll_seconds, (int, float)) or idle_poll_seconds <= 0:
            raise ValueError("idle_poll_seconds harus positif.")
        if on_error is not None and not callable(on_error):
            raise TypeError("on_error harus callable.")
        self.queue = queue
        self.max_workers = max_workers
        self.idle_poll_seconds = float(idle_poll_seconds)
        self.on_error = on_error
        self._stop = Event()
        self._lock = Lock()
        self._threads: list[Thread] = []
        self._errors: list[tuple[str, str, str]] = []
        self._started = False

    @property
    def is_started(self) -> bool:
        with self._lock:
            return self._started

    @property
    def alive_workers(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(t.name for t in self._threads if t.is_alive())

    @property
    def errors(self) -> tuple[tuple[str, str, str], ...]:
        with self._lock:
            return tuple(self._errors)

    def start(self) -> None:
        with self._lock:
            if self._started:
                raise WorkerExecutorError("WorkerExecutor hanya dapat dimulai satu kali.")
            if self.queue.state is WorkerQueueState.CLOSED:
                raise WorkerExecutorError("Tidak dapat memulai executor dengan queue tertutup.")
            self._started = True
            try:
                for index in range(self.max_workers):
                    thread = Thread(
                        target=self._run,
                        name=f"V9Worker-{index + 1}",
                        daemon=True,
                    )
                    self._threads.append(thread)
                    thread.start()
            except BaseException:
                self._stop.set()
                raise

    def _run(self) -> None:
        while not self._stop.is_set():
            item = self.queue.take_next()
            if item is None:
                if self.queue.state is WorkerQueueState.CLOSED:
                    return
                self._stop.wait(self.idle_poll_seconds)
                continue
            try:
                item.run()
            except BaseException as exc:
                with self._lock:
                    self._errors.append((str(item.job.job_id), type(exc).__name__, str(exc)))
                if self.on_error is not None:
                    try:
                        self.on_error(item, exc)
                    except BaseException as callback_exc:
                        with self._lock:
                            self._errors.append((
                                str(item.job.job_id), type(callback_exc).__name__,
                                "on_error: " + str(callback_exc),
                            ))

    def stop(self, deadline: ShutdownDeadline) -> tuple[str, ...]:
        if not isinstance(deadline, ShutdownDeadline):
            raise TypeError("deadline harus ShutdownDeadline.")
        self._stop.set()
        with self._lock:
            threads = tuple(self._threads)
        for thread in threads:
            thread.join(deadline.remaining())
            if deadline.expired:
                break
        alive = tuple(thread.name for thread in threads if thread.is_alive())
        if alive:
            active = tuple(
                str(job_id)
                for job_id in self.queue.active_job_ids
            )
            raise ShutdownDeadlineExceeded(alive, active)
        return alive
