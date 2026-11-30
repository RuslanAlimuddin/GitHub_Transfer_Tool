"""Mock-only orchestration for safe cross-repository copy/move workflows.

This module deliberately has no HTTP client, GitHub SDK, credentials, or network path.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .contracts import ContractError, OperationResult, SnapshotState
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

    def copy_to_destination(self, plan: TransferPlan) -> str | None:
        self.calls.append(("copy",))
        if self.copy_commit_sha:
            for item in plan.items:
                self.destination_path_shas[item.destination_path] = item.source_sha
            self.destination_snapshot = SnapshotState(
                self.destination_snapshot.repository,
                self.destination_snapshot.branch_name,
                self.copy_commit_sha,
                self.destination_snapshot.tree_complete,
            )
        return self.copy_commit_sha

    def verify_destination(self, plan: TransferPlan, commit_sha: str) -> dict[str, str | None]:
        self.calls.append(("verify_destination", commit_sha))
        return {
            item.destination_path: self.destination_path_shas.get(item.destination_path)
            for item in plan.items
        }

    def refresh_source(self, plan: TransferPlan) -> tuple[SnapshotState, dict[str, str | None]]:
        self.calls.append(("refresh_source",))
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
        return self.delete_outcome


@dataclass
class MockTransferWorkflowAdapter:
    """Runs the guarded workflow against a mock backend only."""
    backend: MockTransferBackend
    _executed: bool = field(default=False, init=False, repr=False)

    def execute(
        self,
        plan: TransferPlan,
        current_source_snapshot: SnapshotState,
        current_destination_snapshot: SnapshotState,
        source_path_shas: dict[str, str | None],
        destination_path_shas: dict[str, str | None],
    ) -> OperationResult:
        if not isinstance(self.backend, MockTransferBackend):
            raise TypeError("MockTransferWorkflowAdapter hanya menerima MockTransferBackend.")
        if self._executed:
            raise RuntimeError(
                "Adapter mock hanya boleh menjalankan satu workflow; buat instance baru."
            )
        self._executed = True

        # Preflight: reject stale snapshots, source SHA drift, and destination collisions.
        validate_transfer_plan(
            plan,
            current_source_snapshot,
            current_destination_snapshot,
            source_path_shas,
            destination_path_shas,
        )

        destination_commit = self.backend.copy_to_destination(plan)
        if not destination_commit:
            return finish_transfer(plan, None, {})

        verified_destination = self.backend.verify_destination(plan, destination_commit)
        if any(
            verified_destination.get(item.destination_path) != item.source_sha
            for item in plan.items
        ):
            return finish_transfer(plan, destination_commit, verified_destination)

        if not plan.move:
            return finish_transfer(plan, destination_commit, verified_destination)

        latest_source_snapshot, latest_source_shas = self.backend.refresh_source(plan)
        try:
            latest_head = verify_destination_and_source_before_delete(
                plan,
                destination_commit,
                verified_destination,
                latest_source_snapshot,
                latest_source_shas,
            )
        except ContractError:
            return finish_transfer(
                plan,
                destination_commit,
                verified_destination,
                latest_source_snapshot,
                latest_source_shas,
            )

        # The only delete call site: the refreshed HEAD is mandatory.
        delete_outcome = self.backend.delete_source(
            plan, expected_head_sha=latest_head
        )
        return finish_transfer(
            plan,
            destination_commit,
            verified_destination,
            latest_source_snapshot,
            latest_source_shas,
            delete_outcome,
        )
