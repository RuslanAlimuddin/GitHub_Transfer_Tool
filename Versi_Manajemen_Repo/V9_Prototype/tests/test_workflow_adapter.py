import unittest
from uuid import uuid4

from engine_v9.contracts import OperationStatus, RepositoryIdentity, SnapshotState
from engine_v9.transfer import SourceDeleteOutcome, TransferItem, TransferPlan
from engine_v9.workflow_adapter import MockTransferBackend, MockTransferWorkflowAdapter


class MockTransferWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.src = RepositoryIdentity("alice", "source", 11)
        self.dst = RepositoryIdentity("bob", "destination", 22)
        self.src_snap = SnapshotState(self.src, "main", "src-head-1", True)
        self.dst_snap = SnapshotState(self.dst, "main", "dst-head-1", True)
        self.items = (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),)
        self.plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, self.items, move=True)

    def backend(self, **kwargs):
        values = dict(
            source_snapshot=self.src_snap,
            destination_snapshot=self.dst_snap,
            source_path_shas={"docs/a.txt": "blob-A"},
            destination_path_shas={"archive/a.txt": None},
        )
        values.update(kwargs)
        return MockTransferBackend(**values)

    def execute(self, backend, plan=None, src_paths=None, dst_paths=None):
        return MockTransferWorkflowAdapter(backend).execute(
            plan or self.plan,
            self.src_snap,
            self.dst_snap,
            src_paths if src_paths is not None else {"docs/a.txt": "blob-A"},
            dst_paths if dst_paths is not None else {"archive/a.txt": None},
        )

    def test_move_order_and_latest_head_are_explicit(self):
        backend = self.backend()
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(
            [call[0] for call in backend.calls],
            ["copy", "verify_destination", "refresh_source", "delete_source"],
        )
        self.assertEqual(backend.calls[-1], ("delete_source", "src-head-1"))

    def test_delete_uses_refreshed_latest_source_head(self):
        backend = self.backend(refreshed_source_head_sha="src-head-latest")
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(backend.calls[-1], ("delete_source", "src-head-latest"))

    def test_destination_conflict_stops_before_copy(self):
        backend = self.backend()
        with self.assertRaisesRegex(ValueError, "sudah ada"):
            self.execute(backend, dst_paths={"archive/a.txt": "occupied"})
        self.assertEqual(backend.calls, [])

    def test_copy_not_confirmed_never_verifies_or_deletes(self):
        backend = self.backend(copy_commit_sha=None)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.FAILED)
        self.assertEqual([call[0] for call in backend.calls], ["copy"])

    def test_destination_content_mismatch_never_refreshes_or_deletes(self):
        backend = self.backend()
        backend.destination_path_shas["archive/a.txt"] = "wrong-blob"
        backend.copy_to_destination = lambda plan: (
            backend.calls.append(("copy",)) or "mock-commit"
        )
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(
            [call[0] for call in backend.calls], ["copy", "verify_destination"]
        )

    def test_source_change_after_copy_blocks_delete(self):
        backend = self.backend(
            mutate_source_on_refresh={"docs/a.txt": "blob-B"}
        )
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(
            [call[0] for call in backend.calls],
            ["copy", "verify_destination", "refresh_source"],
        )
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_delete_failure_is_partial_without_rollback_or_retry(self):
        backend = self.backend(delete_outcome=SourceDeleteOutcome.FAILED)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(
            [call[0] for call in backend.calls].count("delete_source"), 1
        )
        self.assertIn("archive/a.txt", backend.destination_path_shas)
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_delete_uncertain_is_not_retried(self):
        backend = self.backend(delete_outcome=SourceDeleteOutcome.UNCERTAIN)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(
            [call[0] for call in backend.calls].count("delete_source"), 1
        )

    def test_copy_only_never_refreshes_or_deletes_source(self):
        plan = TransferPlan(
            uuid4(), self.src_snap, self.dst_snap, self.items, move=False
        )
        backend = self.backend()
        result = self.execute(backend, plan=plan)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(
            [call[0] for call in backend.calls], ["copy", "verify_destination"]
        )
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_adapter_rejects_second_execution(self):
        backend = self.backend()
        adapter = MockTransferWorkflowAdapter(backend)
        args = (
            self.plan,
            self.src_snap,
            self.dst_snap,
            {"docs/a.txt": "blob-A"},
            {"archive/a.txt": None},
        )
        adapter.execute(*args)
        with self.assertRaisesRegex(RuntimeError, "satu workflow"):
            adapter.execute(*args)
        self.assertEqual(
            [call[0] for call in backend.calls].count("delete_source"), 1
        )


if __name__ == "__main__":
    unittest.main()
