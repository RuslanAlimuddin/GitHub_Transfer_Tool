"""Lifecycle pekerjaan dan pembatalan kooperatif; tidak membuat thread atau jaringan."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from threading import RLock
from uuid import UUID
from .contracts import ContractError

class JobState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIAL = "partial"
    UNCERTAIN = "uncertain"

_TERMINAL = {JobState.CANCELLED, JobState.SUCCEEDED, JobState.FAILED, JobState.PARTIAL, JobState.UNCERTAIN}

@dataclass
class JobLifecycle:
    job_id: UUID
    state: JobState = JobState.PENDING
    progress: int = 0
    current_step: str = ""
    mutation_started: bool = False
    cancel_requested: bool = False
    _lock: RLock = field(default_factory=RLock, repr=False, compare=False)

    def start(self) -> None:
        with self._lock:
            if self.state != JobState.PENDING:
                raise ContractError("Pekerjaan hanya dapat dimulai dari status pending.")
            self.state = JobState.RUNNING

    def update_progress(self, progress: int, step: str = "") -> None:
        with self._lock:
            if self.state not in {JobState.RUNNING, JobState.CANCELLING}:
                raise ContractError("Progres hanya dapat diperbarui saat pekerjaan aktif.")
            if isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress <= 100 or progress < self.progress:
                raise ContractError("Progres harus naik monoton dalam rentang 0 sampai 100.")
            self.progress, self.current_step = progress, step

    def mark_mutation_started(self) -> None:
        with self._lock:
            if self.state != JobState.RUNNING:
                raise ContractError("Mutasi hanya dapat dimulai saat pekerjaan running.")
            self.mutation_started = True

    def request_cancel(self) -> bool:
        """True jika aman untuk berhenti; False jika mutasi sudah dimulai."""
        with self._lock:
            if self.state in _TERMINAL:
                return False
            self.cancel_requested = True
            if self.mutation_started:
                # Worker tetap harus menunggu respons/rekonsiliasi sebelum menentukan hasil akhir.
                self.state = JobState.CANCELLING
                return False
            self.state = JobState.CANCELLED
            return True

    def finish(self, state: JobState) -> None:
        with self._lock:
            if state not in _TERMINAL:
                raise ContractError("Status akhir pekerjaan tidak valid.")
            if self.state in _TERMINAL:
                raise ContractError("Pekerjaan sudah berstatus akhir.")
            if self.mutation_started and state == JobState.CANCELLED:
                raise ContractError(
                    "Pekerjaan yang sudah memulai mutasi tidak boleh berakhir sebagai cancelled; "
                    "hasilnya harus direkonsiliasi."
                )
            if self.cancel_requested and not self.mutation_started and state != JobState.CANCELLED:
                raise ContractError("Pembatalan yang aman harus berakhir sebagai cancelled.")
            self.state = state
            if state == JobState.SUCCEEDED:
                self.progress = 100
