"""Controller callback that commits Recovery Center views transactionally."""
from __future__ import annotations

from dataclasses import replace

from .recovery_center_presentation import RecoveryCenterBanner, RecoveryCenterView
from .recovery_center_render_adapter import RecoveryCenterRenderAdapter, RecoveryCenterRenderStatus
from .recovery_diagnostics_service import RecoveryDiagnosticsResult


class RecoveryCenterRenderConsumerError(RuntimeError):
    """A view was not committed; the controller must not mark it current."""


class RecoveryCenterRenderConsumer:
    """Callable controller boundary; only COMMITTED counts as acceptance."""

    def __init__(self, adapter: RecoveryCenterRenderAdapter):
        if not isinstance(adapter, RecoveryCenterRenderAdapter):
            raise TypeError("adapter harus RecoveryCenterRenderAdapter.")
        self._adapter = adapter

    def __call__(self, result: RecoveryDiagnosticsResult) -> None:
        if not isinstance(result, RecoveryDiagnosticsResult):
            raise RecoveryCenterRenderConsumerError("DIAGNOSTICS_RESULT_INVALID")
        if result.status == "error":
            if result.view is not None or result.error_code not in {
                "DIAGNOSTICS_REFRESH_FAILED", "DIAGNOSTICS_RESULT_INVALID"
            }:
                raise RecoveryCenterRenderConsumerError("DIAGNOSTICS_RESULT_INVALID")
            return
        if result.status not in {"ok", "stale"} or not isinstance(result.view, RecoveryCenterView):
            raise RecoveryCenterRenderConsumerError("DIAGNOSTICS_RESULT_INVALID")

        view = result.view
        if result.status == "stale":
            banner = RecoveryCenterBanner(
                severity="warning", title="Data tidak terbaru",
                message="Pembaruan gagal; tampilan ini adalah snapshot terakhir yang berhasil dimuat.",
                code="RECOVERY_CENTER_SNAPSHOT_STALE",
            )
            view = replace(
                view,
                banners=tuple(x for x in view.banners if x.code != banner.code) + (banner,),
            )

        rendered = self._adapter.present(view)
        if rendered.status is not RecoveryCenterRenderStatus.COMMITTED:
            raise RecoveryCenterRenderConsumerError(rendered.error_code)
