"""Fail-closed startup recovery for the mock-only V9 engine."""
from __future__ import annotations

from pathlib import Path
from uuid import UUID

from .concurrency import BranchResource, ConcurrencyCoordinator
from .recovery_journal import JournalIntegrityError, SQLiteRecoveryJournal
from .validation import validate_branch_name


class RecoveryStartupError(RuntimeError):
    """Startup cannot safely establish the durable recovery state."""


class RecoveryBootstrap:
    """Validate the complete journal before restoring any resource quarantine.

    This component never retries an operation or contacts a remote service.
    """

    def __init__(self, journal: SQLiteRecoveryJournal, coordinator: ConcurrencyCoordinator):
        if not isinstance(journal, SQLiteRecoveryJournal):
            raise TypeError("journal harus SQLiteRecoveryJournal.")
        if not isinstance(coordinator, ConcurrencyCoordinator):
            raise TypeError("coordinator harus ConcurrencyCoordinator.")
        self.journal = journal
        self.coordinator = coordinator

    @classmethod
    def from_path(cls, database_path: str | Path, coordinator: ConcurrencyCoordinator,
                  **journal_options):
        """Construct the journal safely; constructor failure also activates SAFE_MODE."""
        if not isinstance(coordinator, ConcurrencyCoordinator):
            raise TypeError("coordinator harus ConcurrencyCoordinator.")
        try:
            journal = SQLiteRecoveryJournal(database_path, **journal_options)
        except Exception as exc:
            coordinator.enter_safe_mode(
                "Recovery journal gagal dibuka: " + type(exc).__name__
            )
            raise RecoveryStartupError(
                "Journal tidak dapat dibuka; seluruh mutasi diblokir."
            ) from exc
        return cls(journal, coordinator)

    def initialize(self) -> tuple[UUID, ...]:
        try:
            self.journal.validate()
            unresolved = self.journal.list_recovery_operations()
            restored = []
            resource_owners = {}
            # Read and validate every operation before changing coordinator state.
            for summary in unresolved:
                operation_id = UUID(summary["operation_id"])
                operation = self.journal.get_operation(operation_id)
                resources = []
                for item in operation["resources"]:
                    repository_key = item["repository_key"]
                    branch_name = item["branch_name"]
                    if not isinstance(repository_key, str) or not repository_key.strip():
                        raise JournalIntegrityError("Journal berisi repository_key kosong.")
                    validate_branch_name(branch_name)
                    resource = BranchResource(repository_key, branch_name)
                    previous_owner = resource_owners.get(resource)
                    if previous_owner is not None and previous_owner != operation_id:
                        raise JournalIntegrityError(
                            "Dua operation unresolved mengklaim resource yang sama; SAFE_MODE global wajib diaktifkan."
                        )
                    resource_owners[resource] = operation_id
                    resources.append(resource)
                if not resources:
                    raise JournalIntegrityError(
                        "Operation unresolved tidak memiliki resource; SAFE_MODE global wajib diaktifkan."
                    )
                restored.append((
                    operation_id,
                    tuple(resources),
                    "Startup recovery: operation state " + operation["state"],
                    operation["last_stage"],
                ))
            for operation_id, resources, reason, last_stage in restored:
                self.coordinator.restore_quarantine(
                    operation_id, resources, reason, last_stage
                )
            return tuple(item[0] for item in restored)
        except Exception as exc:
            self.coordinator.enter_safe_mode(
                "Startup recovery gagal: " + type(exc).__name__
            )
            raise RecoveryStartupError(
                "Journal tidak dapat dipulihkan dengan aman; seluruh mutasi diblokir."
            ) from exc
