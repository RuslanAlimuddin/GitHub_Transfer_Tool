"""Read-only Indonesian presentation contract for the future Recovery Center.

Pure view-model construction only: no Tkinter, callbacks, buttons, or engine actions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from typing import Tuple

from .recovery_diagnostics import (
    DiagnosticOperation,
    DiagnosticResource,
    RecoveryDiagnosticReport,
)


@dataclass(frozen=True)
class RecoveryCenterBanner:
    severity: str
    title: str
    message: str
    code: str


@dataclass(frozen=True)
class RecoveryCenterResource:
    repository_key: str
    branch_name: str
    state_label: str


@dataclass(frozen=True)
class RecoveryCenterOperation:
    operation_id: str
    state_label: str
    stage_label: str
    outcome_label: str
    outcome_warning: str
    resources: Tuple[RecoveryCenterResource, ...]
    action_label: str
    action_guidance: str


@dataclass(frozen=True)
class RecoveryCenterView:
    contract_version: int
    read_only: bool
    host_state_label: str
    banners: Tuple[RecoveryCenterBanner, ...]
    journal_status_label: str
    summary: str
    operations: Tuple[RecoveryCenterOperation, ...]
    quarantined_resources: Tuple[RecoveryCenterResource, ...]
    empty_state_message: str
    footer_guidance: str
    available_actions: Tuple[str, ...]
    # Report creation time; source reads are not a cross-source atomic snapshot.
    snapshot_at_utc: str = ""
    journal_snapshot_at_utc: str | None = None
    coordinator_snapshot_at_utc: str | None = None
    consistency_kind: str = "BEST_EFFORT_NON_ATOMIC"
    snapshot_skew_ms: float | None = None
    cross_source_status: str = "UNKNOWN"
    consistency_warnings: Tuple[str, ...] = ()


_HOST_LABELS = {
    "new": "Belum dijalankan",
    "starting": "Sedang memulai",
    "ready": "Siap",
    "stopping": "Sedang berhenti",
    "stopped": "Sudah berhenti",
    "failed": "Gagal memulai atau menjalankan",
}
_STATE_LABELS = {
    "PENDING": "Menunggu",
    "LEASED": "Resource sedang dikunci",
    "MUTATION_STARTED": "Perubahan mungkin sudah dimulai",
    "PARTIAL": "Selesai sebagian",
    "UNCERTAIN": "Hasil belum pasti",
    "QUARANTINED": "Dikarantina",
    "SUCCEEDED": "Berhasil",
    "FAILED": "Gagal",
    "CANCELLED": "Dibatalkan",
    "RECONCILED": "Sudah direkonsiliasi",
    "UNKNOWN": "Status tidak dikenali",
}
_STAGE_LABELS = {
    "lease": "Penguncian resource",
    "preflight": "Pemeriksaan awal",
    "copy": "Penyalinan",
    "destination_verification": "Verifikasi tujuan",
    "source_refresh": "Pemeriksaan ulang sumber",
    "delete": "Penghapusan sumber",
    "shutdown": "Penutupan aplikasi",
    "unknown": "Tahap tidak diketahui",
}
_RESOURCE_LABELS = {
    "locked": "Terkunci",
    "quarantined": "Dikarantina",
    "reconciled": "Sudah direkonsiliasi",
}
_ACTION_TEXT = {
    "STOP_MUTATIONS_AND_INSPECT_RECOVERY": (
        "Hentikan perubahan",
        "Jangan mulai transfer atau perubahan baru. Periksa setiap operasi recovery secara manual."
    ),
    "KEEP_MUTATIONS_DISABLED_AND_REPAIR_JOURNAL": (
        "Journal perlu diperiksa",
        "Jangan aktifkan perubahan. Minta pemeriksaan journal dan pemulihan database melalui prosedur terpisah."
    ),
    "MANUAL_RECONCILIATION_REQUIRED": (
        "Perlu pemeriksaan manual",
        "Bandingkan keadaan sumber dan tujuan secara manual sebelum memutuskan langkah berikutnya."
    ),
    "REVIEW_BEFORE_RESUMING": (
        "Tinjau sebelum melanjutkan",
        "Pastikan status operasi dan resource sudah dipahami sebelum pekerjaan baru dipertimbangkan."
    ),
    "APPLICATION_NOT_READY": (
        "Aplikasi belum siap",
        "Tunggu sampai proses startup atau shutdown selesai dan status aplikasi diperiksa kembali."
    ),
    "NO_RECOVERY_ACTION_REQUIRED": (
        "Tidak ada tindakan recovery",
        "Tidak ditemukan operasi recovery yang memerlukan penanganan."
    ),
}

_ALLOWED_CROSS_SOURCE_STATUSES = frozenset({"CONSISTENT", "MISMATCH", "UNKNOWN"})
_ALLOWED_CONSISTENCY_WARNINGS = frozenset({
    "COORDINATOR_SNAPSHOT_UNAVAILABLE",
    "JOURNAL_SNAPSHOT_UNAVAILABLE",
    "COORDINATOR_RESOURCE_SNAPSHOT_INVALID",
    "COORDINATOR_PAIR_SNAPSHOT_INVALID",
    "JOURNAL_SNAPSHOT_INVALID",
    "COORDINATOR_ACTIVE_QUARANTINE_OWNER_CONFLICT",
    "UNRESOLVED_OPERATION_HAS_RECONCILED_RESOURCE",
    "COORDINATOR_RESOURCE_RETAINED_FOR_TERMINAL_OPERATION",
    "COORDINATOR_OPERATION_NOT_FOUND_IN_JOURNAL",
    "TERMINAL_OPERATION_SNAPSHOT_INVALID",
    "CROSS_SOURCE_COMPARISON_UNAVAILABLE",
    "JOURNAL_RESOURCE_NOT_ACTIVE_OR_QUARANTINED",
    "COORDINATOR_QUARANTINE_WITHOUT_UNRESOLVED_JOURNAL_PAIR",
})

_OUTCOME_TEXT = {
    "not_started": ("Belum dimulai", ""),
    "known": ("Hasil tercatat", "Periksa status operasi sebelum mengambil keputusan lanjutan."),
    "unknown": (
        "Hasil di GitHub belum diketahui",
        "JANGAN ulangi operasi secara otomatis. Periksa sumber dan tujuan secara manual terlebih dahulu."
    ),
}


def _resource_view(resource: DiagnosticResource) -> RecoveryCenterResource:
    return RecoveryCenterResource(
        repository_key=resource.repository_key,
        branch_name=resource.branch_name,
        state_label=_RESOURCE_LABELS.get(resource.state, "Status resource tidak dikenali"),
    )


def _operation_view(operation: DiagnosticOperation) -> RecoveryCenterOperation:
    outcome_label, outcome_warning = _OUTCOME_TEXT.get(
        operation.remote_outcome,
        ("Hasil remote tidak dikenali", "Jangan ulangi operasi secara otomatis; lakukan pemeriksaan manual."),
    )
    action_label, action_guidance = _ACTION_TEXT.get(
        operation.next_action,
        ("Tindakan belum dipetakan", "Jangan melakukan perubahan otomatis. Minta pemeriksaan manual."),
    )
    return RecoveryCenterOperation(
        operation_id=operation.operation_id,
        state_label=_STATE_LABELS.get(operation.state, "Status tidak dikenali"),
        stage_label=_STAGE_LABELS.get(operation.last_stage, "Tahap tidak diketahui"),
        outcome_label=outcome_label,
        outcome_warning=outcome_warning,
        resources=tuple(_resource_view(item) for item in operation.resources),
        action_label=action_label,
        action_guidance=action_guidance,
    )


MAX_SERIALIZED_RECOVERY_VIEW_BYTES = 1_500_000


def build_recovery_center_view(report: RecoveryDiagnosticReport) -> RecoveryCenterView:
    """Map a diagnostics report into safe, Indonesian, display-ready text."""
    if not isinstance(report, RecoveryDiagnosticReport):
        raise TypeError("report harus RecoveryDiagnosticReport.")

    banners = []
    if report.safe_mode:
        banners.append(RecoveryCenterBanner(
            "critical", "SAFE_MODE aktif",
            "Aplikasi sedang memblokir pekerjaan baru demi keselamatan data. Jangan mencoba melewati pengamanan ini.",
            "SAFE_MODE_ACTIVE",
        ))
    if not report.journal_available:
        banners.append(RecoveryCenterBanner(
            "critical", "Catatan recovery tidak dapat dibaca",
            "Status operasi belum dapat dipastikan karena journal tidak tersedia atau rusak. Jangan aktifkan perubahan.",
            report.journal_error_code,
        ))

    if report.journal_available:
        journal_label = "Tersedia dan dapat dibaca"
    elif report.journal_error_code == "JOURNAL_NOT_ATTACHED":
        journal_label = "Belum terhubung"
    else:
        journal_label = "Tidak tersedia atau gagal dibaca"

    action_label, action_guidance = _ACTION_TEXT.get(
        report.next_action,
        ("Perlu pemeriksaan", "Jangan melakukan perubahan otomatis. Minta pemeriksaan manual."),
    )
    operations = tuple(_operation_view(item) for item in report.unresolved_operations)
    # Defend the presentation boundary even if a malformed report bypasses diagnostics.
    quarantine_by_identity = {}
    quarantine_projection_conflict = False
    for item in report.quarantined_resources:
        if (not isinstance(item, DiagnosticResource)
                or not isinstance(item.repository_key, str)
                or not isinstance(item.branch_name, str)
                or not isinstance(item.state, str)):
            quarantine_projection_conflict = True
            continue
        identity = (item.repository_key, item.branch_name)
        previous = quarantine_by_identity.get(identity)
        if previous is not None and previous.state != item.state:
            quarantine_projection_conflict = True
        elif previous is None:
            quarantine_by_identity[identity] = item
    quarantined = tuple(
        _resource_view(item) for item in sorted(
            quarantine_by_identity.values(),
            key=lambda value: (value.repository_key, value.branch_name, value.state),
        )
    )
    valid_cross_source_status = (
        isinstance(report.cross_source_status, str)
        and report.cross_source_status in _ALLOWED_CROSS_SOURCE_STATUSES
    )
    cross_source_status = (
        report.cross_source_status if valid_cross_source_status else "UNKNOWN"
    )
    if quarantine_projection_conflict:
        cross_source_status = "UNKNOWN"
    raw_warnings = report.consistency_warnings
    warnings_collection_valid = isinstance(raw_warnings, (list, tuple))
    consistency_warnings = tuple(dict.fromkeys(
        code for code in raw_warnings if isinstance(code, str)
        and code in _ALLOWED_CONSISTENCY_WARNINGS
    )) if warnings_collection_valid else ()
    if quarantine_projection_conflict and "COORDINATOR_RESOURCE_SNAPSHOT_INVALID" not in consistency_warnings:
        consistency_warnings += ("COORDINATOR_RESOURCE_SNAPSHOT_INVALID",)
    if (not valid_cross_source_status or not warnings_collection_valid) and "CROSS_SOURCE_COMPARISON_UNAVAILABLE" not in consistency_warnings:
        consistency_warnings += ("CROSS_SOURCE_COMPARISON_UNAVAILABLE",)

    if cross_source_status == "MISMATCH":
        banners.append(RecoveryCenterBanner(
            "warning", "Status journal dan coordinator berbeda",
            "Pasangan operasi/resource tidak cocok pada dua snapshot. Kedua sumber bersifat non-atomik; jangan menganggap salah satunya pasti benar. Periksa secara manual dan jangan melakukan perubahan otomatis.",
            "CROSS_SOURCE_MISMATCH",
        ))
    elif cross_source_status != "CONSISTENT":
        banners.append(RecoveryCenterBanner(
            "warning", "Konsistensi lintas sumber belum dapat dipastikan",
            "Satu atau lebih sumber tidak tersedia atau tidak valid. Tidak ada kesimpulan bahwa status operasi dan resource cocok. Pertahankan mutasi dalam keadaan nonaktif.",
            "CROSS_SOURCE_UNKNOWN",
        ))

    if report.safe_mode:
        footer = "Pengamanan aktif: pekerjaan baru harus tetap dihentikan sampai penyebab dan status recovery diperiksa."
    elif not report.journal_available:
        footer = "Jangan melanjutkan operasi ketika catatan recovery tidak dapat dipercaya."
    else:
        footer = action_guidance

    if not report.journal_available:
        # An unavailable journal is not an empty journal. Never imply that
        # unresolved work is absent when the source of truth could not be read.
        empty = ""
        summary = "Daftar operasi belum dapat dipastikan karena journal tidak tersedia."
    elif operations:
        empty = ""
        summary = f"{len(operations)} operasi memerlukan peninjauan."
    else:
        empty = "Tidak ada operasi recovery yang belum selesai dalam journal yang terbaca."
        summary = "Tidak ada operasi recovery yang tercatat belum selesai."

    view = RecoveryCenterView(
        contract_version=1,
        snapshot_at_utc=report.snapshot_at_utc,
        journal_snapshot_at_utc=report.journal_snapshot_at_utc,
        coordinator_snapshot_at_utc=report.coordinator_snapshot_at_utc,
        consistency_kind=report.consistency_kind,
        snapshot_skew_ms=report.snapshot_skew_ms,
        cross_source_status=cross_source_status,
        consistency_warnings=consistency_warnings,
        read_only=True,
        host_state_label=_HOST_LABELS.get(report.host_state, "Status aplikasi tidak dikenali"),
        banners=tuple(banners),
        journal_status_label=journal_label,
        summary=summary,
        operations=operations,
        quarantined_resources=quarantined,
        empty_state_message=empty,
        footer_guidance=footer,
        available_actions=(),
    )
    encoded = json.dumps(asdict(view), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_SERIALIZED_RECOVERY_VIEW_BYTES:
        raise ValueError("Recovery Center view exceeds its serialized safety budget.")
    return view
