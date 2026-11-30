import unittest
from uuid import uuid4
from engine_v9.contracts import ContractError, RepositoryIdentity, SnapshotState, OperationStatus
from engine_v9.transfer import (
    TransferItem, TransferPlan, SourceDeleteOutcome, validate_transfer_plan,
    verify_destination_and_source_before_delete, finish_transfer,
)

class TransferContractTests(unittest.TestCase):
    def setUp(self):
        self.src = RepositoryIdentity("alice", "source", 11)
        self.dst = RepositoryIdentity("bob", "destination", 22)
        self.src_snap = SnapshotState(self.src, "main", "src-head-1", True)
        self.dst_snap = SnapshotState(self.dst, "main", "dst-head-1", True)
        self.items = (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),)
        self.plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, self.items, move=True)

    def validate(self, src=None, dst=None, src_paths=None, dst_paths=None, plan=None):
        validate_transfer_plan(
            plan or self.plan, src or self.src_snap, dst or self.dst_snap,
            src_paths if src_paths is not None else {"docs/a.txt": "blob-A"},
            dst_paths if dst_paths is not None else {"archive/a.txt": None},
        )

    def test_valid_two_repository_move_preconditions(self):
        self.validate()

    def test_stale_source_snapshot_blocks_transfer(self):
        stale = SnapshotState(self.src, "main", "src-head-2", True)
        with self.assertRaisesRegex(ContractError, "sumber basi"):
            self.validate(src=stale)

    def test_destination_conflict_blocks_transfer(self):
        with self.assertRaisesRegex(ContractError, "sudah ada"):
            self.validate(dst_paths={"archive/a.txt": "existing-blob"})

    def test_changed_source_sha_blocks_transfer(self):
        with self.assertRaisesRegex(ContractError, "SHA sumber berubah"):
            self.validate(src_paths={"docs/a.txt": "blob-B"})

    def test_truncated_tree_blocks_folder_transfer(self):
        plan = TransferPlan(uuid4(), self.src_snap,
                            SnapshotState(self.dst, "main", "dst-head-1", False),
                            self.items, move=True, requires_complete_tree=True)
        with self.assertRaisesRegex(ContractError, "tree"):
            self.validate(dst=plan.destination_snapshot, plan=plan)

    def test_move_delete_requires_verified_destination_and_unchanged_source(self):
        newer = SnapshotState(self.src, "main", "src-head-2", True)
        latest = verify_destination_and_source_before_delete(
            self.plan, "dest-commit-1", {"archive/a.txt": "blob-A"},
            newer, {"docs/a.txt": "blob-A"})
        self.assertEqual(latest, "src-head-2")

    def test_changed_source_after_copy_is_not_deleted(self):
        newer = SnapshotState(self.src, "main", "src-head-2", True)
        with self.assertRaisesRegex(ContractError, "Sumber berubah"):
            verify_destination_and_source_before_delete(
                self.plan, "dest-commit-1", {"archive/a.txt": "blob-A"},
                newer, {"docs/a.txt": "blob-B"})

    def test_copy_succeeds_but_source_delete_fails_is_partial(self):
        newer = SnapshotState(self.src, "main", "src-head-2", True)
        result = finish_transfer(
            self.plan, "dest-commit-1", {"archive/a.txt": "blob-A"},
            newer, {"docs/a.txt": "blob-A"}, SourceDeleteOutcome.FAILED)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertIn("jangan", result.recovery_guidance.lower())

    def test_source_delete_timeout_is_uncertain(self):
        newer = SnapshotState(self.src, "main", "src-head-2", True)
        result = finish_transfer(
            self.plan, "dest-commit-1", {"archive/a.txt": "blob-A"},
            newer, {"docs/a.txt": "blob-A"}, SourceDeleteOutcome.UNCERTAIN)
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)

    def test_copy_verification_failure_keeps_source(self):
        result = finish_transfer(
            self.plan, "dest-commit-1", {"archive/a.txt": "wrong-blob"},
            self.src_snap, {"docs/a.txt": "blob-A"}, SourceDeleteOutcome.SUCCESS)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertIn("jangan hapus", result.remaining_steps[0])


    def test_transfer_plan_rejects_case_insensitive_destination_collision(self):
        items = (
            TransferItem("src/a.txt", "Docs/Readme.txt", "blob-A"),
            TransferItem("src/b.txt", "docs/README.TXT", "blob-B"),
        )
        with self.assertRaisesRegex(ContractError, "bertabrakan"):
            TransferPlan(uuid4(), self.src_snap, self.dst_snap, items)

    def test_transfer_plan_rejects_file_folder_prefix_collision(self):
        items = (
            TransferItem("src/a.txt", "archive", "blob-A"),
            TransferItem("src/b.txt", "archive/item.txt", "blob-B"),
        )
        with self.assertRaisesRegex(ContractError, "file dan folder"):
            TransferPlan(uuid4(), self.src_snap, self.dst_snap, items)
    def test_same_repository_transfer_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "berbeda"):
            TransferPlan(uuid4(), self.src_snap, self.src_snap, self.items)

    def test_unknown_delete_outcome_is_uncertain(self):
        newer = SnapshotState(self.src, "main", "src-head-2", True)
        result = finish_transfer(self.plan, "dest-commit-1", {"archive/a.txt": "blob-A"},
                                 newer, {"docs/a.txt": "blob-A"}, "unexpected")
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)

    def test_copy_only_does_not_need_source_delete(self):
        copy_plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, self.items, move=False)
        result = finish_transfer(copy_plan, "dest-commit-1", {"archive/a.txt": "blob-A"})
        self.assertEqual(result.status, OperationStatus.SUCCESS)

if __name__ == "__main__":
    unittest.main()
