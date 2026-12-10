"""Read-only, allowlisted recovery diagnostics for the mock-only V9 engine.

This module exposes a stable presentation contract. It never mutates the
coordinator, journal, host lifecycle, or remote state.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from time import monotonic
import re
from typing import Any
from uuid import UUID

from .application_host import ApplicationHost, HostState
from .concurrency import CoordinatorSnapshotLimitExceeded
import json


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
_MAX_REPOSITORY_KEY = 200
_MAX_BRANCH_NAME = 200
_MAX_UNRESOLVED_OPERATIONS = 500
_MAX_RESOURCES_PER_OPERATION = 50
_MAX_TOTAL_RESOURCES = 2000
_MAX_QUARANTINED_RESOURCES = 2000
_MAX_SERIALIZED_DIAGNOSTICS_BYTES = 1_500_000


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
    # Report creation time; not a claim that both sources were read atomically.
    snapshot_at_utc: str = ""
    journal_snapshot_at_utc: str | None = None
    coordinator_snapshot_at_utc: str | None = None
    consistency_kind: str = "BEST_EFFORT_NON_ATOMIC"
    snapshot_skew_ms: float | None = None
    # Cross-source comparison is advisory only; neither source is authoritative.
    cross_source_status: str = "UNKNOWN"
    consistency_warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return allowlisted fields only and enforce the serialized payload budget."""
        payload = asdict(self)
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > _MAX_SERIALIZED_DIAGNOSTICS_BYTES:
            raise ValueError("Diagnostics serialized payload exceeds its safety budget.")
        return payload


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
        # Each source owns its own consistency boundary. Never hold a coordinator
        # lock while opening/reading SQLite (or vice versa): the two snapshots
        # are deliberately best-effort and must not be described as atomic.
        coordinator_snapshot_valid = True
        coordinator_snapshot_at_utc = None
        coordinator_completed = None
        try:
            coordinator = host.coordinator.snapshot_for_diagnostics()
            coordinator_snapshot_at_utc = datetime.now(timezone.utc).isoformat()
            coordinator_completed = monotonic()
        except CoordinatorSnapshotLimitExceeded:
            coordinator_snapshot_valid = False
            coordinator = {
                "safe_mode": True,
                "safe_mode_reason": None,
                "active_resources": (),
                "quarantined_resources": (),
            }
        raw_safe_mode = coordinator.get("safe_mode")
        safe_mode = raw_safe_mode if isinstance(raw_safe_mode, bool) else True
        host_state = host.state.value if isinstance(host.state, HostState) else "unknown"
        reason_code = (
            "DIAGNOSTICS_SOURCE_INVALID"
            if not coordinator_snapshot_valid
            else ("DIAGNOSTICS_SOURCE_INVALID" if not isinstance(raw_safe_mode, bool)
            else ("SAFE_MODE_ACTIVE" if safe_mode else "NONE"))
        )
        journal_available = False
        journal_snapshot_valid = False
        journal_error_code = (
            "COORDINATOR_SNAPSHOT_LIMIT_EXCEEDED"
            if not coordinator_snapshot_valid else "JOURNAL_NOT_ATTACHED"
        )
        journal_snapshot_at_utc = None
        journal_completed = None
        operations: list[DiagnosticOperation] = []
        journal = host.journal

        if journal is not None:
            try:
                # SQLite supplies a single WAL read transaction for its own
                # operations/resources. Its timestamp is captured after that
                # source read completes, independently from coordinator time.
                snapshots = journal.list_unresolved_operations_snapshot()
                if not isinstance(snapshots, (list, tuple)):
                    raise ValueError("Malformed unresolved-operation collection.")
                if len(snapshots) > _MAX_UNRESOLVED_OPERATIONS:
                    raise ValueError("Unresolved-operation limit exceeded.")
                total_resources = 0
                seen_operation_ids: set[str] = set()
                seen_journal_pairs: set[tuple[str, str, str]] = set()
                for operation in snapshots:
                    if not isinstance(operation, dict):
                        raise ValueError("Malformed operation record.")
                    operation_id = operation.get("operation_id")
                    if not isinstance(operation_id, str) or len(operation_id) > 64:
                        raise ValueError("Malformed operation identifier.")
                    try:
                        operation_id = str(UUID(operation_id))
                    except (ValueError, TypeError, AttributeError) as exc:
                        raise ValueError("Malformed operation identifier.") from exc
                    if operation_id in seen_operation_ids:
                        raise ValueError("Duplicate unresolved operation identifier.")
                    seen_operation_ids.add(operation_id)
                    raw_resources = operation.get("resources")
                    if not isinstance(raw_resources, (list, tuple)) or not raw_resources:
                        raise ValueError("Missing or malformed operation resources.")
                    if len(raw_resources) > _MAX_RESOURCES_PER_OPERATION:
                        raise ValueError("Per-operation resource limit exceeded.")
                    total_resources += len(raw_resources)
                    if total_resources > _MAX_TOTAL_RESOURCES:
                        raise ValueError("Total resource limit exceeded.")
                    resources = []
                    for item in raw_resources:
                        if not isinstance(item, dict):
                            raise ValueError("Malformed operation resource.")
                        resource = self._safe_resource(
                            item.get("repository_key"), item.get("branch_name"),
                            item.get("recovery_state"),
                        )
                        if resource is None:
                            raise ValueError("Invalid operation resource identifier.")
                        pair = (operation_id, resource.repository_key, resource.branch_name)
                        if pair in seen_journal_pairs:
                            raise ValueError("Duplicate unresolved operation/resource pair.")
                        seen_journal_pairs.add(pair)
                        resources.append(resource)
                    state = self._safe_state(operation.get("state"))
                    stage = self._safe_stage(operation.get("last_stage"))
                    outcome = self._safe_outcome(operation.get("remote_outcome"))
                    action = (
                        "MANUAL_RECONCILIATION_REQUIRED"
                        if state in {"UNKNOWN", "MUTATION_STARTED", "PARTIAL", "UNCERTAIN", "QUARANTINED"}
                        or outcome == "unknown"
                        else "REVIEW_BEFORE_RESUMING"
                    )
                    operations.append(DiagnosticOperation(
                        operation_id, state, stage, outcome, tuple(resources), action
                    ))
                journal_snapshot_at_utc = datetime.now(timezone.utc).isoformat()
                journal_completed = monotonic()
                journal_available = True
                journal_snapshot_valid = True
                journal_error_code = "NONE"
            except Exception:
                # Do not surface exception text/type: it may contain local paths,
                # SQL details, user data, or other sensitive implementation data.
                journal_error_code = "JOURNAL_READ_OR_INTEGRITY_FAILURE"
                journal_snapshot_valid = False
                # A partial list can falsely imply that omitted operations do
                # not exist. Discard the entire read and fail closed.
                operations.clear()

        # Validate all coordinator projections and operation/resource pairs
        # before comparing. Never let set() silently erase duplicate evidence.
        quarantined: list[DiagnosticResource] = []
        coordinator_data_valid = coordinator_snapshot_valid
        raw_active_resources = coordinator.get("active_resources")
        raw_quarantined = coordinator.get("quarantined_resources")
        active_projection: set[tuple[str, str]] = set()
        quarantine_projection: set[tuple[str, str]] = set()

        def validate_resource_projection(raw: object, *, quarantine: bool) -> set[tuple[str, str]]:
            nonlocal coordinator_data_valid, safe_mode, reason_code
            if (not isinstance(raw, (list, tuple))
                    or len(raw) > _MAX_QUARANTINED_RESOURCES):
                coordinator_data_valid = False
                return set()
            found: set[tuple[str, str]] = set()
            for resource in raw:
                try:
                    item = self._safe_resource(
                        resource.repository_key, resource.branch_name,
                        "quarantined" if quarantine else "locked",
                    )
                except (AttributeError, TypeError):
                    item = None
                if item is None:
                    coordinator_data_valid = False
                    continue
                key = (item.repository_key, item.branch_name)
                if key in found:
                    coordinator_data_valid = False
                found.add(key)
                if quarantine:
                    quarantined.append(item)
            return found

        active_projection = validate_resource_projection(
            raw_active_resources, quarantine=False
        )
        quarantine_projection = validate_resource_projection(
            raw_quarantined, quarantine=True
        )

        consistency_warnings: list[str] = []
        cross_source_status = "UNKNOWN"
        coordinator_pairs_valid = coordinator_data_valid

        def coordinator_pairs(field: str) -> set[tuple[str, str, str]]:
            nonlocal coordinator_pairs_valid
            raw = coordinator.get(field)
            if (not isinstance(raw, (list, tuple))
                    or len(raw) > _MAX_QUARANTINED_RESOURCES):
                coordinator_pairs_valid = False
                return set()
            pairs: set[tuple[str, str, str]] = set()
            for row in raw:
                if not isinstance(row, (list, tuple)) or len(row) != 3:
                    coordinator_pairs_valid = False
                    continue
                operation_id, repository_key, branch_name = row
                try:
                    operation_id = str(UUID(operation_id))
                except (ValueError, TypeError, AttributeError):
                    coordinator_pairs_valid = False
                    continue
                safe = self._safe_resource(repository_key, branch_name, "locked")
                if safe is None:
                    coordinator_pairs_valid = False
                    continue
                pair = (operation_id, safe.repository_key, safe.branch_name)
                if pair in pairs:
                    coordinator_pairs_valid = False
                pairs.add(pair)
            return pairs

        active_pairs = coordinator_pairs("active_operation_resources")
        quarantine_pairs = coordinator_pairs("quarantined_operation_resources")
        active_pair_resources = {(repo, branch) for _, repo, branch in active_pairs}
        quarantine_pair_resources = {(repo, branch) for _, repo, branch in quarantine_pairs}
        if active_pair_resources != active_projection:
            coordinator_pairs_valid = False
        if quarantine_pair_resources != quarantine_projection:
            coordinator_pairs_valid = False
        # Quarantine is an overlay on an existing lease in this coordinator:
        # the same operation/resource triple may legitimately appear in both
        # projections. The invalid case is a resource claimed by different
        # operation IDs across active and quarantine state.
        active_owner_by_resource = {
            (repo, branch): operation_id
            for operation_id, repo, branch in active_pairs
        }
        quarantine_owner_by_resource = {
            (repo, branch): operation_id
            for operation_id, repo, branch in quarantine_pairs
        }
        conflicting_owners = {
            resource for resource in active_owner_by_resource.keys()
            & quarantine_owner_by_resource.keys()
            if active_owner_by_resource[resource] != quarantine_owner_by_resource[resource]
        }
        if conflicting_owners:
            coordinator_pairs_valid = False

        # Resource recovery state is not an operation lifecycle state.
        unresolved_reconciled_resource = any(
            resource.state == "reconciled"
            for operation in operations for resource in operation.resources
        )
        if unresolved_reconciled_resource:
            consistency_warnings.append("UNRESOLVED_OPERATION_HAS_RECONCILED_RESOURCE")

        terminal_records_valid = True
        terminal_pairs: set[tuple[str, str, str]] = set()
        terminal_operation_ids: set[str] = set()
        coordinator_missing_journal_operation = False
        if journal_snapshot_valid and coordinator_pairs_valid and journal is not None:
            observed_ids = {row[0] for row in active_pairs | quarantine_pairs}
            try:
                terminal_records = journal.list_terminal_operation_resource_snapshot(observed_ids)
                if not isinstance(terminal_records, (list, tuple)) or len(terminal_records) > _MAX_UNRESOLVED_OPERATIONS:
                    raise ValueError("Malformed terminal diagnostics records.")
                seen_terminal_ids: set[str] = set()
                terminal_resource_count = 0
                for record in terminal_records:
                    if not isinstance(record, dict):
                        raise ValueError("Malformed terminal operation.")
                    try:
                        op_id = str(UUID(record.get("operation_id")))
                    except (ValueError, TypeError, AttributeError) as exc:
                        raise ValueError("Malformed terminal operation identifier.") from exc
                    if record.get("state") not in {"SUCCEEDED", "FAILED", "CANCELLED", "RECONCILED"} or op_id in seen_terminal_ids:
                        raise ValueError("Invalid or duplicate terminal operation.")
                    seen_terminal_ids.add(op_id)
                    terminal_operation_ids.add(op_id)
                    resources = record.get("resources")
                    if not isinstance(resources, (list, tuple)) or len(resources) > _MAX_RESOURCES_PER_OPERATION:
                        raise ValueError("Malformed terminal resources.")
                    for item in resources:
                        if not isinstance(item, dict):
                            raise ValueError("Malformed terminal resource.")
                        safe = self._safe_resource(item.get("repository_key"), item.get("branch_name"), item.get("recovery_state"))
                        if safe is None:
                            raise ValueError("Invalid terminal resource.")
                        terminal_resource_count += 1
                        if terminal_resource_count > _MAX_TOTAL_RESOURCES:
                            raise ValueError("Terminal resource limit exceeded.")
                        terminal_pairs.add((op_id, safe.repository_key, safe.branch_name))
            except Exception:
                terminal_records_valid = False
        coordinator_has_terminal_operation = any(
            operation_id in terminal_operation_ids
            for operation_id, _, _ in (active_pairs | quarantine_pairs)
        )
        unresolved_operation_ids = {operation.operation_id for operation in operations}
        observed_coordinator_operation_ids = {
            operation_id for operation_id, _, _ in (active_pairs | quarantine_pairs)
        }
        missing_journal_operation_ids = (
            observed_coordinator_operation_ids
            - unresolved_operation_ids
            - terminal_operation_ids
        )
        coordinator_missing_journal_operation = bool(missing_journal_operation_ids)
        if coordinator_has_terminal_operation:
            consistency_warnings.append("COORDINATOR_RESOURCE_RETAINED_FOR_TERMINAL_OPERATION")
        if coordinator_missing_journal_operation:
            # Could be terminal history removed by retention, or a lifecycle
            # transition between the separate coordinator and journal reads.
            # Neither absence nor timing proves a safe cross-source state.
            consistency_warnings.append("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL")
        if not terminal_records_valid:
            consistency_warnings.append("TERMINAL_OPERATION_SNAPSHOT_INVALID")

        # Stable warning order is intentional: source availability/integrity
        # first, then coordinator structure, then cross-source differences.
        if not coordinator_snapshot_valid:
            consistency_warnings.append("COORDINATOR_SNAPSHOT_UNAVAILABLE")
        if not journal_available:
            consistency_warnings.append("JOURNAL_SNAPSHOT_UNAVAILABLE")
        if not coordinator_data_valid:
            safe_mode = True
            reason_code = "DIAGNOSTICS_SOURCE_INVALID"
            consistency_warnings.append("COORDINATOR_RESOURCE_SNAPSHOT_INVALID")
        elif not coordinator_pairs_valid:
            safe_mode = True
            reason_code = "DIAGNOSTICS_SOURCE_INVALID"
            consistency_warnings.append("COORDINATOR_PAIR_SNAPSHOT_INVALID")
        if not journal_snapshot_valid and journal is not None:
            consistency_warnings.append("JOURNAL_SNAPSHOT_INVALID")
        if conflicting_owners:
            consistency_warnings.append("COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT")

        if (not journal_available or not coordinator_snapshot_valid or not coordinator_pairs_valid
                or not terminal_records_valid or unresolved_reconciled_resource
                or coordinator_has_terminal_operation or coordinator_missing_journal_operation):
            consistency_warnings.append("CROSS_SOURCE_COMPARISON_UNAVAILABLE")
            cross_source_status = "UNKNOWN"
        elif journal_snapshot_valid:
            journal_pairs = {
                (operation.operation_id, resource.repository_key, resource.branch_name)
                for operation in operations
                for resource in operation.resources
            }
            missing_coordinator = journal_pairs - active_pairs - quarantine_pairs
            orphan_quarantine = quarantine_pairs - journal_pairs
            if missing_coordinator:
                consistency_warnings.append("JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED")
            if orphan_quarantine:
                consistency_warnings.append("COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR")
            cross_source_status = "MISMATCH" if (
                "JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED" in consistency_warnings
                or "COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR" in consistency_warnings
            ) else "CONSISTENT"

        # Canonicalize warning order and remove accidental repeats without
        # allowing deduplication of the underlying evidence above.
        _WARNING_ORDER = (
            "COORDINATOR_SNAPSHOT_UNAVAILABLE",
            "JOURNAL_SNAPSHOT_UNAVAILABLE",
            "COORDINATOR_RESOURCE_SNAPSHOT_INVALID",
            "COORDINATOR_PAIR_SNAPSHOT_INVALID",
            "JOURNAL_SNAPSHOT_INVALID",
            "COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
            "UNRESOLVED_OPERATION_HAS_RECONCILED_RESOURCE",
            "COORDINATOR_RESOURCE_RETAINED_FOR_TERMINAL_OPERATION",
            "COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
            "TERMINAL_OPERATION_SNAPSHOT_INVALID",
            "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
            "JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED",
            "COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR",
        )
        consistency_warnings = [
            code for code in _WARNING_ORDER if code in consistency_warnings
        ]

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

        snapshot_skew_ms = None
        if coordinator_completed is not None and journal_completed is not None:
            snapshot_skew_ms = round(abs(coordinator_completed - journal_completed) * 1000, 3)

        return RecoveryDiagnosticReport(
            contract_version=self.CONTRACT_VERSION,
            snapshot_at_utc=datetime.now(timezone.utc).isoformat(),
            journal_snapshot_at_utc=journal_snapshot_at_utc,
            coordinator_snapshot_at_utc=coordinator_snapshot_at_utc,
            consistency_kind="BEST_EFFORT_NON_ATOMIC",
            snapshot_skew_ms=snapshot_skew_ms,
            cross_source_status=cross_source_status,
            consistency_warnings=tuple(consistency_warnings),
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
