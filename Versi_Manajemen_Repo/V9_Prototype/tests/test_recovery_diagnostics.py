"""Read-only and redaction tests for the RecoveryDiagnostics contract."""
import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4

from engine_v9.application_host import ApplicationHost
from engine_v9.concurrency import ConcurrencyCoordinator, BranchResource
from engine_v9.contracts import OperationStatus
from engine_v9.recovery_diagnostics import RecoveryDiagnostics


class FakeGuard:
    def acquire(self):
        return None

    def close(self):
        return None


class RecoveryDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "recovery.sqlite3"
        self.coordinator = ConcurrencyCoordinator()
        self.host = ApplicationHost(
            self.path, coordinator=self.coordinator, guard_factory=FakeGuard,
        ).start()
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        if self.host.state.value not in {"stopped", "new"}:
            try:
                self.host.shutdown()
            except RuntimeError:
                # Corrupt-journal test intentionally leaves the host fail-closed.
                pass

    def _add_operation(self, state, repository, branch, *, outcome="not_started"):
        operation_id = uuid4()
        self.host.journal.create_operation(
            operation_id, operation_kind="move",
            plan_fingerprint="PRIVATE_PLAN_FINGERPRINT_SECRET",
            app_instance_id="diagnostics-test",
            resources=[{
                "repository_key": repository, "branch_name": branch,
                "resource_role": "source",
            }],
        )
        self.host.journal.append_event(
            operation_id, idempotency_key="lease", event_type="lease_acquired",
            stage="lease", new_state="LEASED", remote_outcome="not_started",
            resource_state="locked",
            details={"token": "TOP_SECRET_TOKEN", "file_contents": "PRIVATE_FILE_BYTES"},
        )
        if state in {"MUTATION_STARTED", "QUARANTINED"}:
            self.host.journal.append_event(
                operation_id, idempotency_key="mutation", event_type="mutation_boundary",
                stage="copy", new_state="MUTATION_STARTED", remote_outcome="unknown",
                resource_state="quarantined",
                details={"authorization": "Bearer TOP_SECRET_TOKEN"},
            )
        if state == "QUARANTINED":
            self.host.journal.append_event(
                operation_id, idempotency_key="quarantine", event_type="quarantined",
                stage="copy", new_state="QUARANTINED", remote_outcome="unknown",
                resource_state="quarantined",
                details={"raw_exception": "PRIVATE_EXCEPTION_TEXT"},
            )
        return operation_id

    def test_json_serialization_does_not_hold_coordinator_lock(self):
        report = RecoveryDiagnostics(self.host).snapshot()
        entered = threading.Event()
        release = threading.Event()
        original_dumps = json.dumps

        def blocking_dumps(*args, **kwargs):
            entered.set()
            if not release.wait(2):
                raise TimeoutError("test serializer release timed out")
            return original_dumps(*args, **kwargs)

        result = []
        acquired = threading.Event()
        def contender():
            lease = self.coordinator.acquire(uuid4(), [
                BranchResource("github-repo-id:9001", "main")
            ])
            self.coordinator.release(lease, OperationStatus.SUCCESS)
            acquired.set()
        with patch("engine_v9.recovery_diagnostics.json.dumps", side_effect=blocking_dumps):
            worker = threading.Thread(target=lambda: result.append(report.to_dict()))
            worker.start()
            self.assertTrue(entered.wait(1))
            contender_thread = threading.Thread(target=contender)
            contender_thread.start()
            progressed_without_serializer_release = acquired.wait(0.5)
            release.set()
            worker.join(1)
            contender_thread.join(1)
        self.assertTrue(progressed_without_serializer_release)
        self.assertFalse(worker.is_alive())
        self.assertFalse(contender_thread.is_alive())
        self.assertEqual(len(result), 1)

    def test_report_is_read_only_and_contains_allowlisted_fields_only(self):
        self._add_operation("LEASED", "github-repo-id:101", "main")
        self._add_operation("MUTATION_STARTED", "github-repo-id:202", "release")
        self._add_operation("QUARANTINED", "github-repo-id:303", "develop")
        before = (
            self.host.journal.list_recovery_operations(),
            self.coordinator.snapshot(),
        )
        report = RecoveryDiagnostics(self.host).snapshot()
        second_report = RecoveryDiagnostics(self.host).snapshot()
        first_payload = report.to_dict()
        second_payload = second_report.to_dict()
        for temporal_field in ("snapshot_at_utc", "journal_snapshot_at_utc",
                               "coordinator_snapshot_at_utc", "snapshot_skew_ms"):
            first_payload.pop(temporal_field)
            second_payload.pop(temporal_field)
        self.assertEqual(first_payload, second_payload)
        after = (
            self.host.journal.list_recovery_operations(),
            self.coordinator.snapshot(),
        )
        self.assertEqual(before, after)
        payload = report.to_dict()
        self.assertEqual(payload["contract_version"], 1)
        self.assertTrue(payload["journal_available"])
        self.assertEqual(
            {item["state"] for item in payload["unresolved_operations"]},
            {"LEASED", "MUTATION_STARTED", "QUARANTINED"},
        )
        serialized = json.dumps(payload, sort_keys=True)
        for secret in (
            "TOP_SECRET_TOKEN", "PRIVATE_FILE_BYTES", "PRIVATE_PLAN_FINGERPRINT_SECRET",
            "PRIVATE_EXCEPTION_TEXT", "authorization", "details_json",
        ):
            self.assertNotIn(secret, serialized)
        self.assertEqual(
            set(payload),
            {
                "contract_version", "host_state", "safe_mode", "safe_reason_code",
                "journal_available", "journal_error_code", "unresolved_operations",
                "quarantined_resources", "next_action", "snapshot_at_utc",
                "journal_snapshot_at_utc", "coordinator_snapshot_at_utc",
                "consistency_kind", "snapshot_skew_ms", "cross_source_status",
                "consistency_warnings",
            },
        )
        self.assertEqual(
            set(payload["unresolved_operations"][0]),
            {"operation_id", "state", "last_stage", "remote_outcome", "resources", "next_action"},
        )

    def test_refresh_uses_single_snapshot_without_full_validation_or_n_plus_one_reads(self):
        self._add_operation("LEASED", "github-repo-id:snapshot", "main")
        with (
            patch.object(self.host.journal, "validate", side_effect=AssertionError("full validation called")),
            patch.object(self.host.journal, "list_recovery_operations", side_effect=AssertionError("legacy list called")),
            patch.object(self.host.journal, "get_operation", side_effect=AssertionError("per-operation read called")),
        ):
            report = RecoveryDiagnostics(self.host).snapshot()
        self.assertTrue(report.journal_available)
        self.assertTrue(report.snapshot_at_utc.endswith("+00:00"))
        self.assertTrue(report.journal_snapshot_at_utc.endswith("+00:00"))
        self.assertTrue(report.coordinator_snapshot_at_utc.endswith("+00:00"))
        self.assertEqual(report.consistency_kind, "BEST_EFFORT_NON_ATOMIC")
        self.assertIsInstance(report.snapshot_skew_ms, float)
        from datetime import datetime
        parsed = datetime.fromisoformat(report.snapshot_at_utc)
        self.assertIsNotNone(parsed.tzinfo)
        self.assertEqual(parsed.utcoffset().total_seconds(), 0)
        self.assertEqual(len(report.unresolved_operations), 1)
        self.assertEqual(report.unresolved_operations[0].resources[0].branch_name, "main")

    def test_overlapping_claims_and_global_safe_mode_are_reported_without_mutation(self):
        self._add_operation("LEASED", "github-repo-id:overlap", "main")
        self._add_operation("MUTATION_STARTED", "github-repo-id:overlap", "main")
        self.coordinator.enter_safe_mode("internal reason with PRIVATE_EXCEPTION_TEXT")
        before = self.coordinator.snapshot()
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(before, self.coordinator.snapshot())
        self.assertTrue(report.safe_mode)
        self.assertEqual(report.host_state, "ready")
        self.assertEqual(report.safe_reason_code, "SAFE_MODE_ACTIVE")
        self.assertEqual(report.next_action, "STOP_MUTATIONS_AND_INSPECT_RECOVERY")
        self.assertNotIn("PRIVATE_EXCEPTION_TEXT", json.dumps(report.to_dict()))

    def test_invalid_operation_ids_and_unsafe_resources_are_excluded(self):
        from engine_v9.recovery_diagnostics import DiagnosticResource

        self.assertIsNone(RecoveryDiagnostics._safe_resource(
            "github-repo-id:42", "feature\\nsecret", "locked"
        ))
        self.assertIsNone(RecoveryDiagnostics._safe_resource(
            "x" * 201, "main", "locked"
        ))
        valid = RecoveryDiagnostics._safe_resource(
            "github-repo-id:42", "feature/branch-name", "locked"
        )
        self.assertIsNotNone(valid)
        self.assertEqual(valid.branch_name, "feature/branch-name")

        malformed_records = [
            [None],
            [{"operation_id": "invalid\\nidentifier", "state": "LEASED",
              "last_stage": "lease", "remote_outcome": "not_started",
              "resources": [{"repository_key": "github-repo-id:42",
                             "branch_name": "main", "recovery_state": "locked"}]}],
            [{"operation_id": str(uuid4()), "state": "LEASED",
              "last_stage": "lease", "remote_outcome": "not_started",
              "resources": [{"repository_key": "github-repo-id:42",
                             "branch_name": "main" + chr(10) + "spoof", "recovery_state": "locked"}]}],
            [{"operation_id": str(uuid4()), "state": "LEASED",
              "last_stage": "lease", "remote_outcome": "not_started",
              "resources": []}],
        ]
        for records in malformed_records:
            with self.subTest(records=records):
                self.host.journal.list_unresolved_operations_snapshot = lambda records=records: records
                report = RecoveryDiagnostics(self.host).snapshot()
                self.assertFalse(report.journal_available)
                self.assertEqual(report.journal_error_code, "JOURNAL_READ_OR_INTEGRITY_FAILURE")
                self.assertEqual(report.unresolved_operations, ())
                self.assertEqual(report.next_action, "KEEP_MUTATIONS_DISABLED_AND_REPAIR_JOURNAL")

    def test_malformed_later_record_discards_earlier_valid_rows(self):
        valid = {
            "operation_id": str(uuid4()), "state": "LEASED",
            "last_stage": "lease", "remote_outcome": "not_started",
            "resources": [{"repository_key": "github-repo-id:42",
                           "branch_name": "main", "recovery_state": "locked"}],
        }
        self.host.journal.list_unresolved_operations_snapshot = lambda: [valid, {"broken": True}]
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertFalse(report.journal_available)
        self.assertEqual(report.unresolved_operations, ())
        self.assertEqual(report.journal_error_code, "JOURNAL_READ_OR_INTEGRITY_FAILURE")

    def test_diagnostics_rejects_oversized_unresolved_and_resource_collections(self):
        valid = {
            "operation_id": str(uuid4()), "state": "LEASED",
            "last_stage": "lease", "remote_outcome": "not_started",
            "resources": [{"repository_key": "repo:1", "branch_name": "main",
                           "recovery_state": "locked"}],
        }
        from engine_v9.recovery_diagnostics import _MAX_UNRESOLVED_OPERATIONS, _MAX_RESOURCES_PER_OPERATION
        self.host.journal.list_unresolved_operations_snapshot = lambda: [valid] * (_MAX_UNRESOLVED_OPERATIONS + 1)
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertFalse(report.journal_available)
        self.assertEqual(report.unresolved_operations, ())
        self.assertEqual(report.journal_error_code, "JOURNAL_READ_OR_INTEGRITY_FAILURE")

        oversized = dict(valid)
        oversized["resources"] = [valid["resources"][0]] * (_MAX_RESOURCES_PER_OPERATION + 1)
        self.host.journal.list_unresolved_operations_snapshot = lambda: [oversized]
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertFalse(report.journal_available)
        self.assertEqual(report.unresolved_operations, ())

    def test_diagnostics_rejects_oversized_quarantine_snapshot_fail_closed(self):
        from engine_v9.recovery_diagnostics import _MAX_QUARANTINED_RESOURCES
        original = self.coordinator.snapshot_for_diagnostics
        def oversized_snapshot():
            result = original()
            result["quarantined_resources"] = tuple(
                type("Resource", (), {"repository_key": f"repo:{i}", "branch_name": "main"})()
                for i in range(_MAX_QUARANTINED_RESOURCES + 1)
            )
            return result
        self.coordinator.snapshot_for_diagnostics = oversized_snapshot
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertTrue(report.safe_mode)
        self.assertEqual(report.safe_reason_code, "DIAGNOSTICS_SOURCE_INVALID")
        self.assertEqual(report.quarantined_resources, ())
        self.assertEqual(report.next_action, "STOP_MUTATIONS_AND_INSPECT_RECOVERY")

    def test_coordinator_snapshot_overflow_is_reported_as_safe_mode(self):
        def fail_snapshot():
            from engine_v9.concurrency import CoordinatorSnapshotLimitExceeded
            raise CoordinatorSnapshotLimitExceeded("private internal detail")
        self.coordinator.snapshot_for_diagnostics = fail_snapshot
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertTrue(report.safe_mode)
        self.assertEqual(report.safe_reason_code, "DIAGNOSTICS_SOURCE_INVALID")
        self.assertEqual(report.quarantined_resources, ())
        self.assertEqual(report.next_action, "STOP_MUTATIONS_AND_INSPECT_RECOVERY")
        self.assertNotIn("private internal detail", repr(report))

    def test_diagnostics_serialized_payload_budget_is_enforced(self):
        from engine_v9.recovery_diagnostics import _MAX_SERIALIZED_DIAGNOSTICS_BYTES
        report = RecoveryDiagnostics(self.host).snapshot()
        with patch("engine_v9.recovery_diagnostics._MAX_SERIALIZED_DIAGNOSTICS_BYTES", 1):
            with self.assertRaises(ValueError):
                report.to_dict()


    def test_source_snapshots_are_explicitly_separate_and_non_atomic(self):
        order = []
        original_coordinator = self.coordinator.snapshot_for_diagnostics
        original_journal = self.host.journal.list_unresolved_operations_snapshot

        def coordinator_read():
            order.append("coordinator")
            return original_coordinator()

        def journal_read():
            order.append("journal")
            return original_journal()

        self.coordinator.snapshot_for_diagnostics = coordinator_read
        self.host.journal.list_unresolved_operations_snapshot = journal_read
        report = RecoveryDiagnostics(self.host).snapshot()

        self.assertEqual(order, ["coordinator", "journal"])
        self.assertEqual(report.consistency_kind, "BEST_EFFORT_NON_ATOMIC")
        self.assertIsNotNone(report.coordinator_snapshot_at_utc)
        self.assertIsNotNone(report.journal_snapshot_at_utc)
        self.assertIsNotNone(report.snapshot_skew_ms)
        self.assertGreaterEqual(report.snapshot_skew_ms, 0)
        self.assertTrue(report.snapshot_at_utc.endswith("+00:00"))

    def test_failed_source_has_no_snapshot_timestamp_and_no_false_skew(self):
        original = self.host.journal.list_unresolved_operations_snapshot
        self.host.journal.list_unresolved_operations_snapshot = lambda: (_ for _ in ()).throw(
            RuntimeError("private journal failure")
        )
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertIsNone(report.journal_snapshot_at_utc)
        self.assertIsNotNone(report.coordinator_snapshot_at_utc)
        self.assertIsNone(report.snapshot_skew_ms)
        self.assertFalse(report.journal_available)
        self.assertEqual(report.consistency_kind, "BEST_EFFORT_NON_ATOMIC")

        self.host.journal.list_unresolved_operations_snapshot = original
        self.coordinator.snapshot_for_diagnostics = lambda: (_ for _ in ()).throw(
            __import__("engine_v9.concurrency", fromlist=["CoordinatorSnapshotLimitExceeded"]).CoordinatorSnapshotLimitExceeded()
        )
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertIsNone(report.coordinator_snapshot_at_utc)
        self.assertIsNotNone(report.journal_snapshot_at_utc)
        self.assertIsNone(report.snapshot_skew_ms)
        self.assertTrue(report.safe_mode)

    def test_corrupt_journal_is_reported_without_recreating_or_overwriting_it(self):
        self.host.shutdown()
        original = b"damaged sqlite database; PRIVATE_EXCEPTION_TEXT"
        self.path.write_bytes(original)
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertFalse(report.journal_available)
        self.assertEqual(report.journal_error_code, "JOURNAL_READ_OR_INTEGRITY_FAILURE")
        self.assertEqual(report.next_action, "KEEP_MUTATIONS_DISABLED_AND_REPAIR_JOURNAL")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertNotIn("PRIVATE_EXCEPTION_TEXT", json.dumps(report.to_dict()))

    def test_unresolved_journal_resource_without_active_or_quarantine_is_mismatch(self):
        self._add_operation("LEASED", "github-repo-id:orphan-journal", "main")
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "MISMATCH", report.consistency_warnings)
        self.assertIn("JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED", report.consistency_warnings)
        self.assertEqual(report.next_action, "MANUAL_RECONCILIATION_REQUIRED")

    def test_coordinator_quarantine_without_journal_record_is_unknown(self):
        operation_id = uuid4()
        resource = BranchResource("github-repo-id:orphan-coordinator", "release")
        lease = self.coordinator.acquire(operation_id, [resource])
        self.coordinator.quarantine(lease, "test quarantine", "copy")
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN", report.consistency_warnings)
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)
        self.assertNotIn("COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR",
                         report.consistency_warnings)

    def test_matching_active_and_quarantined_resources_are_consistent(self):
        active_id = self._add_operation("LEASED", "github-repo-id:active-match", "main")
        active_lease = self.coordinator.acquire(active_id, [
            BranchResource("github-repo-id:active-match", "main")
        ])
        self.assertIsNotNone(active_lease)
        active_report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(active_report.cross_source_status, "CONSISTENT")
        self.assertEqual(active_report.consistency_warnings, ())

        quarantine_id = self._add_operation(
            "QUARANTINED", "github-repo-id:quarantine-match", "release"
        )
        quarantine_lease = self.coordinator.acquire(quarantine_id, [
            BranchResource("github-repo-id:quarantine-match", "release")
        ])
        self.coordinator.quarantine(quarantine_lease, "test quarantine", "copy")
        quarantine_report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(quarantine_report.cross_source_status, "CONSISTENT", quarantine_report.consistency_warnings)
        self.assertEqual(quarantine_report.consistency_warnings, ())

    def test_failed_source_makes_cross_source_status_unknown_not_consistent(self):
        self._add_operation("LEASED", "github-repo-id:unknown-source", "main")
        self.host.journal.list_unresolved_operations_snapshot = lambda: (_ for _ in ()).throw(
            RuntimeError("private journal failure")
        )
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("CROSS_SOURCE_COMPARISON_UNAVAILABLE", report.consistency_warnings)

    def test_active_resource_snapshot_is_immutable_and_read_only(self):
        operation_id = self._add_operation("LEASED", "github-repo-id:active-readonly", "main")
        lease = self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:active-readonly", "main")
        ])
        before = self.coordinator.snapshot()
        report = RecoveryDiagnostics(self.host).snapshot()
        after = self.coordinator.snapshot()
        self.assertEqual(before, after)
        self.assertEqual(report.cross_source_status, "CONSISTENT")
        self.assertIn(("github-repo-id:active-readonly", "main"),
                      {(x.repository_key, x.branch_name) for x in self.coordinator.snapshot_for_diagnostics()["active_resources"]})

    def test_same_resource_owned_by_different_operation_does_not_form_a_pair(self):
        journal_operation_id = self._add_operation(
            "LEASED", "github-repo-id:shared-resource", "main"
        )
        coordinator_operation_id = uuid4()
        self.assertNotEqual(journal_operation_id, coordinator_operation_id)
        lease = self.coordinator.acquire(coordinator_operation_id, [
            BranchResource("github-repo-id:shared-resource", "main")
        ])
        self.coordinator.quarantine(lease, "different operation", "copy")
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)

    def _journal_rows(self, state="LEASED", repository="github-repo-id:pair-test", branch="main"):
        operation_id = self._add_operation(state, repository, branch)
        rows = self.host.journal.list_unresolved_operations_snapshot()
        return operation_id, rows

    def test_duplicate_journal_operation_resource_pair_is_unknown(self):
        _, rows = self._journal_rows()
        duplicate = dict(rows[0])
        duplicate["resources"] = list(rows[0]["resources"]) + [dict(rows[0]["resources"][0])]
        self.host.journal.list_unresolved_operations_snapshot = lambda: [duplicate]
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("JOURNAL_SNAPSHOT_INVALID", report.consistency_warnings)
        self.assertIn("CROSS_SOURCE_COMPARISON_UNAVAILABLE", report.consistency_warnings)
        self.assertEqual(report.unresolved_operations, ())

    def test_duplicate_journal_operation_record_is_unknown(self):
        _, rows = self._journal_rows()
        self.host.journal.list_unresolved_operations_snapshot = lambda: [rows[0], rows[0]]
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("JOURNAL_SNAPSHOT_INVALID", report.consistency_warnings)
        self.assertFalse(report.journal_available)

    def test_duplicate_coordinator_active_pair_is_unknown(self):
        operation_id = self._add_operation("LEASED", "github-repo-id:duplicate-active", "main")
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:duplicate-active", "main")
        ])
        original = self.coordinator.snapshot_for_diagnostics
        def duplicate():
            snap = original()
            snap["active_operation_resources"] += snap["active_operation_resources"]
            return snap
        self.coordinator.snapshot_for_diagnostics = duplicate
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_PAIR_SNAPSHOT_INVALID", report.consistency_warnings)

    def test_duplicate_coordinator_quarantine_pair_is_unknown(self):
        operation_id = uuid4()
        resource = BranchResource("github-repo-id:duplicate-quarantine", "main")
        lease = self.coordinator.acquire(operation_id, [resource])
        self.coordinator.quarantine(lease, "test", "copy")
        original = self.coordinator.snapshot_for_diagnostics
        def duplicate():
            snap = original()
            snap["quarantined_operation_resources"] += snap["quarantined_operation_resources"]
            return snap
        self.coordinator.snapshot_for_diagnostics = duplicate
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_PAIR_SNAPSHOT_INVALID", report.consistency_warnings)

    def test_same_operation_active_and_quarantine_overlap_is_consistent_overlay(self):
        operation_id = self._add_operation("QUARANTINED", "github-repo-id:overlap-pair", "main")
        lease = self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:overlap-pair", "main")
        ])
        self.coordinator.quarantine(lease, "test overlay", "copy")
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "CONSISTENT", report.consistency_warnings)
        self.assertNotIn("COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
                         report.consistency_warnings)

    def test_active_and_quarantine_same_resource_with_different_owners_is_unknown(self):
        self._add_operation("LEASED", "github-repo-id:owner-conflict", "main")
        original = self.coordinator.snapshot_for_diagnostics
        def conflicting_owners():
            snap = original()
            snap["active_resources"] = (BranchResource("github-repo-id:owner-conflict", "main"),)
            snap["quarantined_resources"] = snap["active_resources"]
            snap["active_operation_resources"] = ((str(uuid4()), "github-repo-id:owner-conflict", "main"),)
            snap["quarantined_operation_resources"] = ((str(uuid4()), "github-repo-id:owner-conflict", "main"),)
            return snap
        self.coordinator.snapshot_for_diagnostics = conflicting_owners
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
                      report.consistency_warnings)

    def test_malformed_coordinator_pair_is_unknown_not_empty_or_consistent(self):
        self._add_operation("LEASED", "github-repo-id:malformed-pair", "main")
        original = self.coordinator.snapshot_for_diagnostics
        def malformed():
            snap = original()
            snap["active_operation_resources"] = (("not-a-uuid", "repo:1", "main"),)
            return snap
        self.coordinator.snapshot_for_diagnostics = malformed
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_PAIR_SNAPSHOT_INVALID", report.consistency_warnings)

    def test_oversized_coordinator_pair_collection_is_unknown(self):
        from engine_v9.recovery_diagnostics import _MAX_QUARANTINED_RESOURCES
        original = self.coordinator.snapshot_for_diagnostics
        def oversized():
            snap = original()
            snap["active_operation_resources"] = tuple(
                (str(uuid4()), f"repo:{i}", "main")
                for i in range(_MAX_QUARANTINED_RESOURCES + 1)
            )
            snap["active_resources"] = tuple(
                BranchResource(f"repo:{i}", "main")
                for i in range(_MAX_QUARANTINED_RESOURCES + 1)
            )
            return snap
        self.coordinator.snapshot_for_diagnostics = oversized
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_RESOURCE_SNAPSHOT_INVALID", report.consistency_warnings)

    def test_journal_invalid_and_coordinator_invalid_warning_order_is_stable(self):
        self.host.journal.list_unresolved_operations_snapshot = lambda: [{"broken": True}]
        original = self.coordinator.snapshot_for_diagnostics
        def malformed():
            snap = original()
            snap["active_operation_resources"] = (("bad-id", "repo:1", "main"),)
            return snap
        self.coordinator.snapshot_for_diagnostics = malformed
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertEqual(report.consistency_warnings, (
            "JOURNAL_SNAPSHOT_UNAVAILABLE",
            "COORDINATOR_PAIR_SNAPSHOT_INVALID",
            "JOURNAL_SNAPSHOT_INVALID",
            "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
        ))


    def test_unresolved_operation_with_reconciled_resource_is_unknown(self):
        operation_id = self._add_operation("LEASED", "github-repo-id:resource-reconciled", "main")
        self.host.journal.append_event(
            operation_id, idempotency_key="resource-reconciled",
            event_type="resource_reconciled", stage="source_refresh",
            resource_state="reconciled",
        )
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:resource-reconciled", "main")
        ])
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.unresolved_operations[0].state, "LEASED")
        self.assertEqual(report.unresolved_operations[0].resources[0].state, "reconciled")
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("UNRESOLVED_OPERATION_HAS_RECONCILED_RESOURCE", report.consistency_warnings)

    def test_terminal_journal_operation_still_active_in_coordinator_is_unknown(self):
        operation_id = self._add_operation("MUTATION_STARTED", "github-repo-id:terminal-active", "main")
        self.host.journal.append_event(
            operation_id, idempotency_key="operation-succeeded",
            event_type="operation_succeeded", stage="source_refresh",
            new_state="SUCCEEDED", remote_outcome="known",
            resource_state="reconciled",
        )
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:terminal-active", "main")
        ])
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.unresolved_operations, ())
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_RESOURCE_RETAINED_FOR_TERMINAL_OPERATION",
                      report.consistency_warnings)


    def test_terminal_operation_without_resource_rows_still_flags_coordinator_owner(self):
        operation_id = self._add_operation("MUTATION_STARTED", "github-repo-id:terminal-no-rows", "main")
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:terminal-no-rows", "main")
        ])
        self.host.journal.list_terminal_operation_resource_snapshot = lambda ids: [{
            "operation_id": str(operation_id), "state": "RECONCILED", "resources": []
        }]
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_RESOURCE_RETAINED_FOR_TERMINAL_OPERATION",
                      report.consistency_warnings)


    def test_coordinator_operation_missing_after_terminal_retention_is_unknown(self):
        operation_id = uuid4()
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:retained-terminal", "main")
        ])
        # Simulate terminal history pruned before this non-atomic diagnostics read.
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)
        self.assertNotIn("COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR",
                         report.consistency_warnings)

    def test_coordinator_operation_missing_during_snapshot_race_is_unknown(self):
        operation_id = uuid4()
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:snapshot-race", "main")
        ])
        # The coordinator was read first; the journal read can observe a different
        # lifecycle moment. Missing is deliberately UNKNOWN, not a mismatch.
        self.host.journal.list_terminal_operation_resource_snapshot = lambda ids: []
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)

    def test_terminal_lookup_accepts_more_than_one_thousand_coordinator_ids(self):
        from engine_v9.recovery_journal import (
            JournalIntegrityError, MAX_DIAGNOSTIC_COORDINATOR_OPERATION_IDS,
        )
        ids = [str(uuid4()) for _ in range(1100)]
        result = self.host.journal.list_terminal_operation_resource_snapshot(ids)
        self.assertEqual(result, [])
        too_many = ids + [
            str(uuid4())
            for _ in range(MAX_DIAGNOSTIC_COORDINATOR_OPERATION_IDS - len(ids) + 1)
        ]
        with self.assertRaises(JournalIntegrityError):
            self.host.journal.list_terminal_operation_resource_snapshot(too_many)

    def test_diagnostics_handles_more_than_one_thousand_coordinator_operation_ids(self):
        ids = [str(uuid4()) for _ in range(1001)]
        resources = tuple(
            BranchResource(f"github-repo-id:bounded-{i}", "main") for i in range(len(ids))
        )
        original = self.coordinator.snapshot_for_diagnostics
        def expanded_snapshot():
            snap = original()
            snap["active_resources"] = resources
            snap["active_operation_resources"] = tuple(
                (operation_id, resource.repository_key, resource.branch_name)
                for operation_id, resource in zip(ids, resources)
            )
            return snap
        self.coordinator.snapshot_for_diagnostics = expanded_snapshot
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)
        self.assertNotIn("TERMINAL_OPERATION_SNAPSHOT_INVALID",
                         report.consistency_warnings)


    def test_missing_coordinator_operation_id_keeps_unknown_over_other_mismatch(self):
        journal_id = self._add_operation(
            "LEASED", "github-repo-id:journal-only-private", "branch-private"
        )
        missing_id = uuid4()
        self.coordinator.acquire(missing_id, [
            BranchResource("github-repo-id:coordinator-only-private", "branch-secret")
        ])
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)
        # Once one source pair is missing, comparison is unavailable; do not
        # emit partial mismatch claims from the remaining evidence.
        self.assertNotIn("JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED",
                         report.consistency_warnings)
        self.assertIn("CROSS_SOURCE_COMPARISON_UNAVAILABLE",
                      report.consistency_warnings)
        warning_text = json.dumps(report.consistency_warnings)
        for secret in (str(missing_id), str(journal_id),
                       "github-repo-id:journal-only-private",
                       "github-repo-id:coordinator-only-private",
                       "branch-secret", "branch-private"):
            self.assertNotIn(secret, warning_text)

    def test_missing_operation_warning_is_deduplicated_and_deterministic(self):
        private_ids = [uuid4(), uuid4()]
        for index, operation_id in enumerate(private_ids):
            self.coordinator.acquire(operation_id, [
                BranchResource(f"github-repo-id:private-{index}", "main")
            ])
        first = RecoveryDiagnostics(self.host).snapshot()
        second = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(first.cross_source_status, "UNKNOWN")
        self.assertEqual(first.consistency_warnings, second.consistency_warnings)
        self.assertEqual(
            first.consistency_warnings.count("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL"),
            1,
        )
        for operation_id in private_ids:
            self.assertNotIn(str(operation_id), json.dumps(first.consistency_warnings))
        self.assertLessEqual(len(first.consistency_warnings), 13)

    def test_retention_warning_payload_remains_within_serialized_budget(self):
        from engine_v9.recovery_diagnostics import _MAX_SERIALIZED_DIAGNOSTICS_BYTES
        operation_id = uuid4()
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:payload-private", "main")
        ])
        report = RecoveryDiagnostics(self.host).snapshot()
        payload = report.to_dict()
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(encoded), _MAX_SERIALIZED_DIAGNOSTICS_BYTES)
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      payload["consistency_warnings"])
        self.assertLess(len(json.dumps(payload["consistency_warnings"])), 1024)

    def test_unknown_never_downgrades_to_consistent_when_partial_pairs_match(self):
        operation_id = self._add_operation("LEASED", "github-repo-id:partial-match", "main")
        self.coordinator.acquire(operation_id, [
            BranchResource("github-repo-id:partial-match", "main")
        ])
        original = self.coordinator.snapshot_for_diagnostics
        def malformed_extra():
            snap = original()
            snap["active_operation_resources"] += (("bad-id", "repo:2", "main"),)
            return snap
        self.coordinator.snapshot_for_diagnostics = malformed_extra
        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertNotEqual(report.cross_source_status, "CONSISTENT")


    def test_valid_overlay_plus_missing_operation_remains_unknown_without_double_counting(self):
        valid_id = self._add_operation(
            "QUARANTINED", "github-repo-id:overlay-valid", "main"
        )
        valid_resource = BranchResource("github-repo-id:overlay-valid", "main")
        valid_lease = self.coordinator.acquire(valid_id, [valid_resource])
        self.coordinator.quarantine(valid_lease, "overlay test", "copy")

        missing_id = uuid4()
        missing_resource = BranchResource("github-repo-id:overlay-missing", "main")
        missing_lease = self.coordinator.acquire(missing_id, [missing_resource])
        self.coordinator.quarantine(missing_lease, "missing journal test", "copy")

        captured_ids = []
        original_lookup = self.host.journal.list_terminal_operation_resource_snapshot
        def capture_terminal_lookup(operation_ids):
            captured_ids.append(tuple(operation_ids))
            return original_lookup(operation_ids)
        self.host.journal.list_terminal_operation_resource_snapshot = capture_terminal_lookup

        report = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(report.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                      report.consistency_warnings)
        self.assertIn("CROSS_SOURCE_COMPARISON_UNAVAILABLE",
                      report.consistency_warnings)
        self.assertNotIn("JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED",
                         report.consistency_warnings)
        self.assertNotIn("COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR",
                         report.consistency_warnings)
        self.assertEqual(len(captured_ids), 1)
        self.assertEqual(set(captured_ids[0]), {str(valid_id), str(missing_id)})
        self.assertEqual(len(captured_ids[0]), 2)
        self.assertEqual(sum(
            1 for item in report.quarantined_resources
            if item.repository_key == "github-repo-id:overlay-valid"
            and item.branch_name == "main"
        ), 1)
        warning_text = json.dumps(report.consistency_warnings)
        for secret in (str(valid_id), str(missing_id),
                       "github-repo-id:overlay-valid", "github-repo-id:overlay-missing"):
            self.assertNotIn(secret, warning_text)

    def test_overlay_and_missing_id_warning_order_is_independent_of_pair_order(self):
        valid_id = self._add_operation(
            "QUARANTINED", "github-repo-id:overlay-order", "main"
        )
        lease = self.coordinator.acquire(valid_id, [
            BranchResource("github-repo-id:overlay-order", "main")
        ])
        self.coordinator.quarantine(lease, "overlay order test", "copy")
        for index in range(2):
            self.coordinator.acquire(uuid4(), [
                BranchResource(f"github-repo-id:missing-order-{index}", "main")
            ])

        original = self.coordinator.snapshot_for_diagnostics
        first = RecoveryDiagnostics(self.host).snapshot()
        def reversed_snapshot():
            snap = original()
            for key in ("active_operation_resources", "quarantined_operation_resources",
                        "active_resources", "quarantined_resources"):
                snap[key] = tuple(reversed(snap[key]))
            return snap
        self.coordinator.snapshot_for_diagnostics = reversed_snapshot
        second = RecoveryDiagnostics(self.host).snapshot()
        self.assertEqual(first.cross_source_status, "UNKNOWN")
        self.assertEqual(second.cross_source_status, "UNKNOWN")
        self.assertEqual(first.consistency_warnings, second.consistency_warnings)
        self.assertEqual(first.consistency_warnings.count(
            "COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL"), 1)
        self.assertNotIn("COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
                         second.consistency_warnings)


if __name__ == "__main__":
    unittest.main()
