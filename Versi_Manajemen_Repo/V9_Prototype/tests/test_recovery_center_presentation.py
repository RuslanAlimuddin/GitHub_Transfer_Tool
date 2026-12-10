"""Tests for the read-only Indonesian Recovery Center presentation contract."""
import unittest
import threading
import json
from uuid import uuid4
from unittest.mock import patch

from engine_v9.recovery_diagnostics import (
    DiagnosticOperation,
    DiagnosticResource,
    RecoveryDiagnosticReport,
)
from engine_v9.recovery_center_presentation import build_recovery_center_view
from engine_v9.concurrency import ConcurrencyCoordinator, BranchResource
from engine_v9.contracts import OperationStatus


def make_report(**changes):
    values = {
        "contract_version": 1,
        "host_state": "ready",
        "safe_mode": False,
        "safe_reason_code": "NONE",
        "journal_available": True,
        "journal_error_code": "NONE",
        "unresolved_operations": (),
        "quarantined_resources": (),
        "next_action": "NO_RECOVERY_ACTION_REQUIRED",
        "snapshot_at_utc": "2026-12-01T00:00:00+00:00",
        "journal_snapshot_at_utc": "2026-12-01T00:00:00+00:00",
        "coordinator_snapshot_at_utc": "2026-12-01T00:00:00+00:00",
        "consistency_kind": "BEST_EFFORT_NON_ATOMIC",
        "snapshot_skew_ms": 0.5,
        "cross_source_status": "CONSISTENT",
        "consistency_warnings": (),
    }
    values.update(changes)
    return RecoveryDiagnosticReport(**values)


class RecoveryCenterPresentationTests(unittest.TestCase):
    def test_safe_mode_and_unavailable_journal_show_critical_guidance(self):
        report = make_report(
            safe_mode=True,
            safe_reason_code="SAFE_MODE_ACTIVE",
            journal_available=False,
            journal_error_code="JOURNAL_READ_OR_INTEGRITY_FAILURE",
            next_action="STOP_MUTATIONS_AND_INSPECT_RECOVERY",
        )
        view = build_recovery_center_view(report)
        self.assertTrue(view.read_only)
        self.assertEqual(view.host_state_label, "Siap")
        self.assertEqual(
            [banner.code for banner in view.banners],
            ["SAFE_MODE_ACTIVE", "JOURNAL_READ_OR_INTEGRITY_FAILURE"],
        )
        self.assertEqual(view.journal_status_label, "Tidak tersedia atau gagal dibaca")
        self.assertIn("memblokir pekerjaan baru", view.banners[0].message)
        self.assertIn("Jangan aktifkan perubahan", view.banners[1].message)
        self.assertIn("tetap dihentikan", view.footer_guidance)
        self.assertEqual(view.available_actions, ())

    def test_unknown_remote_outcome_has_explicit_no_automatic_retry_warning(self):
        resource = DiagnosticResource("github-repo-id:42", "main", "quarantined")
        operation = DiagnosticOperation(
            "op-123", "UNCERTAIN", "delete", "unknown", (resource,),
            "MANUAL_RECONCILIATION_REQUIRED",
        )
        view = build_recovery_center_view(make_report(
            unresolved_operations=(operation,),
            quarantined_resources=(resource,),
            next_action="MANUAL_RECONCILIATION_REQUIRED",
        ))
        item = view.operations[0]
        self.assertEqual(item.state_label, "Hasil belum pasti")
        self.assertEqual(item.stage_label, "Penghapusan sumber")
        self.assertEqual(item.outcome_label, "Hasil di GitHub belum diketahui")
        self.assertIn("JANGAN ulangi", item.outcome_warning)
        self.assertEqual(item.resources[0].repository_key, "github-repo-id:42")
        self.assertEqual(item.resources[0].branch_name, "main")
        self.assertEqual(item.resources[0].state_label, "Dikarantina")
        self.assertEqual(view.quarantined_resources[0].state_label, "Dikarantina")
        self.assertEqual(item.action_label, "Perlu pemeriksaan manual")
        self.assertEqual(view.available_actions, ())
        self.assertTrue(view.read_only)

    def test_leased_mutation_and_quarantined_states_have_indonesian_labels(self):
        operations = (
            DiagnosticOperation("1", "LEASED", "lease", "not_started", (), "REVIEW_BEFORE_RESUMING"),
            DiagnosticOperation("2", "MUTATION_STARTED", "copy", "unknown", (), "MANUAL_RECONCILIATION_REQUIRED"),
            DiagnosticOperation("3", "QUARANTINED", "destination_verification", "known", (), "MANUAL_RECONCILIATION_REQUIRED"),
        )
        view = build_recovery_center_view(make_report(unresolved_operations=operations))
        self.assertEqual(
            [item.state_label for item in view.operations],
            ["Resource sedang dikunci", "Perubahan mungkin sudah dimulai", "Dikarantina"],
        )
        self.assertEqual(
            [item.stage_label for item in view.operations],
            ["Penguncian resource", "Penyalinan", "Verifikasi tujuan"],
        )
        self.assertIn("JANGAN ulangi", view.operations[1].outcome_warning)

    def test_unavailable_journal_never_looks_like_an_empty_recovery_list(self):
        view = build_recovery_center_view(make_report(
            journal_available=False,
            journal_error_code="JOURNAL_READ_OR_INTEGRITY_FAILURE",
            unresolved_operations=(),
            next_action="KEEP_MUTATIONS_DISABLED_AND_REPAIR_JOURNAL",
        ))
        self.assertEqual(
            view.summary,
            "Daftar operasi belum dapat dipastikan karena journal tidak tersedia.",
        )
        self.assertEqual(view.empty_state_message, "")
        self.assertEqual(view.journal_status_label, "Tidak tersedia atau gagal dibaca")
        self.assertEqual(view.available_actions, ())

    def test_ready_and_safe_mode_are_distinct_states(self):
        view = build_recovery_center_view(make_report(
            host_state="ready",
            safe_mode=True,
            safe_reason_code="SAFE_MODE_ACTIVE",
        ))
        self.assertEqual(view.host_state_label, "Siap")
        self.assertTrue(any(b.code == "SAFE_MODE_ACTIVE" for b in view.banners))
        self.assertIn("Pengamanan aktif", view.footer_guidance)

    def test_snapshot_timestamp_is_preserved_in_view(self):
        view = build_recovery_center_view(make_report())
        self.assertEqual(view.snapshot_at_utc, "2026-12-01T00:00:00+00:00")
        self.assertEqual(view.journal_snapshot_at_utc, "2026-12-01T00:00:00+00:00")
        self.assertEqual(view.coordinator_snapshot_at_utc, "2026-12-01T00:00:00+00:00")
        self.assertEqual(view.consistency_kind, "BEST_EFFORT_NON_ATOMIC")
        self.assertEqual(view.snapshot_skew_ms, 0.5)

    def test_empty_recovery_state_and_non_ready_host_are_explained(self):
        view = build_recovery_center_view(make_report(
            host_state="stopping",
            next_action="APPLICATION_NOT_READY",
        ))
        self.assertEqual(view.host_state_label, "Sedang berhenti")
        self.assertEqual(view.summary, "Tidak ada operasi recovery yang tercatat belum selesai.")
        self.assertTrue(view.empty_state_message)
        self.assertIn("Tunggu", view.footer_guidance)
        self.assertEqual(view.available_actions, ())

    def test_unknown_codes_fail_closed_to_generic_manual_guidance(self):
        operation = DiagnosticOperation(
            "op-unknown", "INJECTED_SECRET_STATE", "INJECTED_SECRET_STAGE",
            "INJECTED_SECRET_OUTCOME", (), "INJECTED_SECRET_ACTION",
        )
        view = build_recovery_center_view(make_report(
            host_state="INJECTED_SECRET_HOST",
            unresolved_operations=(operation,),
            next_action="INJECTED_SECRET_ACTION",
        ))
        self.assertEqual(view.host_state_label, "Status aplikasi tidak dikenali")
        item = view.operations[0]
        self.assertEqual(item.state_label, "Status tidak dikenali")
        self.assertEqual(item.stage_label, "Tahap tidak diketahui")
        self.assertEqual(item.outcome_label, "Hasil remote tidak dikenali")
        self.assertIn("Jangan ulangi", item.outcome_warning)
        self.assertEqual(item.action_label, "Tindakan belum dipetakan")
        self.assertNotIn("INJECTED_SECRET", repr(view))
        self.assertEqual(view.available_actions, ())

    def test_serialized_view_payload_budget_is_enforced(self):
        resource = DiagnosticResource("github-repo-id:42", "main", "quarantined")
        operation = DiagnosticOperation(
            "00000000-0000-0000-0000-000000000001", "QUARANTINED", "delete",
            "unknown", (resource,), "MANUAL_RECONCILIATION_REQUIRED",
        )
        report = make_report(unresolved_operations=(operation,))
        with patch("engine_v9.recovery_center_presentation.MAX_SERIALIZED_RECOVERY_VIEW_BYTES", 1):
            with self.assertRaises(ValueError):
                build_recovery_center_view(report)

    def test_view_serialization_does_not_hold_coordinator_lock(self):
        coordinator = ConcurrencyCoordinator()
        report = make_report()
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
            lease = coordinator.acquire(uuid4(), [BranchResource("github-repo-id:9002", "main")])
            coordinator.release(lease, OperationStatus.SUCCESS)
            acquired.set()
        with patch("engine_v9.recovery_center_presentation.json.dumps", side_effect=blocking_dumps):
            worker = threading.Thread(target=lambda: result.append(build_recovery_center_view(report)))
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

    def test_rejects_non_diagnostics_input(self):
        with self.assertRaises(TypeError):
            build_recovery_center_view({"safe_mode": True})

    def test_cross_source_mismatch_is_a_read_only_warning(self):
        report = make_report(
            cross_source_status="MISMATCH",
            consistency_warnings=(
                "JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED",
                "COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR",
            ),
        )
        view = build_recovery_center_view(report)
        self.assertEqual(view.cross_source_status, "MISMATCH")
        self.assertEqual(view.consistency_warnings, report.consistency_warnings)
        warning = next(item for item in view.banners if item.code == "CROSS_SOURCE_MISMATCH")
        self.assertEqual(warning.severity, "warning")
        self.assertIn("jangan menganggap salah satunya pasti benar", warning.message)
        self.assertTrue(view.read_only)
        self.assertEqual(view.available_actions, ())

    def test_cross_source_unknown_is_not_presented_as_consistent(self):
        view = build_recovery_center_view(make_report(
            cross_source_status="UNKNOWN",
            consistency_warnings=("CROSS_SOURCE_COMPARISON_UNAVAILABLE",),
        ))
        warning = next(item for item in view.banners if item.code == "CROSS_SOURCE_UNKNOWN")
        self.assertEqual(warning.severity, "warning")
        self.assertIn("belum dapat dipastikan", warning.title.lower())
        self.assertEqual(view.cross_source_status, "UNKNOWN")
        self.assertEqual(view.available_actions, ())


    def test_quarantine_projection_collapses_duplicate_overlay_rows(self):
        resource = DiagnosticResource("github-repo-id:overlay-view", "main", "quarantined")
        view = build_recovery_center_view(make_report(
            cross_source_status="CONSISTENT",
            quarantined_resources=(resource, resource),
        ))
        self.assertEqual(len(view.quarantined_resources), 1)
        self.assertEqual(view.cross_source_status, "CONSISTENT")
        self.assertEqual(view.consistency_warnings, ())

    def test_conflicting_quarantine_projection_states_fail_closed(self):
        first = DiagnosticResource("github-repo-id:conflict-view", "main", "quarantined")
        second = DiagnosticResource("github-repo-id:conflict-view", "main", "reconciled")
        view = build_recovery_center_view(make_report(
            cross_source_status="CONSISTENT",
            quarantined_resources=(first, second),
        ))
        self.assertEqual(view.cross_source_status, "UNKNOWN")
        self.assertIn("COORDINATOR_RESOURCE_SNAPSHOT_INVALID", view.consistency_warnings)
        self.assertEqual(len(view.quarantined_resources), 1)
        self.assertTrue(any(b.code == "CROSS_SOURCE_UNKNOWN" for b in view.banners))
        self.assertEqual(view.available_actions, ())

    def test_unknown_owner_conflict_and_warning_survive_view_projection(self):
        resource = DiagnosticResource("github-repo-id:private-owner", "secret-branch", "quarantined")
        view = build_recovery_center_view(make_report(
            cross_source_status="UNKNOWN",
            consistency_warnings=(
                "COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
                "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
            ),
            quarantined_resources=(resource,),
        ))
        self.assertEqual(view.cross_source_status, "UNKNOWN")
        self.assertEqual(view.consistency_warnings, (
            "COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
            "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
        ))
        self.assertTrue(any(b.code == "CROSS_SOURCE_UNKNOWN" for b in view.banners))
        self.assertEqual(view.available_actions, ())

    def test_presentation_filters_untrusted_warning_identifiers_and_unknown_status(self):
        secret = "github-repo-id:do-not-display"
        view = build_recovery_center_view(make_report(
            cross_source_status=secret,
            consistency_warnings=(
                "COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
                f"INJECTED:{secret}:private-branch",
                "INJECTED:550e8400-e29b-41d4-a716-446655440000",
                "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
            ),
        ))
        self.assertEqual(view.cross_source_status, "UNKNOWN")
        self.assertEqual(view.consistency_warnings, (
            "COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
            "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
        ))
        self.assertNotIn(secret, repr(view.consistency_warnings))
        self.assertNotIn("private-branch", repr(view.consistency_warnings))
        self.assertTrue(any(b.code == "CROSS_SOURCE_UNKNOWN" for b in view.banners))


    def test_malformed_status_warning_collection_and_quarantine_rows_fail_closed(self):
        view = build_recovery_center_view(make_report(
            cross_source_status=["CONSISTENT"],
            consistency_warnings="INJECTED:private-identifier",
            quarantined_resources=(object(),),
        ))
        self.assertEqual(view.cross_source_status, "UNKNOWN")
        self.assertEqual(view.consistency_warnings, (
            "COORDINATOR_RESOURCE_SNAPSHOT_INVALID",
            "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
        ))
        self.assertEqual(view.quarantined_resources, ())
        self.assertTrue(any(b.code == "CROSS_SOURCE_UNKNOWN" for b in view.banners))


if __name__ == "__main__":
    unittest.main()
