"""Kontrak transport dan simulator deterministik; tidak memiliki implementasi HTTP."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol
from .policies import RetryDecision, retry_decision

class Transport(Protocol):
    def request(self, method: str, path: str) -> tuple[int, str]: ...

@dataclass(frozen=True)
class RequestOutcome:
    status: str
    attempts: int
    http_status: int | None = None
    body: str = ""
    detail: str = ""

class ScriptedMockTransport:
    """Transport uji: setiap respons diambil berurutan dari skrip yang diberikan."""
    def __init__(self, responses: list[tuple[int, str] | Exception]):
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str) -> tuple[int, str]:
        self.calls.append((method.upper(), path))
        if not self._responses:
            raise RuntimeError("Mock transport kehabisan respons.")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

def execute_with_safe_retry(transport: Transport, method: str, path: str,
                            max_read_retries: int = 2) -> RequestOutcome:
    """GET/HEAD boleh retry terbatas; mutasi yang timeout menjadi uncertain."""
    attempts = 0
    while True:
        attempts += 1
        try:
            code, body = transport.request(method, path)
            if 200 <= code < 300:
                return RequestOutcome("success", attempts, code, body)
            decision = retry_decision(method, status_code=code, attempt=attempts,
                                      max_read_retries=max_read_retries)
            if decision == RetryDecision.RETRY:
                continue
            if decision == RetryDecision.RECONCILE_FIRST:
                return RequestOutcome("uncertain", attempts, code, body,
                                      "Respons mutasi perlu direkonsiliasi sebelum tindakan ulang.")
            return RequestOutcome("failed", attempts, code, body)
        except Exception as exc:
            decision = retry_decision(method, network_error=True, attempt=attempts,
                                      max_read_retries=max_read_retries)
            if decision == RetryDecision.RETRY:
                continue
            if decision == RetryDecision.RECONCILE_FIRST:
                return RequestOutcome("uncertain", attempts, None, "",
                                      f"Transport error setelah request: {type(exc).__name__}")
            return RequestOutcome("failed", attempts, None, "",
                                  f"Transport error: {type(exc).__name__}")
