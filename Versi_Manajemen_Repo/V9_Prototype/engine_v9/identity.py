"""Canonical repository identity alias resolver for V9's in-memory lock keys."""
from __future__ import annotations
from threading import RLock
from .contracts import ContractError, RepositoryIdentity


class RepositoryIdentityConflict(ContractError):
    """Two supplied aliases contradict an already observed repository identity."""


class CanonicalRepositoryIdentityResolver:
    """Unify repository-ID and owner/name aliases within one coordinator lifetime.

    The first observed alias becomes the stable key. Later aliases may attach to it,
    including a renamed owner/name when the repository ID is unchanged. An owner/name
    already attached to another ID is rejected rather than silently rebound.
    """
    def __init__(self):
        self._lock = RLock()
        self._by_id: dict[int, str] = {}
        self._by_name: dict[str, str] = {}

    @staticmethod
    def _name_alias(repository: RepositoryIdentity) -> str:
        return repository.full_name.casefold()

    def resolve(self, repository: RepositoryIdentity) -> str:
        if not isinstance(repository, RepositoryIdentity):
            raise ContractError("repository harus berupa RepositoryIdentity.")
        name_alias = self._name_alias(repository)
        with self._lock:
            name_key = self._by_name.get(name_alias)
            id_key = (self._by_id.get(repository.repository_id)
                      if repository.repository_id is not None else None)
            if name_key is not None and id_key is not None and name_key != id_key:
                raise RepositoryIdentityConflict(
                    "Owner/repository dan repository_id menunjuk ke identitas berbeda."
                )
            if name_key is not None and repository.repository_id is not None and id_key is None:
                known_ids = {repo_id for repo_id, key in self._by_id.items() if key == name_key}
                if known_ids and repository.repository_id not in known_ids:
                    raise RepositoryIdentityConflict(
                        "Owner/repository sudah terikat ke repository_id yang berbeda."
                    )
            canonical = id_key or name_key
            if canonical is None:
                canonical = (f"id:{repository.repository_id}"
                             if repository.repository_id is not None
                             else f"name:{name_alias}")
            if repository.repository_id is not None:
                existing = self._by_id.get(repository.repository_id)
                if existing is not None and existing != canonical:
                    raise RepositoryIdentityConflict("repository_id sudah terikat ke alias lain.")
                self._by_id[repository.repository_id] = canonical
            existing_name = self._by_name.get(name_alias)
            if existing_name is not None and existing_name != canonical:
                raise RepositoryIdentityConflict("Owner/repository sudah terikat ke repository lain.")
            self._by_name[name_alias] = canonical
            return canonical

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return {
                "repository_ids": dict(self._by_id),
                "owner_repository_aliases": dict(self._by_name),
            }
