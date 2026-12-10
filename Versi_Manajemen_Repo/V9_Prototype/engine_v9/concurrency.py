"""Thread-safe in-memory branch locks for the mock-only V9 engine."""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from enum import Enum
from threading import Condition
from time import monotonic
from typing import Iterable
from uuid import UUID, uuid4
from .contracts import ContractError, OperationStatus, RepositoryIdentity
from .validation import validate_branch_name
from .identity import CanonicalRepositoryIdentityResolver

class CoordinatorError(RuntimeError): pass
class CoordinatorBusy(CoordinatorError): pass
class CoordinatorTimeout(CoordinatorError): pass
class CoordinatorClosing(CoordinatorError): pass
class CoordinatorSafeMode(CoordinatorError): pass
class CoordinatorSnapshotLimitExceeded(CoordinatorError): pass
class LeaseOwnershipError(CoordinatorError): pass
class ReconciliationError(CoordinatorError): pass

@dataclass(frozen=True, order=True)
class BranchResource:
    repository_key: str
    branch_name: str

    @classmethod
    def from_identity(cls, repository: RepositoryIdentity, branch_name: str,
                      resolver: CanonicalRepositoryIdentityResolver):
        validate_branch_name(branch_name)
        if not isinstance(resolver, CanonicalRepositoryIdentityResolver):
            raise ContractError("Canonical identity resolver wajib diberikan.")
        return cls(resolver.resolve(repository), branch_name)

@dataclass(frozen=True)
class ResourceLease:
    operation_id: UUID
    owner_token: str
    resources: tuple[BranchResource, ...]
    acquired_at: float
    lease_id: UUID

class LeaseState(str, Enum):
    ACTIVE = "active"
    QUARANTINED = "quarantined"
    RELEASED = "released"

@dataclass(frozen=True)
class QuarantineRecord:
    operation_id: UUID
    resources: tuple[BranchResource, ...]
    reason: str
    last_stage: str
    created_at: float

@dataclass
class _Waiter:
    operation_id: UUID
    resources: tuple[BranchResource, ...]

MAX_SNAPSHOT_LOCKED_RESOURCES = 2000
MAX_SNAPSHOT_QUARANTINED_RESOURCES = 2000
MAX_SNAPSHOT_QUEUED_OPERATIONS = 500
MAX_SNAPSHOT_DIAGNOSTIC_MESSAGES = 500
MAX_SNAPSHOT_RECOVERY_RECORDS = 500


class ConcurrencyCoordinator:
    """FIFO atomic lock manager. No TTL expiry, network, or worker creation."""
    def __init__(self, max_active: int = 3):
        if isinstance(max_active, bool) or not isinstance(max_active, int) or max_active < 1:
            raise ValueError("max_active harus bilangan bulat positif.")
        self.max_active = max_active
        self._cv = Condition()
        self._owners: dict[BranchResource, ResourceLease] = {}
        self._leases: dict[UUID, ResourceLease] = {}
        self._mutation_started: set[UUID] = set()
        self._quarantine: dict[BranchResource, QuarantineRecord] = {}
        self._waiters: deque[_Waiter] = deque()
        self._closing = False
        self._safe_mode_reason: str | None = None
        self._diagnostics: list[str] = []
        self._recovery: list[dict] = []

    @staticmethod
    def _normalize(resources: Iterable[BranchResource]) -> tuple[BranchResource, ...]:
        items = tuple(resources)
        if not items or any(not isinstance(x, BranchResource) for x in items):
            raise ContractError("Minimal satu BranchResource wajib diberikan.")
        return tuple(sorted(set(items)))

    def _can_grant(self, resources):
        return (len(self._leases) < self.max_active
                and all(r not in self._owners and r not in self._quarantine for r in resources))

    def _grant(self, operation_id, resources):
        lease = ResourceLease(operation_id, uuid4().hex, resources, monotonic(), uuid4())
        self._leases[lease.lease_id] = lease
        for resource in resources:
            self._owners[resource] = lease
        return lease

    def acquire(self, operation_id: UUID, resources: Iterable[BranchResource],
                wait_timeout: float | None = 0) -> ResourceLease:
        if not isinstance(operation_id, UUID):
            raise ContractError("operation_id harus UUID.")
        if wait_timeout is not None and wait_timeout < 0:
            raise ValueError("wait_timeout tidak boleh negatif.")
        requested = self._normalize(resources)
        deadline = None if wait_timeout is None else monotonic() + wait_timeout
        with self._cv:
            if self._safe_mode_reason is not None:
                raise CoordinatorSafeMode("SAFE_MODE global aktif: " + self._safe_mode_reason)
            if self._closing:
                raise CoordinatorClosing("Coordinator sedang shutdown.")
            if (any(x.operation_id == operation_id for x in self._leases.values())
                    or any(w.operation_id == operation_id for w in self._waiters)):
                raise CoordinatorError("operation_id sudah memiliki lease atau sedang mengantre.")
            if any(r in self._quarantine for r in requested):
                raise CoordinatorBusy("Resource dikarantina; rekonsiliasi diperlukan.")
            if not self._waiters and self._can_grant(requested):
                return self._grant(operation_id, requested)
            if wait_timeout == 0:
                raise CoordinatorBusy("Resource sedang dipakai atau batas paralel tercapai.")
            waiter = _Waiter(operation_id, requested)
            self._waiters.append(waiter)
            try:
                while True:
                    if self._safe_mode_reason is not None:
                        raise CoordinatorSafeMode("SAFE_MODE global aktif: " + self._safe_mode_reason)
                    if self._closing:
                        raise CoordinatorClosing("Antrean dibatalkan saat shutdown.")
                    if self._waiters and self._waiters[0] is waiter and self._can_grant(requested):
                        self._waiters.popleft()
                        lease = self._grant(operation_id, requested)
                        self._cv.notify_all()
                        return lease
                    remaining = None if deadline is None else deadline - monotonic()
                    if remaining is not None and remaining <= 0:
                        raise CoordinatorTimeout("Batas waktu antrean habis.")
                    self._cv.wait(remaining)
            finally:
                if waiter in self._waiters:
                    self._waiters.remove(waiter)
                    self._cv.notify_all()

    def _owned(self, lease):
        if not isinstance(lease, ResourceLease):
            raise LeaseOwnershipError("Lease tidak valid.")
        current = self._leases.get(lease.lease_id)
        if (current is None or current.operation_id != lease.operation_id
                or current.owner_token != lease.owner_token
                or current.resources != lease.resources):
            raise LeaseOwnershipError("operation_id/owner_token tidak cocok.")
        return current

    def mark_mutation_started(self, lease: ResourceLease) -> None:
        """Record the irreversible boundary before the adapter starts a remote mutation."""
        with self._cv:
            self._owned(lease)
            self._mutation_started.add(lease.lease_id)

    def _drop(self, lease):
        self._leases.pop(lease.lease_id, None)
        self._mutation_started.discard(lease.lease_id)
        for r in lease.resources:
            if self._owners.get(r) == lease:
                del self._owners[r]

    def _quarantine_lease(self, lease, reason, last_stage):
        record = QuarantineRecord(lease.operation_id, lease.resources, reason, last_stage, monotonic())
        for r in lease.resources:
            self._quarantine[r] = record
        self._diagnostics.append("operation=%s quarantined at %s: %s" %
                                 (lease.operation_id, last_stage or "unknown", reason))
        return record

    def release(self, lease: ResourceLease, terminal_result: OperationStatus,
                *, remote_state_known: bool = True, last_stage: str = ""):
        with self._cv:
            current = self._owned(lease)
            if terminal_result == OperationStatus.UNCERTAIN or (
                terminal_result == OperationStatus.PARTIAL and not remote_state_known):
                return self._quarantine_lease(current, "Hasil remote belum pasti.", last_stage)
            if terminal_result not in {OperationStatus.SUCCESS, OperationStatus.FAILED,
                OperationStatus.CANCELLED, OperationStatus.PARTIAL, OperationStatus.CONFLICT}:
                raise ContractError("Terminal result tidak dikenal.")
            if (terminal_result in {OperationStatus.FAILED, OperationStatus.CANCELLED}
                    and lease.lease_id in self._mutation_started):
                raise ContractError("FAILED/CANCELLED tidak boleh melepas lock setelah batas mutasi dimulai; gunakan PARTIAL/UNCERTAIN dan rekonsiliasi.")
            self._drop(current)
            self._cv.notify_all()
            return None

    def quarantine(self, lease: ResourceLease, reason: str, last_stage: str = ""):
        if not reason.strip():
            raise ContractError("Alasan karantina wajib diisi.")
        with self._cv:
            return self._quarantine_lease(self._owned(lease), reason, last_stage)

    def enter_safe_mode(self, reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise ContractError("Alasan SAFE_MODE wajib diisi.")
        with self._cv:
            self._safe_mode_reason = reason.strip()
            self._diagnostics.append("GLOBAL SAFE_MODE: " + self._safe_mode_reason)
            self._cv.notify_all()

    def restore_quarantine(self, operation_id: UUID, resources: Iterable[BranchResource],
                           reason: str, last_stage: str = "") -> QuarantineRecord:
        """Restore persisted unresolved resources before accepting new work."""
        if not isinstance(operation_id, UUID):
            raise ContractError("operation_id pemulihan harus UUID.")
        if not isinstance(reason, str) or not reason.strip():
            raise ContractError("Alasan pemulihan wajib diisi.")
        normalized = self._normalize(resources)
        with self._cv:
            if any(resource in self._owners for resource in normalized):
                raise CoordinatorError("Tidak dapat memulihkan quarantine saat resource masih memiliki owner aktif.")
            record = QuarantineRecord(operation_id, normalized, reason, last_stage, monotonic())
            for resource in normalized:
                self._quarantine.setdefault(resource, record)
            self._recovery.append({
                "operation_id": str(operation_id),
                "resources": tuple((r.repository_key, r.branch_name) for r in normalized),
                "last_stage": last_stage,
                "state": "quarantined",
                "instruction": "Reconcile durable journal and remote state before any new mutation.",
            })
            self._diagnostics.append(
                "startup recovery operation=%s restored %d quarantined resource(s)" %
                (operation_id, len(normalized))
            )
            self._cv.notify_all()
            return record

    def reconcile(self, resource: BranchResource, evidence: str, recovery_decision: str):
        if not evidence.strip():
            raise ReconciliationError("Bukti rekonsiliasi wajib diisi.")
        if recovery_decision not in {"safe", "keep_quarantined"}:
            raise ReconciliationError("Keputusan harus safe atau keep_quarantined.")
        with self._cv:
            record = self._quarantine.get(resource)
            if record is None:
                raise ReconciliationError("Resource tidak dikarantina.")
            self._recovery.append({"operation_id": str(record.operation_id),
                "resource": (resource.repository_key, resource.branch_name),
                "evidence": evidence, "decision": recovery_decision, "timestamp": monotonic()})
            if recovery_decision == "keep_quarantined":
                return
            del self._quarantine[resource]
            lease = next((x for x in self._leases.values()
                          if x.operation_id == record.operation_id), None)
            if lease and all(r not in self._quarantine for r in lease.resources):
                self._drop(lease)
            self._cv.notify_all()

    def request_cancel(self, lease: ResourceLease, job):
        # Never hold the coordinator mutex while acquiring JobLifecycle's lock.
        # Worker code may need the opposite sequence at the mutation boundary.
        with self._cv:
            self._owned(lease)
        safe = bool(job.request_cancel())
        with self._cv:
            try:
                self._owned(lease)
            except LeaseOwnershipError:
                # The worker may have completed and released the lease meanwhile.
                return False
            if not safe:
                self._mutation_started.add(lease.lease_id)
            else:
                self._drop(lease)
                self._cv.notify_all()
            return safe

    def begin_shutdown(self):
        with self._cv:
            self._closing = True
            queued = tuple(w.operation_id for w in self._waiters)
            self._waiters.clear()
            for lease in self._leases.values():
                self._diagnostics.append(
                    "shutdown active operation=%s; explicit resolution required" % lease.operation_id)
            self._cv.notify_all()
            return queued

    def quarantine_unresolved_on_shutdown(self, last_stage: str = "shutdown"):
        with self._cv:
            records = []
            for lease in tuple(self._leases.values()):
                record = self._quarantine_lease(
                    lease, "Shutdown deadline; remote outcome requires recovery.", last_stage)
                records.append(record)
                self._recovery.append({"operation_id": str(lease.operation_id),
                    "resources": tuple((r.repository_key, r.branch_name) for r in lease.resources),
                    "last_stage": last_stage, "state": "quarantined",
                    "instruction": "Reconcile remote state before another mutation."})
            self._cv.notify_all()
            return tuple(records)

    def snapshot_for_diagnostics(self):
        """Expose only UI-required coordinator fields with pre-materialization bounds."""
        with self._cv:
            if len(self._owners) > MAX_SNAPSHOT_LOCKED_RESOURCES:
                raise CoordinatorSnapshotLimitExceeded(
                    "Active resource count exceeds the diagnostics safety limit."
                )
            if len(self._quarantine) > MAX_SNAPSHOT_QUARANTINED_RESOURCES:
                raise CoordinatorSnapshotLimitExceeded(
                    "Quarantine count exceeds the diagnostics safety limit."
                )
            # Do not copy internal diagnostics/recovery histories: they are not
            # part of the UI contract and may contain large private evidence.
            return {
                "safe_mode": self._safe_mode_reason is not None,
                "safe_mode_reason": self._safe_mode_reason,
                "active_leases": len(self._leases),
                # Resource-level evidence is required for cross-source diagnostics.
                # Both collections are immutable and captured under this lock.
                "active_resources": tuple(sorted(self._owners)),
                "quarantined_resources": tuple(sorted(self._quarantine)),
                # Correlate resource observations to their owning operation. A
                # resource-only match could hide a stale journal row for another op.
                "active_operation_resources": tuple(sorted(
                    (str(lease.operation_id), resource.repository_key, resource.branch_name)
                    for resource, lease in self._owners.items()
                )),
                "quarantined_operation_resources": tuple(sorted(
                    (str(record.operation_id), resource.repository_key, resource.branch_name)
                    for resource, record in self._quarantine.items()
                )),
            }

    def snapshot(self):
        """Return a bounded immutable snapshot or reject it without partial copies."""
        with self._cv:
            counts = (
                (len(self._owners), MAX_SNAPSHOT_LOCKED_RESOURCES),
                (len(self._quarantine), MAX_SNAPSHOT_QUARANTINED_RESOURCES),
                (len(self._waiters), MAX_SNAPSHOT_QUEUED_OPERATIONS),
                (len(self._diagnostics), MAX_SNAPSHOT_DIAGNOSTIC_MESSAGES),
                (len(self._recovery), MAX_SNAPSHOT_RECOVERY_RECORDS),
            )
            if any(actual > limit for actual, limit in counts):
                raise CoordinatorSnapshotLimitExceeded("Coordinator snapshot exceeds a configured safety limit.")
            # Check collection sizes before sorting, copying, or materializing.
            return {"closing": self._closing, "safe_mode": self._safe_mode_reason is not None,
                "safe_mode_reason": self._safe_mode_reason, "active_leases": len(self._leases),
                "locked_resources": tuple(sorted(self._owners)),
                "quarantined_resources": tuple(sorted(self._quarantine)),
                "queued_operations": tuple(w.operation_id for w in self._waiters),
                "diagnostics": tuple(self._diagnostics),
                "recovery_records": tuple(dict(x) for x in self._recovery)}
