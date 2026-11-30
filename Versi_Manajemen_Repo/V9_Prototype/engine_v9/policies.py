"""Kebijakan keselamatan murni tanpa koneksi jaringan."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from .contracts import ContractError, RepositoryIdentity

class RetryDecision(str, Enum):
    RETRY = "retry"
    DO_NOT_RETRY = "do_not_retry"
    RECONCILE_FIRST = "reconcile_first"

def retry_decision(method: str, *, status_code: int | None = None,
                   network_error: bool = False, attempt: int = 1,
                   max_read_retries: int = 2) -> RetryDecision:
    """POST mutasi tidak pernah diulang buta; mutasi lain perlu rekonsiliasi."""
    verb = method.upper()
    if verb in {"GET", "HEAD"}:
        transient = network_error or (status_code is not None and status_code >= 500)
        return RetryDecision.RETRY if transient and attempt <= max_read_retries else RetryDecision.DO_NOT_RETRY
    if verb in {"POST", "PUT", "PATCH", "DELETE"}:
        return RetryDecision.RECONCILE_FIRST if network_error or (status_code or 0) >= 500 else RetryDecision.DO_NOT_RETRY
    return RetryDecision.DO_NOT_RETRY

@dataclass
class ProtectionService:
    _protected_keys: set[str]

    def __init__(self, protected: tuple[RepositoryIdentity, ...] = ()) -> None:
        self._protected_keys = {repo.protection_key for repo in protected}

    def is_protected(self, repository: RepositoryIdentity) -> bool:
        return repository.protection_key in self._protected_keys

    def set_protection(self, repository: RepositoryIdentity, enabled: bool) -> None:
        if enabled:
            self._protected_keys.add(repository.protection_key)
        else:
            self._protected_keys.discard(repository.protection_key)

    def assert_allowed(self, repository: RepositoryIdentity, action: str) -> None:
        admin_actions = {"rename_repository", "delete_repository"}
        if self.is_protected(repository) and action not in admin_actions:
            raise ContractError(f"Repository {repository.full_name} dilindungi; aksi ditolak: {action}")
