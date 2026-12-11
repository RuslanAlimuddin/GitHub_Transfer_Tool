"""Kandidat kontrak event journal v5 yang immutable dan replay murni.

Modul ini sengaja terpisah dari SQLiteRecoveryJournal v3. Ia tidak membaca,
menulis, memigrasikan, atau memperbaiki database maupun memanggil transport.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
import unicodedata
from typing import Any, Iterable
from types import MappingProxyType

ENVELOPE_VERSION = 5
OPERATION_STATES = frozenset({
    "PENDING", "LEASED", "MUTATION_STARTED", "SUCCEEDED", "FAILED",
    "CANCELLED", "PARTIAL", "UNCERTAIN", "QUARANTINED", "RECONCILED",
})
REMOTE_OUTCOMES = frozenset({"not_started", "unknown", "known"})
RESOURCE_STATES = frozenset({"locked", "quarantined", "reconciled"})
EVENT_TYPES = frozenset({
    "operation_created", "lease_acquired", "mutation_boundary",
    "terminal_result", "workflow_exception",
})
TERMINAL_STATES = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "PARTIAL", "RECONCILED"})
# SUCCESS dipertahankan sebagai alias historis; selain alias ini status harus sama
# persis dengan state snapshot agar metadata tidak dapat menyampaikan hasil berbeda.
TERMINAL_STATUS_TO_STATE = {
    "SUCCESS": "SUCCEEDED",
    "SUCCEEDED": "SUCCEEDED",
    "FAILED": "FAILED",
    "CANCELLED": "CANCELLED",
    "PARTIAL": "PARTIAL",
    "UNCERTAIN": "UNCERTAIN",
    "QUARANTINED": "QUARANTINED",
    "RECONCILED": "RECONCILED",
}

# Metadata v5 bersifat flat dan event-specific. Batas dihitung atas UTF-8
# canonical JSON bytes, bukan jumlah karakter Python.
MAX_METADATA_CANONICAL_BYTES = 4096
# Batas envelope v5 untuk mencegah payload tak terbatas sebelum replay.
MAX_ENVELOPE_CANONICAL_BYTES = 65536
MAX_JSON_NESTING_DEPTH = 16
MAX_RESOURCES_PER_OPERATION = 32
MAX_REPLAY_EVENTS = 4096
MAX_SEQUENCE_NO = MAX_REPLAY_EVENTS
MAX_REPLAY_CANONICAL_BYTES = 16 * 1024 * 1024
MAX_OPERATION_ID_CHARS = 256
MAX_IDEMPOTENCY_KEY_CHARS = 256
MAX_STAGE_CHARS = 128
MAX_REPOSITORY_KEY_CHARS = 256
MAX_BRANCH_NAME_CHARS = 256
MAX_LAST_STAGE_CHARS = 128
EVENT_METADATA_SCHEMA = MappingProxyType({
    "operation_created": MappingProxyType({}),
    "lease_acquired": MappingProxyType({"lease_id": 256}),
    "mutation_boundary": MappingProxyType({"lease_id": 256, "stage": 128}),
    "terminal_result": MappingProxyType({"status": 32, "summary": 4096}),
    "workflow_exception": MappingProxyType({"exception_type": 256, "phase": 32}),
})

ALLOWED_TRANSITIONS = {
    "PENDING": frozenset({"LEASED", "FAILED", "CANCELLED"}),
    "LEASED": frozenset({"MUTATION_STARTED", "FAILED", "CANCELLED"}),
    "MUTATION_STARTED": frozenset({"MUTATION_STARTED", "SUCCEEDED", "FAILED", "CANCELLED", "PARTIAL", "UNCERTAIN", "QUARANTINED"}),
    "UNCERTAIN": frozenset({"RECONCILED"}),
    "QUARANTINED": frozenset({"RECONCILED"}),
}


class EventContractError(ValueError):
    """Envelope or replay violates the v5 contract."""


def _validate_text(value: Any, field: str, limit: int, *, allow_empty: bool = False) -> None:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise EventContractError(f"{field} harus berupa teks {'(boleh kosong)' if allow_empty else 'nonkosong'}.")
    if len(value) > limit:
        raise EventContractError(f"{field} melampaui batas {limit} karakter.")
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise EventContractError(f"{field} tidak boleh mengandung karakter kontrol Unicode.")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise EventContractError(f"{field} bukan teks UTF-8 valid.") from exc


def _canonical_timestamp(value: str) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    # datetime.isoformat menghasilkan padding tahun 4 digit secara konsisten lintas OS;
    # strftime("%Y") tidak selalu zero-pad tahun < 1000 pada semua platform.
    return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z") == value


def _json_safe(value: Any) -> None:
    if isinstance(value, str):
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise EventContractError("String JSON mengandung surrogate yang bukan UTF-8 valid.") from exc
        return
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise EventContractError("NaN/Infinity tidak diizinkan dalam metadata.")
        return
    if isinstance(value, list):
        for item in value:
            _json_safe(item)
        return
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise EventContractError("Semua key metadata harus berupa string.")
        for key, item in value.items():
            _json_safe(key)
            _json_safe(item)
        return
    raise EventContractError("Metadata hanya boleh berisi nilai JSON kanonis.")


def canonical_json(value: Any) -> str:
    """Serialisasi deterministik UTF-8-compatible; tidak menerima nilai non-JSON."""
    _json_safe(value)
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise EventContractError("Nilai tidak dapat diserialisasi secara kanonis.") from exc


def _validate_metadata(event_type: str, metadata: tuple[tuple[str, Any], ...]) -> None:
    """Validasi schema metadata flat dan batas ukuran event-specific."""
    schema = EVENT_METADATA_SCHEMA[event_type]
    raw = dict(metadata)
    if set(raw) != set(schema):
        raise EventContractError("Key metadata tidak sesuai schema event.")
    for key, value in raw.items():
        if not isinstance(value, str):
            raise EventContractError("Semua nilai metadata v5 harus berupa string; nesting dilarang.")
        if len(value) > schema[key]:
            raise EventContractError(f"Metadata {key} melampaui batas karakter.")
        if key != "summary" and not value.strip():
            raise EventContractError(f"Metadata {key} tidak boleh kosong atau whitespace saja.")
        if key != "summary" and any(unicodedata.category(char) == "Cc" for char in value):
            raise EventContractError(f"Metadata {key} tidak boleh mengandung karakter kontrol.")
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise EventContractError(f"Metadata {key} bukan teks UTF-8 valid.") from exc
    encoded_size = len(canonical_json(raw).encode("utf-8"))
    if encoded_size > MAX_METADATA_CANONICAL_BYTES:
        raise EventContractError("Metadata melampaui batas canonical UTF-8 bytes.")


@dataclass(frozen=True, order=True)
class ResourceSnapshot:
    repository_key: str
    branch_name: str
    resource_role: str
    recovery_state: str

    def __post_init__(self) -> None:
        _validate_text(self.repository_key, "repository_key", MAX_REPOSITORY_KEY_CHARS)
        _validate_text(self.branch_name, "branch_name", MAX_BRANCH_NAME_CHARS)
        _validate_text(self.resource_role, "resource_role", 16)
        if self.resource_role not in {"source", "destination", "other"}:
            raise EventContractError("resource_role tidak dikenal.")
        if self.recovery_state not in RESOURCE_STATES:
            raise EventContractError("recovery_state tidak dikenal.")


@dataclass(frozen=True)
class OperationSnapshot:
    state: str
    remote_outcome: str
    last_stage: str
    resources: tuple[ResourceSnapshot, ...]

    def __post_init__(self) -> None:
        if self.state not in OPERATION_STATES:
            raise EventContractError("State operasi tidak dikenal.")
        if self.remote_outcome not in REMOTE_OUTCOMES:
            raise EventContractError("remote_outcome tidak dikenal.")
        _validate_text(self.last_stage, "last_stage", MAX_LAST_STAGE_CHARS, allow_empty=True)
        if not isinstance(self.resources, tuple) or not self.resources:
            raise EventContractError("Snapshot harus memiliki tuple resource nonkosong.")
        if len(self.resources) > MAX_RESOURCES_PER_OPERATION:
            raise EventContractError("Jumlah resource melampaui batas v5.")
        if any(type(r) is not ResourceSnapshot for r in self.resources):
            raise EventContractError("Setiap resource harus berupa ResourceSnapshot.")
        identities = [(r.repository_key, r.branch_name) for r in self.resources]
        if len(identities) != len(set(identities)):
            raise EventContractError("Identitas resource duplikat.")
        if tuple(sorted(self.resources)) != self.resources:
            raise EventContractError("Resource harus disusun secara kanonis.")


@dataclass(frozen=True)
class EventEnvelope:
    operation_id: str
    sequence_no: int
    idempotency_key: str
    event_type: str
    stage: str
    created_at_utc: str
    before: OperationSnapshot
    after: OperationSnapshot
    metadata: tuple[tuple[str, Any], ...] = ()
    envelope_version: int = ENVELOPE_VERSION

    def __post_init__(self) -> None:
        if type(self.envelope_version) is not int or self.envelope_version != ENVELOPE_VERSION:
            raise EventContractError("Versi envelope harus integer tepat v5.")
        _validate_text(self.operation_id, "operation_id", MAX_OPERATION_ID_CHARS)
        if type(self.sequence_no) is not int or not 1 <= self.sequence_no <= MAX_SEQUENCE_NO:
            raise EventContractError(f"sequence_no harus integer antara 1 dan {MAX_SEQUENCE_NO}.")
        _validate_text(self.idempotency_key, "idempotency_key", MAX_IDEMPOTENCY_KEY_CHARS)
        if self.event_type not in EVENT_TYPES:
            raise EventContractError("event_type tidak termasuk katalog v4.")
        _validate_text(self.stage, "stage", MAX_STAGE_CHARS, allow_empty=True)
        if self.event_type != "operation_created" and not self.stage.strip():
            raise EventContractError("stage wajib nonkosong setelah operation_created.")
        if type(self.before) is not OperationSnapshot or type(self.after) is not OperationSnapshot:
            raise EventContractError("before/after harus berupa OperationSnapshot.")
        if not _canonical_timestamp(self.created_at_utc):
            raise EventContractError("created_at_utc harus ISO-8601 UTC kanonis dengan mikrodetik.")
        if not isinstance(self.metadata, tuple):
            raise EventContractError("metadata harus tuple pasangan key/value immutable.")
        keys = [pair[0] for pair in self.metadata if isinstance(pair, tuple) and len(pair) == 2]
        if len(keys) != len(self.metadata) or len(keys) != len(set(keys)) or any(not isinstance(k, str) for k in keys):
            raise EventContractError("Metadata harus memiliki key string unik.")
        if tuple(sorted(self.metadata, key=lambda pair: pair[0])) != self.metadata:
            raise EventContractError("Key metadata harus terurut.")
        _validate_metadata(self.event_type, self.metadata)
        if len(canonical_envelope(self).encode("utf-8", errors="strict")) > MAX_ENVELOPE_CANONICAL_BYTES:
            raise EventContractError("Envelope melampaui batas canonical UTF-8 bytes.")


@dataclass(frozen=True)
class ReplayResult:
    snapshot: OperationSnapshot
    event_count: int
    last_sequence: int


def snapshot_to_dict(snapshot: OperationSnapshot) -> dict[str, Any]:
    return {
        "state": snapshot.state,
        "remote_outcome": snapshot.remote_outcome,
        "last_stage": snapshot.last_stage,
        "resources": [
            {"repository_key": r.repository_key, "branch_name": r.branch_name,
             "resource_role": r.resource_role, "recovery_state": r.recovery_state}
            for r in snapshot.resources
        ],
    }


def envelope_to_dict(event: EventEnvelope) -> dict[str, Any]:
    return {
        "envelope_version": event.envelope_version,
        "operation_id": event.operation_id,
        "sequence_no": event.sequence_no,
        "idempotency_key": event.idempotency_key,
        "event_type": event.event_type,
        "stage": event.stage,
        "created_at_utc": event.created_at_utc,
        "before": snapshot_to_dict(event.before),
        "after": snapshot_to_dict(event.after),
        "metadata": dict(event.metadata),
    }


def canonical_envelope(event: EventEnvelope) -> str:
    return canonical_json(envelope_to_dict(event))

def snapshot_from_dict(value: Any) -> OperationSnapshot:
    """Parse snapshot dengan schema ketat."""
    if not isinstance(value, dict) or set(value) != {"state", "remote_outcome", "last_stage", "resources"}:
        raise EventContractError("Bentuk snapshot tidak valid.")
    if not isinstance(value["resources"], list):
        raise EventContractError("resources harus berupa list.")
    if not value["resources"] or len(value["resources"]) > MAX_RESOURCES_PER_OPERATION:
        raise EventContractError("Jumlah resource snapshot di luar batas v5.")
    resources = []
    for raw in value["resources"]:
        if not isinstance(raw, dict) or set(raw) != {"repository_key", "branch_name", "resource_role", "recovery_state"}:
            raise EventContractError("Bentuk resource snapshot tidak valid.")
        resources.append(ResourceSnapshot(raw["repository_key"], raw["branch_name"], raw["resource_role"], raw["recovery_state"]))
    return OperationSnapshot(value["state"], value["remote_outcome"], value["last_stage"], tuple(resources))


def envelope_from_dict(value: Any) -> EventEnvelope:
    """Deserialisasi envelope v5 dengan schema ketat."""
    required = {"envelope_version", "operation_id", "sequence_no", "idempotency_key", "event_type", "stage", "created_at_utc", "before", "after", "metadata"}
    if not isinstance(value, dict) or set(value) != required:
        raise EventContractError("Bentuk envelope tidak valid atau memiliki field tambahan.")
    if not isinstance(value["metadata"], dict):
        raise EventContractError("metadata harus berupa object JSON.")
    return EventEnvelope(
        operation_id=value["operation_id"], sequence_no=value["sequence_no"],
        idempotency_key=value["idempotency_key"], event_type=value["event_type"],
        stage=value["stage"], created_at_utc=value["created_at_utc"],
        before=snapshot_from_dict(value["before"]), after=snapshot_from_dict(value["after"]),
        metadata=tuple(sorted(value["metadata"].items())), envelope_version=value["envelope_version"],
    )


def _validate_json_nesting(serialized: str) -> None:
    """Batasi nesting dan tolak delimiter/string malformed sebelum json.loads."""
    depth = 0
    in_string = False
    escaped = False
    for char in serialized:
        if in_string:
            if escaped:
                if char not in '"\\/bfnrtu':
                    raise EventContractError("JSON envelope memiliki escape tidak valid.")
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            elif ord(char) < 0x20:
                raise EventContractError("JSON string mengandung karakter kontrol tanpa escape.")
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_NESTING_DEPTH:
                raise EventContractError("JSON envelope melampaui batas nesting.")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise EventContractError("JSON envelope memiliki delimiter penutup tanpa pasangan.")
    if in_string or escaped:
        raise EventContractError("JSON envelope memiliki string atau escape yang tidak selesai.")
    if depth != 0:
        raise EventContractError("JSON envelope memiliki delimiter yang tidak seimbang.")


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """JSON object hook yang menolak key duplikat pada setiap tingkat."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EventContractError(f"Duplicate JSON key tidak diizinkan: {key}.")
        result[key] = value
    return result


def _reject_nonstandard_json_constant(value: str) -> None:
    """Python json.loads secara default menerima NaN/Infinity; kontrak v5 tidak."""
    raise EventContractError(f"Konstanta JSON non-standard tidak diizinkan: {value}.")


def _parse_bounded_json_integer(value: str) -> int:
    """Batasi digit integer sebelum konversi agar perilaku stabil lintas Python."""
    digits = value[1:] if value.startswith("-") else value
    if len(digits) > 10:
        raise EventContractError("Integer JSON melampaui batas 10 digit v5.")
    return int(value)


def parse_canonical_envelope(serialized: str) -> EventEnvelope:
    """Parse JSON kanonis setelah batas byte dan nesting diperiksa."""
    if not isinstance(serialized, str):
        raise EventContractError("Serialized envelope harus berupa string.")
    try:
        payload_size = len(serialized.encode("utf-8", errors="strict"))
    except UnicodeEncodeError as exc:
        raise EventContractError("JSON envelope bukan UTF-8 valid.") from exc
    if payload_size > MAX_ENVELOPE_CANONICAL_BYTES:
        raise EventContractError("JSON envelope melampaui batas ukuran.")
    _validate_json_nesting(serialized)
    try:
        raw = json.loads(serialized, object_pairs_hook=_reject_duplicate_json_keys,
                         parse_constant=_reject_nonstandard_json_constant,
                         parse_int=_parse_bounded_json_integer)
    except EventContractError:
        raise
    except (TypeError, ValueError, RecursionError) as exc:
        raise EventContractError("JSON envelope tidak valid.") from exc
    event = envelope_from_dict(raw)
    if canonical_envelope(event) != serialized:
        raise EventContractError("JSON envelope bukan representasi kanonis.")
    return event


def _validate_remote_transition(before: str, after: str) -> None:
    allowed = {
        "not_started": frozenset({"not_started", "unknown", "known"}),
        "unknown": frozenset({"unknown", "known"}),
        "known": frozenset({"known"}),
    }
    if after not in allowed[before]:
        raise EventContractError("remote_outcome tidak boleh mundur dari known/unknown.")


def _validate_resource_transition(before: OperationSnapshot, after: OperationSnapshot) -> None:
    before_ids = tuple((r.repository_key, r.branch_name, r.resource_role) for r in before.resources)
    after_ids = tuple((r.repository_key, r.branch_name, r.resource_role) for r in after.resources)
    if before_ids != after_ids:
        raise EventContractError("Identitas/role resource tidak boleh berubah selama operasi.")
    allowed = {
        "locked": frozenset({"locked", "quarantined", "reconciled"}),
        "quarantined": frozenset({"quarantined", "reconciled"}),
        "reconciled": frozenset({"reconciled"}),
    }
    for old, new in zip(before.resources, after.resources):
        if new.recovery_state not in allowed[old.recovery_state]:
            raise EventContractError("Transisi resource mundur atau tidak diizinkan.")




def validate_event_semantics(event: EventEnvelope) -> None:
    before, after = event.before, event.after
    meta = dict(event.metadata)
    if event.event_type == "operation_created":
        if event.sequence_no != 1 or event.stage != "" or before != after or before.state != "PENDING":
            raise EventContractError("operation_created harus menjadi event pertama tanpa perubahan.")
        if before.remote_outcome != "not_started" or any(r.recovery_state != "locked" for r in before.resources) or meta:
            raise EventContractError("Snapshot awal operation_created tidak valid.")
        return
    if event.event_type == "lease_acquired":
        if after.last_stage != event.stage:
            raise EventContractError("lease_acquired harus memperbarui last_stage sesuai stage.")
        if meta.keys() != {"lease_id"} or not isinstance(meta["lease_id"], str) or not meta["lease_id"]:
            raise EventContractError("lease_acquired wajib memiliki lease_id.")
        if before.state != "PENDING" or after.state != "LEASED" or after.remote_outcome != "not_started":
            raise EventContractError("Transisi lease_acquired tidak valid.")
        if before.resources != after.resources or any(r.recovery_state != "locked" for r in after.resources):
            raise EventContractError("lease_acquired tidak boleh mengubah resource.")
        return
    if event.event_type == "mutation_boundary":
        if after.last_stage != event.stage:
            raise EventContractError("mutation_boundary harus memperbarui last_stage sesuai stage.")
        if meta.keys() != {"lease_id", "stage"} or not all(isinstance(meta[k], str) and meta[k] for k in meta):
            raise EventContractError("mutation_boundary wajib memiliki lease_id dan stage.")
        if meta["stage"] != event.stage or before.state not in {"LEASED", "MUTATION_STARTED"}:
            raise EventContractError("mutation_boundary tidak sesuai stage/state.")
        if after.state != "MUTATION_STARTED" or after.remote_outcome != "unknown":
            raise EventContractError("mutation_boundary wajib menandai remote unknown.")
        if tuple((r.repository_key, r.branch_name, r.resource_role, r.recovery_state)
                 for r in after.resources) != tuple(
                 (r.repository_key, r.branch_name, r.resource_role, "quarantined")
                 for r in before.resources):
            raise EventContractError("Semua resource harus dikarantina pada batas mutasi.")
        return
    if event.event_type == "terminal_result":
        if after.last_stage != event.stage:
            raise EventContractError("terminal_result harus memperbarui last_stage sesuai stage.")
        if meta.keys() != {"status", "summary"} or not isinstance(meta["status"], str) or not isinstance(meta["summary"], str):
            raise EventContractError("terminal_result wajib memiliki status dan summary.")
        mapped_status = TERMINAL_STATUS_TO_STATE.get(meta["status"])
        if mapped_status is None or mapped_status != after.state:
            raise EventContractError("terminal_result.metadata.status harus konsisten dengan after.state.")
        if before.state not in {"MUTATION_STARTED", "LEASED", "PENDING", "QUARANTINED", "UNCERTAIN"}:
            raise EventContractError("terminal_result tidak dapat mengikuti state ini.")
        if before.state in {"PENDING", "LEASED"}:
            if after.state not in {"FAILED", "CANCELLED"} or after.remote_outcome != "not_started":
                raise EventContractError("Tanpa mutation_boundary, hasil hanya FAILED/CANCELLED dan remote not_started.")
            if any(r.recovery_state != "reconciled" for r in after.resources):
                raise EventContractError("Hasil pra-mutasi harus melepaskan resource secara aman.")
        elif before.state in {"QUARANTINED", "UNCERTAIN"}:
            if after.state != "RECONCILED":
                raise EventContractError("State unknown/quarantine hanya boleh berakhir RECONCILED.")
            if after.remote_outcome != "known" or any(r.recovery_state != "reconciled" for r in after.resources):
                raise EventContractError("Rekonsiliasi wajib menetapkan outcome known dan resource reconciled.")
        elif after.state in {"QUARANTINED", "UNCERTAIN"}:
            if after.remote_outcome != "unknown" or any(r.recovery_state != "quarantined" for r in after.resources):
                raise EventContractError("Hasil uncertain wajib mempertahankan remote unknown dan quarantine.")
        elif after.state in {"SUCCEEDED", "FAILED", "CANCELLED", "PARTIAL"}:
            if after.remote_outcome != "known" or any(r.recovery_state != "reconciled" for r in after.resources):
                raise EventContractError("Hasil known wajib merekonsiliasi semua resource.")
        else:
            raise EventContractError("State hasil terminal tidak dikenal.")
        return
    if event.event_type == "workflow_exception":
        if after.last_stage != event.stage:
            raise EventContractError("workflow_exception harus memperbarui last_stage sesuai stage.")
        if meta.keys() != {"exception_type", "phase"} or not all(isinstance(meta[k], str) and meta[k] for k in meta):
            raise EventContractError("workflow_exception wajib memiliki exception_type dan phase.")
        if meta["phase"] == "pre_mutation":
            if before.state not in {"PENDING", "LEASED"} or after.state != "FAILED" or after.remote_outcome != "not_started":
                raise EventContractError("Exception pra-mutasi harus gagal tanpa mutasi.")
            if any(r.recovery_state != "reconciled" for r in after.resources):
                raise EventContractError("Exception pra-mutasi harus melepaskan resource secara aman.")
        elif meta["phase"] == "post_mutation":
            if before.state != "MUTATION_STARTED" or after.state != "QUARANTINED" or after.remote_outcome != "unknown":
                raise EventContractError("Exception pasca-mutasi harus quarantine.")
            if any(r.recovery_state != "quarantined" for r in after.resources):
                raise EventContractError("Exception pasca-mutasi tidak boleh melepaskan resource.")
        else:
            raise EventContractError("phase workflow_exception tidak dikenal.")


def replay_events(initial: OperationSnapshot, events: Iterable[EventEnvelope],
                  current: OperationSnapshot | None = None,
                  expected_event_count: int | None = None) -> ReplayResult:
    """Replay bounded, deterministik, dan read-only.

    expected_event_count dipakai ketika pemanggil mengetahui panjang stream
    dari manifest/snapshot durable; mismatch berarti stream terpotong.
    Tanpa manifest tersebut, EOF pada prefix valid tidak dapat dibedakan dari
    stream operasi yang memang masih berlangsung.
    """
    if type(initial) is not OperationSnapshot:
        raise EventContractError("Initial snapshot harus OperationSnapshot v5 konkret.")
    if current is not None and type(current) is not OperationSnapshot:
        raise EventContractError("Current snapshot harus OperationSnapshot v5 konkret.")
    if expected_event_count is not None:
        if type(expected_event_count) is not int or expected_event_count < 1:
            raise EventContractError("expected_event_count harus integer positif.")
        if expected_event_count > MAX_REPLAY_EVENTS:
            raise EventContractError("expected_event_count melampaui batas replay.")
    try:
        iterator = iter(events)
    except TypeError as exc:
        raise EventContractError("events harus iterable.") from exc

    expected = initial
    count = 0
    total_bytes = 0
    seen_keys: set[str] = set()
    operation_id: str | None = None
    previous_timestamp: datetime | None = None
    acquired_lease_id: str | None = None
    terminal_seen = False

    while True:
        try:
            event = next(iterator)
        except StopIteration:
            break
        except Exception as exc:
            raise EventContractError("Stream replay terpotong: iterator gagal sebelum EOF.") from exc

        if count >= MAX_REPLAY_EVENTS:
            raise EventContractError("Jumlah event stream melampaui batas replay.")
        if type(event) is not EventEnvelope:
            raise EventContractError("Replay hanya menerima EventEnvelope v5 konkret.")

        canonical = canonical_envelope(event)
        event_bytes = len(canonical.encode("utf-8", errors="strict"))
        if event_bytes > MAX_REPLAY_CANONICAL_BYTES - total_bytes:
            raise EventContractError("Total canonical bytes stream melampaui batas replay.")

        if event.sequence_no != count + 1:
            raise EventContractError("Sequence event berlubang atau tidak berurutan.")
        if terminal_seen:
            raise EventContractError("Event tidak boleh mengikuti terminal state; stream immutable setelah terminal.")
        if count == 0 and event.event_type != "operation_created":
            raise EventContractError("Stream replay wajib dimulai dengan operation_created.")
        if operation_id is None:
            operation_id = event.operation_id
        elif event.operation_id != operation_id:
            raise EventContractError("operation_id berubah di tengah stream.")
        timestamp = datetime.fromisoformat(event.created_at_utc[:-1] + "+00:00")
        if previous_timestamp is not None and timestamp < previous_timestamp:
            raise EventContractError("Timestamp event tidak boleh mundur.")
        previous_timestamp = timestamp

        if event.idempotency_key in seen_keys:
            raise EventContractError("Duplikasi event/idempotency key tidak boleh muncul dalam stream replay.")
        seen_keys.add(event.idempotency_key)

        if event.before != expected:
            raise EventContractError("Before snapshot tidak cocok dengan hasil replay sebelumnya.")
        _validate_resource_transition(event.before, event.after)
        _validate_remote_transition(event.before.remote_outcome, event.after.remote_outcome)
        if event.after.state != event.before.state:
            allowed = ALLOWED_TRANSITIONS.get(event.before.state, frozenset())
            if event.after.state not in allowed:
                raise EventContractError("Transisi state operasi tidak diizinkan.")
        if event.after.remote_outcome != event.before.remote_outcome:
            if event.after.remote_outcome not in REMOTE_OUTCOMES:
                raise EventContractError("remote_outcome setelah event tidak valid.")
        validate_event_semantics(event)

        if event.event_type == "lease_acquired":
            acquired_lease_id = dict(event.metadata)["lease_id"]
        elif event.event_type == "mutation_boundary":
            if acquired_lease_id is None:
                raise EventContractError("mutation_boundary tidak memiliki lease_acquired sebelumnya.")
            if dict(event.metadata)["lease_id"] != acquired_lease_id:
                raise EventContractError("lease_id mutation_boundary tidak cocok dengan lease_acquired.")
        if event.after.state in TERMINAL_STATES:
            terminal_seen = True

        expected = event.after
        count += 1
        total_bytes += event_bytes

    if count == 0:
        raise EventContractError("Stream replay tidak boleh kosong.")
    if expected_event_count is not None and count != expected_event_count:
        raise EventContractError(
            f"Stream replay terpotong: diharapkan {expected_event_count} event, diterima {count}."
        )
    if current is not None and expected != current:
        raise EventContractError("Current-state snapshot berbeda dari hasil replay; read-only mismatch.")
    return ReplayResult(expected, count, count)
