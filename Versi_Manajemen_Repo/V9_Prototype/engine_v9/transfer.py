"""Kontrak aman untuk transfer copy/move lintas dua repository; tanpa jaringan."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from uuid import UUID
from .contracts import (
    ContractError, OperationResult, OperationStatus, SnapshotState,
)

@dataclass(frozen=True)
class TransferItem:
    source_path: str
    destination_path: str
    source_sha: str

    def __post_init__(self) -> None:
        from .validation import validate_repository_path
        validate_repository_path(self.source_path)
        validate_repository_path(self.destination_path)
        if not self.source_sha:
            raise ContractError("SHA sumber wajib tersedia untuk setiap item transfer.")

@dataclass(frozen=True)
class TransferPlan:
    operation_id: UUID
    source_snapshot: SnapshotState
    destination_snapshot: SnapshotState
    items: tuple[TransferItem, ...]
    move: bool = False
    requires_complete_tree: bool = False

    def __post_init__(self) -> None:
        if self.source_snapshot.repository.protection_key == self.destination_snapshot.repository.protection_key:
            raise ContractError("Transfer lintas repository harus memiliki sumber dan tujuan berbeda.")
        if not self.items:
            raise ContractError("Transfer minimal harus memiliki satu item.")
        src = [item.source_path for item in self.items]
        dst = [item.destination_path for item in self.items]
        from .validation import validate_path_set_no_collisions
        validate_path_set_no_collisions(src, "Path sumber")
        validate_path_set_no_collisions(dst, "Path tujuan")

def validate_transfer_plan(
    plan: TransferPlan,
    current_source_snapshot: SnapshotState,
    current_destination_snapshot: SnapshotState,
    source_path_shas: dict[str, str | None],
    destination_path_shas: dict[str, str | None],
) -> None:
    """Periksa dua snapshot dan seluruh sumber/tujuan sebelum copy dimulai."""
    if plan.source_snapshot.repository.protection_key != current_source_snapshot.repository.protection_key:
        raise ContractError("Snapshot sumber berasal dari repository yang berbeda.")
    if plan.destination_snapshot.repository.protection_key != current_destination_snapshot.repository.protection_key:
        raise ContractError("Snapshot tujuan berasal dari repository yang berbeda.")
    if plan.source_snapshot.branch_name != current_source_snapshot.branch_name:
        raise ContractError("Branch sumber berubah.")
    if plan.destination_snapshot.branch_name != current_destination_snapshot.branch_name:
        raise ContractError("Branch tujuan berubah.")
    if plan.source_snapshot.head_sha != current_source_snapshot.head_sha:
        raise ContractError("Snapshot sumber basi; refresh dan preview ulang.")
    if plan.destination_snapshot.head_sha != current_destination_snapshot.head_sha:
        raise ContractError("Snapshot tujuan basi; refresh dan preview ulang.")
    if plan.requires_complete_tree and (
        not current_source_snapshot.tree_complete or not current_destination_snapshot.tree_complete
    ):
        raise ContractError("Transfer folder ditolak karena tree sumber/tujuan tidak lengkap.")
    for item in plan.items:
        if item.source_path not in source_path_shas:
            raise ContractError(f"Path sumber belum diverifikasi: {item.source_path}")
        if source_path_shas[item.source_path] != item.source_sha:
            raise ContractError(f"SHA sumber berubah: {item.source_path}")
        if item.destination_path not in destination_path_shas:
            raise ContractError(f"Path tujuan belum diverifikasi: {item.destination_path}")
        if destination_path_shas[item.destination_path] is not None:
            raise ContractError(f"Konflik: path tujuan sudah ada: {item.destination_path}")

def verify_destination_and_source_before_delete(
    plan: TransferPlan,
    destination_commit_sha: str | None,
    verified_destination_shas: dict[str, str | None],
    latest_source_snapshot: SnapshotState,
    latest_source_path_shas: dict[str, str | None],
) -> str:
    """Menghasilkan latest source HEAD yang wajib dipakai delete non-force.
    
    Tidak mensyaratkan HEAD sumber tetap sama: commit lain yang tidak menyentuh
    file sumber boleh terjadi. Namun setiap source SHA harus tetap identik,
    dan seluruh tujuan wajib terbukti berisi blob yang sama.
    """
    if not plan.move:
        raise ContractError("Verifikasi penghapusan hanya berlaku untuk transfer move.")
    if not destination_commit_sha:
        raise ContractError("Commit tujuan belum terverifikasi.")
    if latest_source_snapshot.repository.protection_key != plan.source_snapshot.repository.protection_key:
        raise ContractError("Snapshot terbaru bukan repository sumber yang direncanakan.")
    if latest_source_snapshot.branch_name != plan.source_snapshot.branch_name:
        raise ContractError("Branch sumber berubah sebelum penghapusan.")
    for item in plan.items:
        if verified_destination_shas.get(item.destination_path) != item.source_sha:
            raise ContractError(f"Salinan tujuan belum terverifikasi: {item.destination_path}")
        if latest_source_path_shas.get(item.source_path) != item.source_sha:
            raise ContractError(f"Sumber berubah setelah copy; jangan hapus: {item.source_path}")
    return latest_source_snapshot.head_sha

class SourceDeleteOutcome(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    UNCERTAIN = "uncertain"

def finish_transfer(
    plan: TransferPlan,
    destination_commit_sha: str | None,
    verified_destination_shas: dict[str, str | None],
    latest_source_snapshot: SnapshotState | None = None,
    latest_source_path_shas: dict[str, str | None] | None = None,
    delete_outcome: SourceDeleteOutcome | None = None,
) -> OperationResult:
    """Susun hasil transfer tanpa menghapus/rollback data secara otomatis."""
    if not destination_commit_sha:
        return OperationResult(OperationStatus.FAILED, plan.operation_id,
                               "Copy tujuan belum berhasil dikonfirmasi.",
                               remaining_steps=("Salin ulang setelah status remote diperiksa.",))
    for item in plan.items:
        if verified_destination_shas.get(item.destination_path) != item.source_sha:
            return OperationResult(OperationStatus.PARTIAL, plan.operation_id,
                                   "Commit tujuan ada, tetapi isi salinan belum terverifikasi.",
                                   completed_steps=("Commit tujuan dibuat",),
                                   remaining_steps=("Verifikasi tujuan; jangan hapus sumber",),
                                   remote_commit_sha=destination_commit_sha,
                                   recovery_guidance="Pertahankan sumber dan tujuan sampai isi tujuan diverifikasi.")
    if not plan.move:
        return OperationResult(OperationStatus.SUCCESS, plan.operation_id,
                               "Copy berhasil dan seluruh tujuan terverifikasi.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remote_commit_sha=destination_commit_sha)
    if latest_source_snapshot is None or latest_source_path_shas is None:
        return OperationResult(OperationStatus.PARTIAL, plan.operation_id,
                               "Copy berhasil; sumber belum diperiksa ulang.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remaining_steps=("Periksa ulang SHA sumber sebelum delete",),
                               remote_commit_sha=destination_commit_sha)
    try:
        latest_head = verify_destination_and_source_before_delete(
            plan, destination_commit_sha, verified_destination_shas,
            latest_source_snapshot, latest_source_path_shas)
    except ContractError as exc:
        return OperationResult(OperationStatus.PARTIAL, plan.operation_id,
                               "Copy berhasil, tetapi sumber tidak aman untuk dihapus.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remaining_steps=("Sumber dipertahankan",),
                               remote_commit_sha=destination_commit_sha,
                               refreshed_head_sha=latest_source_snapshot.head_sha,
                               recovery_guidance=str(exc))
    if delete_outcome is not None and delete_outcome not in {SourceDeleteOutcome.SUCCESS, SourceDeleteOutcome.FAILED, SourceDeleteOutcome.UNCERTAIN}:
        return OperationResult(OperationStatus.UNCERTAIN, plan.operation_id,
                               "Status penghapusan sumber tidak dikenali.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remaining_steps=("Periksa status sumber secara manual",),
                               remote_commit_sha=destination_commit_sha,
                               refreshed_head_sha=latest_head,
                               recovery_guidance="Jangan ulangi penghapusan sebelum rekonsiliasi.")
    if delete_outcome is None:
        return OperationResult(OperationStatus.PARTIAL, plan.operation_id,
                               "Copy berhasil; penghapusan sumber belum dilakukan.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remaining_steps=("Hapus sumber setelah persetujuan dan precondition terbaru",),
                               remote_commit_sha=destination_commit_sha,
                               refreshed_head_sha=latest_head)
    if delete_outcome == SourceDeleteOutcome.UNCERTAIN:
        return OperationResult(OperationStatus.UNCERTAIN, plan.operation_id,
                               "Hasil penghapusan sumber belum dapat dipastikan.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remaining_steps=("Periksa keberadaan sumber sebelum tindakan lanjutan",),
                               remote_commit_sha=destination_commit_sha,
                               refreshed_head_sha=latest_head,
                               recovery_guidance="Jangan ulangi delete sebelum memeriksa status sumber.")
    if delete_outcome == SourceDeleteOutcome.FAILED:
        return OperationResult(OperationStatus.PARTIAL, plan.operation_id,
                               "Copy berhasil, tetapi penghapusan sumber gagal.",
                               completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi"),
                               remaining_steps=("Sumber masih dipertahankan; tinjau dan putuskan manual",),
                               remote_commit_sha=destination_commit_sha,
                               refreshed_head_sha=latest_head,
                               recovery_guidance="Jangan hapus salinan tujuan secara otomatis.")
    return OperationResult(OperationStatus.SUCCESS, plan.operation_id,
                           "Move berhasil; tujuan terverifikasi dan sumber dihapus.",
                           completed_steps=("Commit tujuan dibuat", "Isi tujuan terverifikasi", "Sumber dihapus"),
                           remote_commit_sha=destination_commit_sha,
                           refreshed_head_sha=latest_head)
