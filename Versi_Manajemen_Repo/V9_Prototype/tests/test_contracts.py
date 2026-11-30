import unittest
from uuid import uuid4
from engine_v9 import (ContractError, MutationPlan, PathPrecondition, RepositoryIdentity,
    SnapshotState, validate_mutation_plan, ProtectionService, RetryDecision, retry_decision)

class MutationPreconditionTests(unittest.TestCase):
    def setUp(self):
        self.repo = RepositoryIdentity("alice", "project", 101)
        self.snapshot = SnapshotState(self.repo, "main", "head-1", True)

    def plan(self, paths=(), complete=False, head="head-1"):
        return MutationPlan(uuid4(), "upload", self.repo, "main", head, paths, complete)

    def test_valid_plan_passes(self):
        validate_mutation_plan(self.plan((PathPrecondition("new.txt", "absent"),)), self.snapshot, {"new.txt": None})

    def test_stale_head_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "Snapshot basi"):
            validate_mutation_plan(self.plan(head="old-head"), self.snapshot, {})

    def test_path_sha_change_is_rejected(self):
        p = self.plan((PathPrecondition("doc.txt", "present", "sha-old"),))
        with self.assertRaisesRegex(ContractError, "Path berubah"):
            validate_mutation_plan(p, self.snapshot, {"doc.txt": "sha-new"})

    def test_destination_collision_is_rejected(self):
        p = self.plan((PathPrecondition("new.txt", "absent"),))
        with self.assertRaisesRegex(ContractError, "sudah ada"):
            validate_mutation_plan(p, self.snapshot, {"new.txt": "existing-sha"})

    def test_truncated_tree_blocks_complete_tree_operation(self):
        p = self.plan(complete=True)
        truncated = SnapshotState(self.repo, "main", "head-1", False)
        with self.assertRaisesRegex(ContractError, "tree repository tidak lengkap"):
            validate_mutation_plan(p, truncated, {})

    def test_unverified_path_is_rejected(self):
        p = self.plan((PathPrecondition("new.txt", "absent"),))
        with self.assertRaisesRegex(ContractError, "belum diverifikasi"):
            validate_mutation_plan(p, self.snapshot, {})

    def test_same_repo_name_different_owner_not_same_protection_identity(self):
        other = RepositoryIdentity("bob", "project", 202)
        guard = ProtectionService((self.repo,))
        self.assertTrue(guard.is_protected(self.repo))
        self.assertFalse(guard.is_protected(other))

    def test_protection_blocks_content_but_admin_actions_are_separate(self):
        guard = ProtectionService((self.repo,))
        with self.assertRaises(ContractError):
            guard.assert_allowed(self.repo, "delete_file")
        guard.assert_allowed(self.repo, "delete_repository")

class RetryPolicyTests(unittest.TestCase):
    def test_get_network_error_can_retry(self):
        self.assertEqual(retry_decision("GET", network_error=True), RetryDecision.RETRY)

    def test_post_network_error_requires_reconciliation(self):
        self.assertEqual(retry_decision("POST", network_error=True), RetryDecision.RECONCILE_FIRST)

    def test_post_is_not_retried_blindly(self):
        self.assertNotEqual(retry_decision("POST", status_code=503), RetryDecision.RETRY)

    def test_mutating_put_requires_reconciliation_after_network_error(self):
        self.assertEqual(retry_decision("PUT", network_error=True), RetryDecision.RECONCILE_FIRST)

    def test_unknown_method_is_not_retried(self):
        self.assertEqual(retry_decision("OPTIONS", network_error=True), RetryDecision.DO_NOT_RETRY)

if __name__ == "__main__":
    unittest.main()
