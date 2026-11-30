"""Coordinator-backed orchestration with an optional durable local journal."""
from __future__ import annotations

import hashlib

from .concurrency import BranchResource, ConcurrencyCoordinator
from .contracts import ContractError, OperationResult, OperationStatus
from .identity import CanonicalRepositoryIdentityResolver
from .jobs import JobLifecycle
from .recovery_journal import SQLiteRecoveryJournal
from .transfer import TransferPlan
from .workflow_adapter import MockTransferWorkflowAdapter


class CoordinatedMockTransferWorkflow:
    """Acquire both locks and persist safety boundaries when a journal is configured.

    This remains mock-only. It never opens a network connection or calls GitHub.
    """

    def __init__(self, coordinator, identity_resolver, *, journal=None,
                 app_instance_id="v9-mock-instance"):
        if not isinstance(coordinator, ConcurrencyCoordinator):
            raise ContractError("coordinator tidak valid.")
        if not isinstance(identity_resolver, CanonicalRepositoryIdentityResolver):
            raise ContractError("identity_resolver tidak valid.")
        if journal is not None and not isinstance(journal, SQLiteRecoveryJournal):
            raise ContractError("journal tidak valid.")
        if not isinstance(app_instance_id, str) or not app_instance_id.strip():
            raise ContractError("app_instance_id wajib diisi.")
        self.coordinator = coordinator
        self.identity_resolver = identity_resolver
        self.journal = journal
        self.app_instance_id = app_instance_id

    @staticmethod
    def _identity_payload(identity):
        return {"owner_login": identity.owner_login, "repo_name": identity.repo_name,
                "repository_id": identity.repository_id}

    @staticmethod
    def _plan_fingerprint(plan):
        return "sha256:" + hashlib.sha256(repr(plan).encode("utf-8")).hexdigest()

    @staticmethod
    def _durable_state(status):
        return {
            OperationStatus.SUCCESS: "SUCCEEDED",
            OperationStatus.FAILED: "FAILED",
            OperationStatus.CANCELLED: "CANCELLED",
            OperationStatus.PARTIAL: "PARTIAL",
            OperationStatus.UNCERTAIN: "UNCERTAIN",
            OperationStatus.CONFLICT: "FAILED",
        }[status]

    def execute(self, adapter, plan, *, job=None, wait_timeout=0):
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
        durable_created = False

        def persist(key, event_type, stage, *, state=None, remote_outcome=None,
                    resource_state=None, details=None):
            if self.journal is None:
                return
            try:
                self.journal.append_event(
                    plan.operation_id, idempotency_key=key, event_type=event_type,
                    stage=stage, details=details or {}, new_state=state,
                    remote_outcome=remote_outcome, resource_state=resource_state,
                )
            except BaseException as exc:
                self.coordinator.enter_safe_mode(
                    "Durable journal write failed: " + type(exc).__name__
                )
                raise

        try:
            if self.journal is not None:
                self.journal.validate()
                self.journal.create_operation(
                    plan.operation_id,
                    operation_kind="move" if plan.move else "copy",
                    plan_fingerprint=self._plan_fingerprint(plan),
                    app_instance_id=self.app_instance_id,
                    source_identity=self._identity_payload(plan.source_snapshot.repository),
                    destination_identity=self._identity_payload(plan.destination_snapshot.repository),
                    resources=[
                        {"repository_key": source_key, "branch_name": plan.source_snapshot.branch_name,
                         "resource_role": "source"},
                        {"repository_key": destination_key, "branch_name": plan.destination_snapshot.branch_name,
                         "resource_role": "destination"},
                    ],
                )
                durable_created = True
                persist("lease-acquired", "lease_acquired", "lease",
                        state="LEASED", remote_outcome="not_started",
                        resource_state="locked", details={"lease_id": str(lease.lease_id)})

            def mark_mutation_boundary(stage="copy"):
                nonlocal mutation_marked
                self.coordinator.mark_mutation_started(lease)
                mutation_marked = True
                # Commit must succeed before the adapter can invoke the mock backend.
                persist("mutation-boundary:" + stage, "mutation_boundary", stage,
                        state="MUTATION_STARTED", remote_outcome="unknown",
                        resource_state="quarantined",
                        details={"stage": stage, "lease_id": str(lease.lease_id)})

            backend = adapter.backend
            result = adapter.execute(
                plan, backend.source_snapshot, backend.destination_snapshot,
                dict(backend.source_path_shas), dict(backend.destination_path_shas),
                job=job, on_mutation_started=mark_mutation_boundary,
            )

            uncertain = result.status == OperationStatus.UNCERTAIN or (
                result.status in {OperationStatus.FAILED, OperationStatus.CANCELLED}
                and (mutation_marked or job.mutation_started)
            )
            persist("terminal:" + result.status.value.lower(), "terminal_result",
                    job.current_step or "complete",
                    state="QUARANTINED" if uncertain else self._durable_state(result.status),
                    remote_outcome="unknown" if uncertain else "known",
                    resource_state="quarantined" if uncertain else "reconciled",
                    details={"status": result.status.value, "summary": result.summary})

            if uncertain:
                self.coordinator.quarantine(
                    lease, "Terminal status cannot prove remote state: " + result.status.value,
                    job.current_step or "unknown")
            else:
                self.coordinator.release(
                    lease, result.status, remote_state_known=True, last_stage=job.current_step)
            return result

        except BaseException as exc:
            if self.journal is not None and not durable_created:
                # Failure while validating/creating the durable operation means
                # journal trust is not established; block all new work globally.
                self.coordinator.enter_safe_mode(
                    "Durable journal initialization failed: " + type(exc).__name__
                )
            if mutation_marked or job.mutation_started:
                # A mutation may have happened. Persist uncertainty if possible,
                # then keep every resource quarantined regardless of journal outcome.
                if durable_created:
                    try:
                        persist("exception:post-mutation", "workflow_exception",
                                job.current_step or "unknown", state="QUARANTINED",
                                remote_outcome="unknown", resource_state="quarantined",
                                details={"exception_type": type(exc).__name__})
                    except Exception:
                        pass
                try:
                    self.coordinator.quarantine(
                        lease, "Workflow/journal exception: " + type(exc).__name__,
                        job.current_step or "unknown")
                except Exception:
                    pass
            elif durable_created:
                # Known pre-mutation failure may release only after FAILED is durable.
                try:
                    persist("exception:pre-mutation", "workflow_exception",
                            job.current_step or "preflight", state="FAILED",
                            remote_outcome="not_started", resource_state="reconciled",
                            details={"exception_type": type(exc).__name__})
                    self.coordinator.release(lease, OperationStatus.FAILED)
                except Exception:
                    try:
                        self.coordinator.quarantine(
                            lease, "Journal could not record pre-mutation failure",
                            job.current_step or "preflight")
                    except Exception:
                        pass
            else:
                self.coordinator.release(lease, OperationStatus.FAILED)
            raise
