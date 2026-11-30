"""Model data dan pemeriksaan precondition untuk Engine V9.
Modul ini murni lokal: tidak mengirim permintaan ke GitHub dan tidak mengubah file.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Sequence
from uuid import UUID

class ContractError(ValueError):
    """Input kontrak tidak memenuhi aturan keselamatan."""

class OperationStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PARTIAL = "partial"
    UNCERTAIN = "uncertain"
    CONFLICT = "conflict"

@dataclass(frozen=True)
class RepositoryIdentity:
    owner_login: str
    repo_name: str
    repository_id: Optional[int] = None

    def __post_init__(self) -> None:
        owner, name = self.owner_login.strip(), self.repo_name.strip()
        if not owner or not name or "/" in owner or "/" in name:
            raise ContractError("Identitas repository harus berisi owner dan nama yang valid.")
        if self.repository_id is not None and self.repository_id <= 0:
            raise ContractError("repository_id harus bilangan positif.")
        object.__setattr__(self, "owner_login", owner)
        object.__setattr__(self, "repo_name", name)

    @property
    def full_name(self) -> str:
        return f"{self.owner_login}/{self.repo_name}"

    @property
    def protection_key(self) -> str:
        return f"id:{self.repository_id}" if self.repository_id is not None else f"name:{self.full_name.casefold()}"

@dataclass(frozen=True)
class SnapshotState:
    repository: RepositoryIdentity
    branch_name: str
    head_sha: str
    tree_complete: bool
    captured_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        from .validation import validate_branch_name
        validate_branch_name(self.branch_name)
        if not self.head_sha.strip():
            raise ContractError("Branch dan HEAD SHA wajib tersedia.")
        if self.captured_at.tzinfo is None:
            raise ContractError("captured_at harus memiliki zona waktu.")

@dataclass(frozen=True)
class PathPrecondition:
    path: str
    expected_state: str
    expected_sha: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.path or self.path.startswith("/") or "\\" in self.path:
            raise ContractError("Path harus relatif dan menggunakan slash POSIX.")
        if any(part in ("", ".", "..") for part in self.path.split("/")):
            raise ContractError("Path mengandung segmen yang tidak diizinkan.")
        if self.expected_state not in {"absent", "present"}:
            raise ContractError("expected_state harus absent atau present.")
        if self.expected_state == "present" and not self.expected_sha:
            raise ContractError("SHA wajib untuk path yang diharapkan sudah ada.")
        if self.expected_state == "absent" and self.expected_sha is not None:
            raise ContractError("Path absent tidak boleh memiliki expected_sha.")

@dataclass(frozen=True)
class MutationPlan:
    operation_id: UUID
    operation_type: str
    repository: RepositoryIdentity
    branch_name: str
    expected_head_sha: str
    path_preconditions: Sequence[PathPrecondition] = ()
    requires_complete_tree: bool = False
    payload_fingerprint: str = ""

    def __post_init__(self) -> None:
        from .validation import validate_branch_name
        validate_branch_name(self.branch_name)
        if not self.operation_type.strip():
            raise ContractError("Jenis operasi wajib diisi.")
        if not self.expected_head_sha.strip():
            raise ContractError("expected_head_sha wajib diisi untuk operasi mutasi.")
        paths = [item.path for item in self.path_preconditions]
        if len(paths) != len(set(paths)):
            raise ContractError("Path precondition duplikat tidak diizinkan.")

@dataclass(frozen=True)
class AppError:
    category: str
    message: str
    operation: str
    http_status: Optional[int] = None
    retryable: bool = False
    request_id: Optional[str] = None
    diagnostic: Optional[str] = None

@dataclass(frozen=True)
class OperationResult:
    status: OperationStatus
    operation_id: UUID
    summary: str
    completed_steps: tuple[str, ...] = ()
    remaining_steps: tuple[str, ...] = ()
    remote_commit_sha: Optional[str] = None
    refreshed_head_sha: Optional[str] = None
    error: Optional[AppError] = None
    recovery_guidance: Optional[str] = None

def validate_mutation_plan(plan: MutationPlan, current_snapshot: SnapshotState,
                           current_path_shas: dict[str, Optional[str]]) -> None:
    """Tolak rencana basi/tidak lengkap sebelum lapisan transport dipanggil.
    Key path yang tidak ada berarti statusnya belum diverifikasi dan dianggap tidak aman.
    """
    if plan.repository.protection_key != current_snapshot.repository.protection_key:
        raise ContractError("Snapshot berasal dari repository yang berbeda.")
    if plan.branch_name != current_snapshot.branch_name:
        raise ContractError("Snapshot berasal dari branch yang berbeda.")
    if plan.expected_head_sha != current_snapshot.head_sha:
        raise ContractError("Snapshot basi: HEAD branch sudah berubah. Muat ulang dan tinjau preview.")
    if plan.requires_complete_tree and not current_snapshot.tree_complete:
        raise ContractError("Operasi ditolak karena tree repository tidak lengkap.")
    for item in plan.path_preconditions:
        if item.path not in current_path_shas:
            raise ContractError(f"Path belum diverifikasi: {item.path}")
        actual = current_path_shas[item.path]
        if item.expected_state == "absent" and actual is not None:
            raise ContractError(f"Konflik: path tujuan sudah ada: {item.path}")
        if item.expected_state == "present" and actual != item.expected_sha:
            raise ContractError(f"Path berubah sejak preview: {item.path}")
