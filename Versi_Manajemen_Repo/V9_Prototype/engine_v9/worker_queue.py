"""Host-gated in-memory worker queue for the local/mock-only V9 engine.

This module schedules work but deliberately creates no thread and performs no
network I/O. A desktop worker may consume QueuedJob items from this queue.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from threading import Lock, RLock
from typing import Callable
from uuid import UUID

from .jobs import JobLifecycle, JobState


class WorkerQueueError(RuntimeError):
    """Base error for worker queue admission and execution."""


class WorkerQueueClosed(WorkerQueueError):
    """The queue no longer accepts or yields pending work."""


class WorkerQueueFull(WorkerQueueError):
    """The configured pending-job capacity has been reached."""


class WorkerQueueState(str, Enum):
    OPEN = "open"
    CLOSED = "closed"


@dataclass
class QueuedJob:
    """One deferred task; execution occurs only when a worker consumes it."""

    job: JobLifecycle
    task: Callable
    args: tuple
    kwargs: dict
    _run_lock: Lock = field(default_factory=Lock, repr=False, compare=False)
    _has_run: bool = field(default=False, init=False, repr=False, compare=False)

    def run(self):
        """Execute once and ensure an escaping exception cannot leave a live job."""
        with self._run_lock:
            if self._has_run:
                raise WorkerQueueError("QueuedJob hanya dapat dijalankan satu kali.")
            self._has_run = True
        try:
            result = self.task(*self.args, job=self.job, **self.kwargs)
        except BaseException:
            self._finish_after_error()
            raise
        if self.job.state not in {
            JobState.CANCELLED, JobState.SUCCEEDED, JobState.FAILED,
            JobState.PARTIAL, JobState.UNCERTAIN,
        }:
            self._finish_unresolved()
            raise WorkerQueueError(
                "Task kembali tanpa menyelesaikan JobLifecycle; pekerjaan difinalisasi fail-closed."
            )
        return result

    def _finish_after_error(self):
        if self.job.state in {
            JobState.CANCELLED, JobState.SUCCEEDED, JobState.FAILED,
            JobState.PARTIAL, JobState.UNCERTAIN,
        }:
            return
        self._finish_unresolved()

    def _finish_unresolved(self):
        if self.job.state is JobState.PENDING:
            self.job.start()
        if self.job.state in {JobState.RUNNING, JobState.CANCELLING}:
            final_state = JobState.UNCERTAIN if self.job.mutation_started else JobState.FAILED
            self.job.finish(final_state)


class HostWorkerQueue:
    """Bounded queue whose only public admission path passes through ApplicationHost.

    The host's lifecycle lock serializes enqueue against shutdown. Closing the
    queue cancels every item that has not yet been taken by a worker. An item
    already taken is considered active and must be stopped/joined by worker_stop;
    any unresolved coordinator lease is quarantined by ApplicationHost.
    """

    def __init__(self, max_pending: int = 100):
        if isinstance(max_pending, bool) or not isinstance(max_pending, int) or max_pending < 1:
            raise ValueError("max_pending harus bilangan bulat positif.")
        self.max_pending = max_pending
        self._lock = RLock()
        self._items: deque[QueuedJob] = deque()
        self._state = WorkerQueueState.OPEN

    @property
    def state(self) -> WorkerQueueState:
        with self._lock:
            return self._state

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._items)

    def submit(self, host, task: Callable, *args, operation_id: UUID,
               job: JobLifecycle | None = None, **kwargs) -> UUID:
        """Submit through host.submit_job; direct queue insertion is private."""
        if not callable(getattr(host, "submit_job", None)):
            raise TypeError("host harus menyediakan submit_job().")
        if not callable(task):
            raise TypeError("task harus callable.")
        if not isinstance(operation_id, UUID):
            raise TypeError("operation_id harus UUID.")
        if "job" in kwargs:
            raise TypeError("Argumen job dikelola oleh HostWorkerQueue.")
        lifecycle = job or JobLifecycle(operation_id)
        if not isinstance(lifecycle, JobLifecycle) or lifecycle.job_id != operation_id:
            raise ValueError("JobLifecycle harus cocok dengan operation_id.")
        if lifecycle.state is not JobState.PENDING:
            raise ValueError("Job yang dimasukkan ke antrean harus berstatus PENDING.")
        item = QueuedJob(lifecycle, task, tuple(args), dict(kwargs))
        return host.submit_job(self._enqueue, item)

    def _enqueue(self, item: QueuedJob) -> UUID:
        with self._lock:
            if self._state is not WorkerQueueState.OPEN:
                raise WorkerQueueClosed("Antrean worker sudah ditutup.")
            if len(self._items) >= self.max_pending:
                raise WorkerQueueFull("Kapasitas antrean worker sudah penuh.")
            self._items.append(item)
            return item.job.job_id

    def take_next(self) -> QueuedJob | None:
        """Non-blocking worker handoff; returns None when no work is available."""
        with self._lock:
            if self._state is WorkerQueueState.CLOSED or not self._items:
                return None
            return self._items.popleft()

    def close(self) -> tuple[UUID, ...]:
        """Close admission and cancel all work not yet taken by a worker."""
        with self._lock:
            if self._state is WorkerQueueState.CLOSED:
                return ()
            self._state = WorkerQueueState.CLOSED
            pending = tuple(self._items)
            self._items.clear()
        cancelled = []
        for item in pending:
            if item.job.request_cancel():
                cancelled.append(item.job.job_id)
            elif item.job.state not in {
                JobState.CANCELLED, JobState.SUCCEEDED, JobState.FAILED,
                JobState.PARTIAL, JobState.UNCERTAIN,
            }:
                # An impossible queued-but-mutating state must not be silently
                # discarded. Preserve uncertainty for diagnostics/recovery.
                item._finish_after_error()
        return tuple(cancelled)
