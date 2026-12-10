"""Read-only, allowlisted recovery diagnostics for the mock-only V9 engine.

This module exposes a stable presentation contract. It never mutates the
coordinator, journal, host lifecycle, or remote state.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import re
from typing import Any
from uuid import UUID

from .application_host import ApplicationHost, HostState


_ALLOWED_OPERATION_STATES = {
    "PENDING", "LEASED", "MUTATION_STARTED", "PARTIAL", "UNCERTAIN",
    "QUARANTINED", "SUCCEEDED", "FAILED", "CANCELLED", "RECONCILED",
}
_ALLOWED_REMOTE_OUTCOMES = {"not_started", "unknown", "known"}
_ALLOWED_STAGES = {
    "lease", "preflight", "copy", "destination_verification",
    "source_refresh", "delete", "shutdown",
}
_ALLOWED_RESOURCE_STATES = {"locked", "quarantined", "reconciled"}
_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MAX_REPOSITORY_KEY = 200
_MAX_BRANCH_NAME = 200


def _safe_identifier(value: object, *, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > maximum or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return None
    return value


def _safe_resource_identifier(value: object, *, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or len(value) > maximum or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", value):
        return None
    return value


@dataclass(frozen=True)
class DiagnosticResource:
    repository_key: str
    branch_name: str
    state: str


@dataclass(frozen=True)
class DiagnosticOperation:
    operation_id: str
    state: str
    last_stage: str
    remote_outcome: str
    resources: tuple[DiagnosticResource, ...]
    next_action: str


@dataclass(frozen=True)
class RecoveryDiagnosticReport:
    contract_version: int
    host_state: str
    safe_mode: bool
    safe_reason_code: str
    journal_available: bool
    journal_error_code: str
    unresolved_operations: tuple[DiagnosticOperation, ...]
    quarantined_resources: tuple[DiagnosticResource, ...]
    next_action: str
    snapshot_at_utc: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return only explicitly declared contract fields; never raw source dicts."""
        return asdict(self)


class RecoveryDiagnostics:
    """Build an immutable, read-only snapshot for a future Recovery Center UI."""

    CONTRACT_VERSION = 1

    def __init__(self, host: ApplicationHost):
        if not isinstance(host, ApplicationHost):
            raise TypeError("host harus ApplicationHost.")
        self._host = host

    @staticmethod
    def _safe_stage(value: object) -> str:
        return value if isinstance(value, str) and value in _ALLOWED_STAGES else "unknown"

    @staticmethod
    def _safe_state(value: object) -> str:
        return value if isinstance(value, str) and value in _ALLOWED_OPERATION_STATES else "UNKNOWN"

    @staticmethod
    def _safe_outcome(value: object) -> str:
        return value if isinstance(value, str) and value in _ALLOWED_REMOTE_OUTCOMES else "unknown"

    @staticmethod
    def _safe_resource(repository_key: object, branch_name: object, state: object) -> DiagnosticResource | None:
        repository_key = _safe_resource_identifier(repository_key, maximum=_MAX_REPOSITORY_KEY)
        branch_name = _safe_resource_identifier(branch_name, maximum=_MAX_BRANCH_NAME)
        if repository_key is None or branch_name is None:
            return None
        # Resource identifiers are the canonical repository key + branch only.
        # No arbitrary journal details, paths, identities, or payloads are copied.
        resource_state = state if isinstance(state, str) and state in _ALLOWED_RESOURCE_STATES else "quarantined"
        return DiagnosticResource(repository_key.strip(), branch_name.strip(), resource_state)

    def snapshot(self) -> RecoveryDiagnosticReport:
        host = self._host
        coordinator = host.coordinator.snapshot()
        safe_mode = bool(coordinator.get("safe_mode"))
        host_state = host.state.value if isinstance(host.state, HostState) else "unknown"
        reason_code = "SAFE_MODE_ACTIVE" if safe_mode else "NONE"
        journal_available = False
        journal_error_code = "JOURNAL_NOT_ATTACHED"
        operations: list[DiagnosticOperation] = []
        journal = host.journal

        if journal is not None:
            try:
                # Normal refresh uses one bounded, consistent read transaction.
                # Full integrity validation belongs to startup/recovery bootstrap,
                # not every diagnostics refresh.
                snapshots = journal.list_unresolved_operations_snapshot()
                for operation in snapshots:
                    operation_id = operation.get("operation_id")
                    if not isinstance(operation_id, str):
                        continue
                    try:
                        operation_id = str(UUID(operation_id))
                    except (ValueError, TypeError, AttributeError):
                        continue
                    resources = []
                    for item in operation.get("resources", ()):
                        resource = self._safe_resource(
                            item.get("repository_key"), item.get("branch_name"),
                            item.get("recovery_state"),
                        )
                        if resource is not None:
                            resources.append(resource)
                    state = self._safe_state(operation.get("state"))
                    stage = self._safe_stage(operation.get("last_stage"))
                    outcome = self._safe_outcome(operation.get("remote_outcome"))
                    action = (
                        "MANUAL_RECONCILIATION_REQUIRED"
                        if state in {"MUTATION_STARTED", "PARTIAL", "UNCERTAIN", "QUARANTINED"}
                        else "REVIEW_BEFORE_RESUMING"
                    )
                    operations.append(DiagnosticOperation(
                        operation_id, state, stage, outcome, tuple(resources), action
                    ))
                journal_available = True
                journal_error_code = "NONE"
            except Exception:
                # Do not surface exception text/type: it may contain local paths,
                # SQL details, user data, or other sensitive implementation data.
                journal_error_code = "JOURNAL_READ_OR_INTEGRITY_FAILURE"

        quarantined = []
        for resource in coordinator.get("quarantined_resources", ()):
            try:
                item = self._safe_resource(
                    resource.repository_key, resource.branch_name, "quarantined"
                )
            except AttributeError:
                item = None
            if item is not None:
                quarantined.append(item)

        if safe_mode:
            next_action = "STOP_MUTATIONS_AND_INSPECT_RECOVERY"
        elif not journal_available:
            next_action = "KEEP_MUTATIONS_DISABLED_AND_REPAIR_JOURNAL"
        elif operations or quarantined:
            next_action = "MANUAL_RECONCILIATION_REQUIRED"
        elif host_state != HostState.READY.value:
            next_action = "APPLICATION_NOT_READY"
        else:
            next_action = "NO_RECOVERY_ACTION_REQUIRED"

        return RecoveryDiagnosticReport(
            contract_version=self.CONTRACT_VERSION,
            snapshot_at_utc=datetime.now(timezone.utc).isoformat(),
            host_state=host_state,
            safe_mode=safe_mode,
            safe_reason_code=reason_code,
            journal_available=journal_available,
            journal_error_code=journal_error_code,
            unresolved_operations=tuple(operations),
            quarantined_resources=tuple(sorted(
                set(quarantined), key=lambda x: (x.repository_key, x.branch_name, x.state)
            )),
            next_action=next_action,
        )
