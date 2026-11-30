import unittest

from engine_v9.contracts import RepositoryIdentity
from engine_v9.identity import (
    CanonicalRepositoryIdentityResolver,
    RepositoryIdentityConflict,
)
from engine_v9.concurrency import BranchResource


class CanonicalRepositoryIdentityTests(unittest.TestCase):
    def setUp(self):
        self.resolver = CanonicalRepositoryIdentityResolver()

    def test_id_and_name_aliases_resolve_to_same_key(self):
        by_id = RepositoryIdentity("Alice", "RepoA", 101)
        by_name = RepositoryIdentity("alice", "repoa")
        self.assertEqual(self.resolver.resolve(by_id), self.resolver.resolve(by_name))

    def test_name_first_then_id_keeps_existing_lock_key_stable(self):
        name_only = RepositoryIdentity("Alice", "RepoA")
        id_known = RepositoryIdentity("Alice", "RepoA", 101)
        first = self.resolver.resolve(name_only)
        second = self.resolver.resolve(id_known)
        self.assertEqual(first, second)
        self.assertEqual(self.resolver.resolve(name_only), first)

    def test_repository_rename_with_same_id_adds_alias(self):
        old = RepositoryIdentity("OldOwner", "OldName", 101)
        renamed = RepositoryIdentity("NewOwner", "NewName", 101)
        self.assertEqual(self.resolver.resolve(old), self.resolver.resolve(renamed))

    def test_same_name_with_different_ids_is_rejected(self):
        self.resolver.resolve(RepositoryIdentity("Alice", "RepoA", 101))
        with self.assertRaises(RepositoryIdentityConflict):
            self.resolver.resolve(RepositoryIdentity("alice", "repoa", 202))

    def test_id_and_name_crossed_alias_conflict_is_rejected(self):
        self.resolver.resolve(RepositoryIdentity("Alice", "RepoA", 101))
        self.resolver.resolve(RepositoryIdentity("Bob", "RepoB", 202))
        with self.assertRaises(RepositoryIdentityConflict):
            self.resolver.resolve(RepositoryIdentity("Alice", "RepoA", 202))

    def test_branch_resource_requires_canonical_resolver(self):
        with self.assertRaises(Exception):
            BranchResource.from_identity(RepositoryIdentity("Alice", "RepoA", 101), "main")
        resource = BranchResource.from_identity(
            RepositoryIdentity("Alice", "RepoA", 101), "main", self.resolver)
        self.assertEqual(resource.repository_key, self.resolver.resolve(
            RepositoryIdentity("Alice", "RepoA", 101)))


if __name__ == "__main__":
    unittest.main()
