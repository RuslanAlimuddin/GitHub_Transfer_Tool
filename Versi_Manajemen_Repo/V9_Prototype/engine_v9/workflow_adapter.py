"""Mock-only orchestration for safe cross-repository copy/move workflows.

This module deliberately has no HTTP client, GitHub SDK, credentials, or network path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .contracts import ContractError, OperationResult, OperationStatus, SnapshotState
from .jobs import JobLifecycle, JobState
from .transfer import (
    SourceDeleteOutcome,
    TransferPlan,
    finish_transfer,
    validate_transfer_plan,
    verify_destination_and_source_before_delete,
)


@dataclass
class MockTransferBackend:
    """Deterministic in-memory backend used only by tests and local simulations."""
    source_snapshot: SnapshotState
    destination_snapshot: SnapshotState
    source_path_shas: dict[str, str | None]
    destination_path_shas: dict[str, str | None]
    copy_commit_sha: str | None = "mock-destination-commit"
    delete_outcome: SourceDeleteOutcome = SourceDeleteOutcome.SUCCESS
    mutate_source_on_refresh: dict[str, str | None] | None = None
    refreshed_source_head_sha: str | None = None
    calls: list[tuple] = field(default_factory=list)
    cancel_at: str | None = None
    raise_at: str | None = None
    stage_hook: Callable[[str], object] | None = None

    def reach_stage(self, stage: str) -> None:
        """Optional deterministic test hook; production mock behavior is unchanged."""
        if self.stage_hook is not None:
            self.stage_hook(stage)

    def copy_to_destination(self, plan: TransferPlan) -> str | None:
        self.calls.append(("copy",))
        # Bracket the in-memory side effect for deterministic hard-crash tests.
        self.reach_stage("before_copy_effect")
        if self.raise_at == "copy_before":
            raise TimeoutError("mock timeout before copy outcome")
        if self.copy_commit_sha:
            for item in plan.items:
                self.destination_path_shas[item.destination_path] = item.source_sha
            self.destination_snapshot = SnapshotState(
                self.destination_snapshot.repository,
                self.destination_snapshot.branch_name,
                self.copy_commit_sha,
                self.destination_snapshot.tree_complete,
            )
        self.reach_stage("after_copy_effect")
        if self.raise_at == "copy_after":
            raise TimeoutError("mock timeout after destination commit")
        return self.copy_commit_sha

    def verify_destination(self, plan: TransferPlan, commit_sha: str) -> dict[str, str | None]:
        self.calls.append(("verify_destination", commit_sha))
        if self.raise_at == "verify_destination":
            raise TimeoutError("mock destination verification timeout")
        return {
            item.destination_path: self.destination_path_shas.get(item.destination_path)
            for item in plan.items
        }

    def refresh_source(self, plan: TransferPlan) -> tuple[SnapshotState, dict[str, str | None]]:
        self.calls.append(("refresh_source",))
        if self.raise_at == "refresh_source":
            raise TimeoutError("mock source refresh timeout")
        if self.mutate_source_on_refresh is not None or self.refreshed_source_head_sha is not None:
            if self.mutate_source_on_refresh is not None:
                self.source_path_shas.update(self.mutate_source_on_refresh)
            self.source_snapshot = SnapshotState(
                self.source_snapshot.repository,
                self.source_snapshot.branch_name,
                self.refreshed_source_head_sha or "mock-refreshed-source-head",
                self.source_snapshot.tree_complete,
            )
        return self.source_snapshot, {
            item.source_path: self.source_path_shas.get(item.source_path)
            for item in plan.items
        }

    def delete_source(self, plan: TransferPlan, expected_head_sha: str) -> SourceDeleteOutcome:
        self.calls.append(("delete_source", expected_head_sha))
        self.reach_stage("before_delete_effect")
        if self.raise_at == "delete_before":
            raise TimeoutError("mock timeout before delete outcome")
        if expected_head_sha != self.source_snapshot.head_sha:
            return SourceDeleteOutcome.FAILED
        if any(
            self.source_path_shas.get(item.source_path) != item.source_sha
            for item in plan.items
        ):
            return SourceDeleteOutcome.FAILED
        if self.delete_outcome == SourceDeleteOutcome.SUCCESS:
            for item in plan.items:
                self.source_path_shas.pop(item.source_path, None)
            self.source_snapshot = SnapshotState(
                self.source_snapshot.repository,
                self.source_snapshot.branch_name,
                "mock-source-delete-commit",
                self.source_snapshot.tree_complete,
            )
        self.reach_stage("after_delete_effect")
        if self.raise_at == "delete_after":
            raise TimeoutError("mock timeout after delete may have committed")
        return self.delete_outcome


@dataclass
class MockTransferWorkflowAdapter:
    """Runs the guarded workflow against a mock backend only."""
    backend: MockTransferBackend
    _executed: bool = field(default=False, init=False, repr=False)

    @staticmethod
    def _request_cancel_at(backend: MockTransferBackend, job: JobLifecycle, stage: str) -> None:
        """Deterministic cancellation injection at a workflow boundary."""
        if backend.cancel_at == stage and not job.cancel_requested:
            job.request_cancel()

    @staticmethod
    def _finalize_job(job: JobLifecycle, result: OperationResult) -> OperationResult:
        state_by_status = {
            OperationStatus.SUCCESS: JobState.SUCCEEDED,
            OperationStatus.FAILED: JobState.FAILED,
            OperationStatus.PARTIAL: JobState.PARTIAL,
            OperationStatus.UNCERTAIN: JobState.UNCERTAIN,
            OperationStatus.CONFLICT: JobState.FAILED,
            OperationStatus.CANCELLED: JobState.CANCELLED,
        }
        final_state = state_by_status[result.status]
        if job.state not in {
            JobState.CANCELLED, JobState.SUCCEEDED, JobState.FAILED,
            JobState.PARTIAL, JobState.UNCERTAIN,
        }:
            job.finish(final_state)
        return result

    def execute(
        self,
        plan: TransferPlan,
        current_source_snapshot: SnapshotState,
        current_destination_snapshot: SnapshotState,
        source_path_shas: dict[str, str | None],
        destination_path_shas: dict[str, str | None],
        job: JobLifecycle | None = None,
        on_mutation_started=None,
    ) -> OperationResult:
        if not isinstance(self.backend, MockTransferBackend):
            raise TypeError("MockTransferWorkflowAdapter hanya menerima MockTransferBackend.")
        if self._executed:
            raise RuntimeError(
                "Adapter mock hanya boleh menjalankan satu workflow; buat instance baru."
            )
        self._executed = True
        job = job or JobLifecycle(plan.operation_id)
        if job.job_id != plan.operation_id:
            raise ValueError("Job ID harus sama dengan operation_id pada TransferPlan.")
        job.start()

        # Preflight: reject stale snapshots, source SHA drift, and destination collisions.
        self.backend.reach_stage("preflight_started")
        try:
            validate_transfer_plan(
                plan,
                current_source_snapshot,
                current_destination_snapshot,
                source_path_shas,
                destination_path_shas,
            )
        except Exception:
            job.finish(JobState.FAILED)
            raise
        if job.cancel_requested and not job.mutation_started:
            return self._finalize_job(job, OperationResult(
                OperationStatus.CANCELLED, plan.operation_id,
                "Transfer dibatalkan saat preflight; tidak ada perubahan yang dilakukan.",
                remaining_steps=("Tinjau ulang rencana sebelum menjalankan kembali.",),
            ))
        job.update_progress(10, "Preflight selesai")
        self.backend.reach_stage("preflight_completed")

        self._request_cancel_at(self.backend, job, "before_copy")
        if job.cancel_requested and not job.mutation_started:
            return OperationResult(
                OperationStatus.CANCELLED,
                plan.operation_id,
                "Transfer dibatalkan sebelum copy; tidak ada perubahan yang dilakukan.",
                remaining_steps=("Jalankan ulang setelah pengguna meninjau rencana.",),
            )

        self.backend.reach_stage("before_copy")
        if job.cancel_requested and not job.mutation_started:
            return self._finalize_job(job, OperationResult(
                OperationStatus.CANCELLED, plan.operation_id,
                "Transfer dibatalkan sebelum copy; tidak ada perubahan yang dilakukan.",
                remaining_steps=("Tinjau ulang rencana sebelum menjalankan kembali.",),
            ))
        # Copy is the first mutation; coordinator callback must mark the lease first.
        # Mark the job first: cancellation must observe the mutation boundary
        # before the coordinator callback can expose a releasable-lease race.
        job.mark_mutation_started()
        if on_mutation_started is not None:
            on_mutation_started("copy")
        job.update_progress(20, "Copy tujuan")
        try:
            destination_commit = self.backend.copy_to_destination(plan)
        except Exception:
            result = OperationResult(
                OperationStatus.UNCERTAIN,
                plan.operation_id,
                "Respons copy tidak dapat dipastikan; tujuan mungkin sudah berubah.",
                remaining_steps=("Periksa/rekonsiliasi tujuan sebelum tindakan ulang.",),
                recovery_guidance="Jangan ulangi copy secara buta dan jangan hapus sumber.",
            )
            return self._finalize_job(job, result)
        self.backend.reach_stage("after_copy")
        self._request_cancel_at(self.backend, job, "after_copy")
        if not destination_commit:
            return self._finalize_job(job, finish_transfer(plan, None, {}))

        job.update_progress(45, "Verifikasi tujuan")
        self.backend.reach_stage("before_destination_verification")
        try:
            verified_destination = self.backend.verify_destination(plan, destination_commit)
        except Exception:
            result = finish_transfer(plan, destination_commit, {})
            return self._finalize_job(job, result)
        self.backend.reach_stage("after_destination_verification")
        if any(
            verified_destination.get(item.destination_path) != item.source_sha
            for item in plan.items
        ):
            result = finish_transfer(plan, destination_commit, verified_destination)
            return self._finalize_job(job, result)

        self._request_cancel_at(self.backend, job, "after_verify_destination")
        if not plan.move:
            # Copy-only has no source delete phase. If copy completed despite a late
            # cancellation request, report the verified remote outcome truthfully.
            return self._finalize_job(
                job, finish_transfer(plan, destination_commit, verified_destination)
            )

        if job.cancel_requested:
            return self._finalize_job(
                job, finish_transfer(plan, destination_commit, verified_destination)
            )

        job.update_progress(65, "Refresh sumber")
        self.backend.reach_stage("before_source_refresh")
        if job.cancel_requested:
            return self._finalize_job(job, finish_transfer(plan, destination_commit, verified_destination))
        try:
            latest_source_snapshot, latest_source_shas = self.backend.refresh_source(plan)
        except Exception:
            result = finish_transfer(plan, destination_commit, verified_destination)
            return self._finalize_job(job, result)
        self.backend.reach_stage("after_source_refresh")
        self._request_cancel_at(self.backend, job, "after_refresh_source")
        if job.cancel_requested:
            return self._finalize_job(
                job,
                finish_transfer(
                    plan, destination_commit, verified_destination,
                    latest_source_snapshot, latest_source_shas,
                ),
            )

        try:
            latest_head = verify_destination_and_source_before_delete(
                plan,
                destination_commit,
                verified_destination,
                latest_source_snapshot,
                latest_source_shas,
            )
        except ContractError:
            result = finish_transfer(
                plan,
                destination_commit,
                verified_destination,
                latest_source_snapshot,
                latest_source_shas,
            )
            return self._finalize_job(job, result)

        job.update_progress(85, "Delete sumber")
        self.backend.reach_stage("before_source_delete")
        if job.cancel_requested:
            return self._finalize_job(job, finish_transfer(
                plan, destination_commit, verified_destination,
                latest_source_snapshot, latest_source_shas,
            ))
        # Copy and delete are separate remote mutation stages in a move.
        if on_mutation_started is not None:
            on_mutation_started("delete")
        # The only delete call site: the refreshed HEAD is mandatory.
        try:
            delete_outcome = self.backend.delete_source(
                plan, expected_head_sha=latest_head
            )
        except Exception:
            delete_outcome = SourceDeleteOutcome.UNCERTAIN
        self.backend.reach_stage("after_source_delete")
        self._request_cancel_at(self.backend, job, "after_delete")
        result = finish_transfer(
            plan,
            destination_commit,
            verified_destination,
            latest_source_snapshot,
            latest_source_shas,
            delete_outcome,
        )
        return self._finalize_job(job, result)
