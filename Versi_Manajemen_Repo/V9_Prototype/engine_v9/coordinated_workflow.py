"""Coordinator-backed orchestration for the mock-only transfer workflow."""
from __future__ import annotations

from .concurrency import (
    BranchResource,
    ConcurrencyCoordinator,
    CoordinatorError,
)
from .contracts import ContractError, OperationResult, OperationStatus
from .identity import CanonicalRepositoryIdentityResolver
from .jobs import JobLifecycle
from .transfer import TransferPlan
from .workflow_adapter import MockTransferWorkflowAdapter


class CoordinatedMockTransferWorkflow:
    """Acquire both branch locks, refresh mock state, then execute one adapter.

    This is an in-process orchestration boundary only. It never creates a worker,
    opens a network connection, or calls a GitHub API.
    """
    def __init__(
        self,
        coordinator: ConcurrencyCoordinator,
        identity_resolver: CanonicalRepositoryIdentityResolver,
    ) -> None:
        if not isinstance(coordinator, ConcurrencyCoordinator):
            raise ContractError("coordinator tidak valid.")
        if not isinstance(identity_resolver, CanonicalRepositoryIdentityResolver):
            raise ContractError("identity_resolver tidak valid.")
        self.coordinator = coordinator
        self.identity_resolver = identity_resolver

    def execute(
        self,
        adapter: MockTransferWorkflowAdapter,
        plan: TransferPlan,
        *,
        job: JobLifecycle | None = None,
        wait_timeout: float | None = 0,
    ) -> OperationResult:
        if not isinstance(adapter, MockTransferWorkflowAdapter):
            raise TypeError("Orchestrator hanya menerima MockTransferWorkflowAdapter.")
        if not isinstance(plan, TransferPlan):
            raise ContractError("plan harus berupa TransferPlan.")

        source_key = self.identity_resolver.resolve(plan.source_snapshot.repository)
        destination_key = self.identity_resolver.resolve(plan.destination_snapshot.repository)
        if source_key == destination_key:
            raise ContractError("Sumber dan tujuan mengarah ke repository kanonis yang sama.")

        resources = (
            BranchResource(source_key, plan.source_snapshot.branch_name),
            BranchResource(destination_key, plan.destination_snapshot.branch_name),
        )
        lease = self.coordinator.acquire(plan.operation_id, resources, wait_timeout)
        job = job or JobLifecycle(plan.operation_id)
        mutation_marked = False

        def mark_mutation_boundary() -> None:
            nonlocal mutation_marked
            self.coordinator.mark_mutation_started(lease)
            mutation_marked = True

        try:
            # The final preflight inputs are read only after the complete lock set is held.
            backend = adapter.backend
            result = adapter.execute(
                plan,
                backend.source_snapshot,
                backend.destination_snapshot,
                dict(backend.source_path_shas),
                dict(backend.destination_path_shas),
                job=job,
                on_mutation_started=mark_mutation_boundary,
            )
        except BaseException as exc:
            if mutation_marked or job.mutation_started:
                self.coordinator.quarantine(
                    lease,
                    "Workflow exception after mutation boundary: " + type(exc).__name__,
                    job.current_step or "unknown",
                )
            else:
                self.coordinator.release(lease, OperationStatus.FAILED)
            raise

        if result.status == OperationStatus.UNCERTAIN:
            self.coordinator.release(
                lease, OperationStatus.UNCERTAIN, last_stage=job.current_step
            )
        elif result.status in {OperationStatus.FAILED, OperationStatus.CANCELLED} and (
            mutation_marked or job.mutation_started
        ):
            self.coordinator.quarantine(
                lease,
                "Terminal status cannot prove remote state after mutation: " + result.status.value,
                job.current_step or "unknown",
            )
        else:
            self.coordinator.release(
                lease, result.status, remote_state_known=True, last_stage=job.current_step
            )
        return result
