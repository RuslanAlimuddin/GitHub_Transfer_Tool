"""Uji kontrak event v5 terisolasi; tidak membuat atau membuka database."""
import unittest
import random
from unittest.mock import patch
from dataclasses import FrozenInstanceError

from engine_v9.recovery_event_v5 import (
    EventContractError, EventEnvelope, OperationSnapshot, ResourceSnapshot,
    canonical_envelope, envelope_from_dict, envelope_to_dict,
    parse_canonical_envelope, replay_events, _validate_resource_transition,
    ENVELOPE_VERSION, ALLOWED_TRANSITIONS, TERMINAL_STATES,
    EVENT_METADATA_SCHEMA, MAX_METADATA_CANONICAL_BYTES,
    MAX_ENVELOPE_CANONICAL_BYTES, MAX_JSON_NESTING_DEPTH,
    MAX_RESOURCES_PER_OPERATION, MAX_REPLAY_EVENTS,
    MAX_REPLAY_CANONICAL_BYTES,
)
from engine_v9.recovery_event_v4 import (
    EventContractError as EventContractErrorV4,
    EventEnvelope as EventEnvelopeV4,
    OperationSnapshot as OperationSnapshotV4,
    ResourceSnapshot as ResourceSnapshotV4,
    canonical_envelope as canonical_envelope_v4,
    envelope_from_dict as envelope_from_dict_v4,
    parse_canonical_envelope as parse_canonical_envelope_v4,
)

STAMP = "2026-12-11T00:00:00.000000Z"


def snap(state="PENDING", outcome="not_started", stage="", resource_state="locked"):
    resources = (
        ResourceSnapshot("repo:1", "main", "source", resource_state),
        ResourceSnapshot("repo:2", "main", "destination", resource_state),
    )
    return OperationSnapshot(state, outcome, stage, resources)


def event(seq, kind, before, after, metadata=(), stage=""):
    return EventEnvelope(
        operation_id="00000000-0000-0000-0000-000000000001",
        sequence_no=seq, idempotency_key="key-" + str(seq),
        event_type=kind, stage=stage, created_at_utc=STAMP,
        before=before, after=after, metadata=tuple(sorted(metadata)),
    )


def happy_path():
    initial = snap()
    leased = snap("LEASED", "not_started", "lease")
    mutating = snap("MUTATION_STARTED", "unknown", "copy", "quarantined")
    done = snap("SUCCEEDED", "known", "complete", "reconciled")
    return initial, [
        event(1, "operation_created", initial, initial),
        event(2, "lease_acquired", initial, leased, (("lease_id", "lease-1"),), "lease"),
        event(3, "mutation_boundary", leased, mutating,
              (("lease_id", "lease-1"), ("stage", "copy")), "copy"),
        event(4, "terminal_result", mutating, done,
              (("status", "SUCCESS"), ("summary", "complete")), "complete"),
    ]


class RecoveryEventV5Tests(unittest.TestCase):
    def test_happy_path_replays_deterministically(self):
        initial, events = happy_path()
        result = replay_events(initial, events, current=events[-1].after)
        self.assertEqual(result.event_count, 4)
        self.assertEqual(result.last_sequence, 4)
        self.assertEqual(result.snapshot, events[-1].after)
        self.assertEqual(canonical_envelope(events[1]), canonical_envelope(events[1]))

    def test_dataclasses_are_frozen(self):
        initial, _ = happy_path()
        with self.assertRaises(FrozenInstanceError):
            initial.state = "FAILED"

    def test_resource_order_must_be_canonical(self):
        with self.assertRaises(EventContractError):
            OperationSnapshot("PENDING", "not_started", "", tuple(reversed(snap().resources)))

    def test_sequence_gap_is_rejected(self):
        initial, events = happy_path()
        broken = [events[0], events[2]]
        with self.assertRaisesRegex(EventContractError, "Sequence"):
            replay_events(initial, broken)

    def test_before_snapshot_mismatch_is_rejected(self):
        initial, events = happy_path()
        altered = event(3, "mutation_boundary", snap("LEASED", "not_started", "wrong"),
                        events[2].after, (("lease_id", "lease-1"), ("stage", "copy")), "copy")
        with self.assertRaisesRegex(EventContractError, "Before snapshot"):
            replay_events(initial, [events[0], events[1], altered])

    def test_current_state_mismatch_is_read_only_error(self):
        initial, events = happy_path()
        with self.assertRaisesRegex(EventContractError, "read-only mismatch"):
            replay_events(initial, events, current=snap("QUARANTINED", "unknown", "stale", "quarantined"))

    def test_idempotency_key_reuse_with_changed_envelope_is_rejected(self):
        initial, events = happy_path()
        duplicate_key = EventEnvelope(
            operation_id=events[1].operation_id, sequence_no=2,
            idempotency_key=events[1].idempotency_key, event_type="lease_acquired",
            stage="lease", created_at_utc=STAMP, before=events[1].before,
            after=events[1].after, metadata=(("lease_id", "different-lease"),),
        )
        with self.assertRaises(EventContractError):
            replay_events(initial, [events[0], events[1], duplicate_key])

    def test_mutation_boundary_requires_quarantine(self):
        initial, events = happy_path()
        invalid_after = snap("MUTATION_STARTED", "unknown", "copy", "locked")
        invalid = event(3, "mutation_boundary", events[1].after, invalid_after,
                        (("lease_id", "lease-1"), ("stage", "copy")), "copy")
        with self.assertRaisesRegex(EventContractError, "dikar"):
            replay_events(initial, [events[0], events[1], invalid])

    def test_pre_mutation_exception_is_distinct_from_post_mutation(self):
        initial = snap()
        created = event(1, "operation_created", initial, initial)
        failed = snap("FAILED", "not_started", "preflight", "reconciled")
        exc = event(2, "workflow_exception", initial, failed,
                    (("exception_type", "OSError"), ("phase", "pre_mutation")), "preflight")
        self.assertEqual(replay_events(initial, [created, exc]).snapshot, failed)

        initial, path = happy_path()
        started = path[2].after
        quarantined = snap("QUARANTINED", "unknown", "copy", "quarantined")
        post = event(4, "workflow_exception", started, quarantined,
                     (("exception_type", "OSError"), ("phase", "post_mutation")), "copy")
        self.assertEqual(replay_events(initial, path[:3] + [post]).snapshot, quarantined)

    def test_terminal_event_after_mutation_cannot_claim_known_without_reconciliation(self):
        initial, events = happy_path()
        invalid_after = snap("SUCCEEDED", "known", "complete", "quarantined")
        invalid = event(4, "terminal_result", events[2].after, invalid_after,
                        (("status", "SUCCESS"), ("summary", "complete")), "complete")
        with self.assertRaisesRegex(EventContractError, "merekonsiliasi"):
            replay_events(initial, events[:3] + [invalid])

    def test_unknown_event_type_and_noncanonical_timestamp_are_rejected(self):
        initial = snap()
        with self.assertRaises(EventContractError):
            EventEnvelope("op", 1, "key", "arbitrary", "", STAMP, initial, initial)
        with self.assertRaises(EventContractError):
            EventEnvelope("op", 1, "key", "operation_created", "", "2026-12-11T00:00:00Z",
                          initial, initial)

    def test_non_json_metadata_is_rejected(self):
        initial = snap()
        with self.assertRaises(EventContractError):
            EventEnvelope("op", 1, "key", "operation_created", "", STAMP,
                          initial, initial, metadata=(("bad", object()),))

    def test_metadata_schema_rejects_unknown_keys_and_wrong_event_keys(self):
        initial = snap()
        cases = (
            ("operation_created", (("unexpected", "value"),)),
            ("lease_acquired", (("exception_type", "OSError"),)),
            ("terminal_result", (("status", "SUCCESS"),)),
            ("workflow_exception", (("phase", "pre_mutation"),)),
        )
        for event_type, metadata in cases:
            with self.subTest(event_type=event_type):
                with self.assertRaisesRegex(EventContractError, "schema"):
                    event(1, event_type, initial, initial, metadata, "" if event_type == "operation_created" else "stage")

    def test_metadata_rejects_nested_objects_arrays_and_non_string_values(self):
        initial = snap()
        invalid_values = (
            (("lease_id", {"nested": "value"}),),
            (("lease_id", ["value"]),),
            (("lease_id", 7),),
        )
        for metadata in invalid_values:
            with self.subTest(metadata=metadata):
                with self.assertRaises(EventContractError):
                    event(2, "lease_acquired", initial, initial, metadata, "lease")

    def test_metadata_field_character_limits_are_enforced(self):
        initial = snap()
        with self.assertRaisesRegex(EventContractError, "batas karakter"):
            event(2, "lease_acquired", initial, initial,
                  (("lease_id", "x" * 257),), "lease")
        with self.assertRaisesRegex(EventContractError, "batas karakter"):
            event(4, "terminal_result", initial, initial,
                  (("status", "S" * 33), ("summary", "ok")), "complete")

    def test_metadata_canonical_utf8_byte_limit_is_enforced(self):
        initial = snap()
        # Nilai di bawah batas karakter field, tetapi canonical JSON UTF-8
        # melewati 4096 bytes setelah tanda kutip dan nama key dihitung.
        oversized = "é" * 2040
        self.assertLessEqual(len(oversized), EVENT_METADATA_SCHEMA["terminal_result"]["summary"])
        with self.assertRaisesRegex(EventContractError, "UTF-8 bytes"):
            event(4, "terminal_result", initial, initial,
                  (("status", "SUCCESS"), ("summary", oversized)), "complete")

    def test_metadata_utf8_size_is_measured_in_bytes(self):
        initial = snap()
        valid_summary = "é" * 1900
        ev = event(4, "terminal_result", initial, initial,
                   (("status", "SUCCESS"), ("summary", valid_summary)), "complete")
        self.assertLessEqual(len(canonical_envelope(ev).encode("utf-8")), 8192)
        self.assertEqual(dict(ev.metadata)["summary"], valid_summary)


    def test_canonical_serialization_round_trip(self):
        initial, events = happy_path()
        for original in events:
            encoded = canonical_envelope(original)
            restored = parse_canonical_envelope(encoded)
            self.assertEqual(restored, original)
            self.assertEqual(envelope_from_dict(envelope_to_dict(original)), original)

    def test_noncanonical_or_extra_fields_are_rejected(self):
        initial, events = happy_path()
        raw = envelope_to_dict(events[0])
        raw["unexpected"] = "tamper"
        with self.assertRaises(EventContractError):
            envelope_from_dict(raw)
        with self.assertRaises(EventContractError):
            parse_canonical_envelope(" " + canonical_envelope(events[0]))

    def test_operation_id_cannot_change_mid_stream(self):
        initial, events = happy_path()
        changed = EventEnvelope(
            operation_id="different-operation", sequence_no=2,
            idempotency_key="different-key", event_type="lease_acquired",
            stage="lease", created_at_utc=STAMP, before=events[1].before,
            after=events[1].after, metadata=(("lease_id", "lease-1"),),
        )
        with self.assertRaisesRegex(EventContractError, "operation_id"):
            replay_events(initial, [events[0], changed])

    def test_timestamp_cannot_move_backwards(self):
        initial, events = happy_path()
        later = EventEnvelope(
            operation_id=events[1].operation_id, sequence_no=2,
            idempotency_key=events[1].idempotency_key, event_type="lease_acquired",
            stage="lease", created_at_utc="2026-12-11T00:00:01.000000Z",
            before=events[1].before, after=events[1].after,
            metadata=events[1].metadata,
        )
        earlier = EventEnvelope(
            operation_id=events[2].operation_id, sequence_no=3,
            idempotency_key=events[2].idempotency_key, event_type="mutation_boundary",
            stage="copy", created_at_utc=STAMP, before=events[2].before,
            after=events[2].after, metadata=events[2].metadata,
        )
        with self.assertRaisesRegex(EventContractError, "Timestamp"):
            replay_events(initial, [events[0], later, earlier])

    def test_resource_identity_and_role_cannot_change(self):
        initial, events = happy_path()
        changed_resources = (
            ResourceSnapshot("repo:1", "main", "destination", "quarantined"),
            ResourceSnapshot("repo:2", "main", "destination", "quarantined"),
        )
        altered_after = OperationSnapshot(
            "MUTATION_STARTED", "unknown", "copy", changed_resources
        )
        altered = event(3, "mutation_boundary", events[1].after, altered_after,
                        (("lease_id", "lease-1"), ("stage", "copy")), "copy")
        with self.assertRaisesRegex(EventContractError, "Identitas/role"):
            replay_events(initial, [events[0], events[1], altered])

    def test_resource_state_cannot_regress_after_quarantine(self):
        initial, events = happy_path()
        regressed_resources = (
            ResourceSnapshot("repo:1", "main", "source", "locked"),
            ResourceSnapshot("repo:2", "main", "destination", "locked"),
        )
        regressed = OperationSnapshot(
            "MUTATION_STARTED", "unknown", "copy", regressed_resources
        )
        altered = event(4, "mutation_boundary", events[2].after, regressed,
                        (("lease_id", "lease-1"), ("stage", "copy")), "copy")
        with self.assertRaisesRegex(EventContractError, "Transisi resource"):
            replay_events(initial, events[:3] + [altered])

    def test_multi_stage_mutation_and_reconciliation_replay(self):
        initial = snap()
        leased = snap("LEASED", "not_started", "lease")
        stage_one = snap("MUTATION_STARTED", "unknown", "copy-a", "quarantined")
        stage_two = snap("MUTATION_STARTED", "unknown", "copy-b", "quarantined")
        quarantined = snap("QUARANTINED", "unknown", "exception", "quarantined")
        reconciled = snap("RECONCILED", "known", "reconcile", "reconciled")
        events = [
            event(1, "operation_created", initial, initial),
            event(2, "lease_acquired", initial, leased, (("lease_id", "lease-1"),), "lease"),
            event(3, "mutation_boundary", leased, stage_one,
                  (("lease_id", "lease-1"), ("stage", "copy-a")), "copy-a"),
            event(4, "mutation_boundary", stage_one, stage_two,
                  (("lease_id", "lease-1"), ("stage", "copy-b")), "copy-b"),
            event(5, "workflow_exception", stage_two, quarantined,
                  (("exception_type", "OSError"), ("phase", "post_mutation")), "exception"),
            event(6, "terminal_result", quarantined, reconciled,
                  (("status", "RECONCILED"), ("summary", "operator confirmed")), "reconcile"),
        ]
        result = replay_events(initial, events)
        self.assertEqual(result.snapshot, reconciled)
        self.assertEqual(result.event_count, 6)

    def test_empty_stream_is_rejected(self):
        with self.assertRaisesRegex(EventContractError, "tidak boleh kosong"):
            replay_events(snap(), [])

    def test_success_cannot_be_claimed_before_mutation_boundary(self):
        initial = snap()
        created = event(1, "operation_created", initial, initial)
        invalid = snap("SUCCEEDED", "known", "complete", "reconciled")
        result = event(2, "terminal_result", initial, invalid,
                       (("status", "SUCCESS"), ("summary", "done")), "complete")
        with self.assertRaisesRegex(EventContractError, "Transisi state operasi tidak diizinkan"):
            replay_events(initial, [created, result])



    def test_remote_outcome_cannot_regress(self):
        initial = snap("MUTATION_STARTED", "unknown", "copy", "quarantined")
        created = event(1, "operation_created", snap(), snap())
        # Build a valid first mutation stream, then tamper the next snapshot.
        pending = snap()
        leased = snap("LEASED", "not_started", "lease")
        mutating = snap("MUTATION_STARTED", "unknown", "copy", "quarantined")
        path = [
            event(1, "operation_created", pending, pending),
            event(2, "lease_acquired", pending, leased, (("lease_id", "lease-1"),), "lease"),
            event(3, "mutation_boundary", leased, mutating,
                  (("lease_id", "lease-1"), ("stage", "copy")), "copy"),
        ]
        regressed = snap("MUTATION_STARTED", "not_started", "copy-again", "quarantined")
        altered = event(4, "mutation_boundary", mutating, regressed,
                        (("lease_id", "lease-1"), ("stage", "copy-again")), "copy-again")
        with self.assertRaisesRegex(EventContractError, "remote_outcome"):
            replay_events(pending, path + [altered])

    def test_non_creation_event_requires_nonempty_stage(self):
        initial = snap()
        with self.assertRaisesRegex(EventContractError, "stage wajib nonkosong"):
            event(2, "lease_acquired", initial, initial, (("lease_id", "lease"),), "")

    def test_snapshot_rejects_non_resource_members(self):
        with self.assertRaisesRegex(EventContractError, "ResourceSnapshot"):
            OperationSnapshot("PENDING", "not_started", "", (object(),))




    def test_resource_lifecycle_matrix_is_deterministic(self):
        allowed = (
            ("locked", "locked"), ("locked", "quarantined"),
            ("locked", "reconciled"), ("quarantined", "quarantined"),
            ("quarantined", "reconciled"), ("reconciled", "reconciled"),
        )
        rejected = (
            ("quarantined", "locked"), ("reconciled", "locked"),
            ("reconciled", "quarantined"),
        )
        for before_state, after_state in allowed:
            with self.subTest(before=before_state, after=after_state):
                _validate_resource_transition(
                    snap("MUTATION_STARTED", "unknown", "stage", before_state),
                    snap("MUTATION_STARTED", "unknown", "stage", after_state),
                )
        for before_state, after_state in rejected:
            with self.subTest(before=before_state, after=after_state):
                with self.assertRaises(EventContractError):
                    _validate_resource_transition(
                        snap("MUTATION_STARTED", "unknown", "stage", before_state),
                        snap("MUTATION_STARTED", "unknown", "stage", after_state),
                    )

    def test_duplicate_event_and_sequence_collision_are_rejected(self):
        initial, events = happy_path()
        with self.assertRaisesRegex(EventContractError, "Sequence"):
            replay_events(initial, events + [events[-1]])
        collision = EventEnvelope(
            operation_id=events[1].operation_id, sequence_no=2,
            idempotency_key="different-key", event_type="lease_acquired",
            stage="lease", created_at_utc=STAMP, before=events[1].before,
            after=events[1].after, metadata=events[1].metadata,
        )
        with self.assertRaisesRegex(EventContractError, "Sequence"):
            replay_events(initial, [events[0], events[1], collision])

    def test_idempotency_key_uniqueness_is_stream_local_only(self):
        initial, events = happy_path()
        replay_events(initial, events)
        second_initial = snap()
        second_created = EventEnvelope(
            operation_id="another-operation", sequence_no=1,
            idempotency_key=events[0].idempotency_key,
            event_type="operation_created", stage="", created_at_utc=STAMP,
            before=second_initial, after=second_initial,
        )
        replay_events(second_initial, [second_created])


    def test_v5_envelope_version_is_explicit(self):
        self.assertEqual(ENVELOPE_VERSION, 5)
        initial = snap()
        with self.assertRaisesRegex(EventContractError, "v5"):
            EventEnvelope("op", 1, "key", "operation_created", "", STAMP,
                          initial, initial, envelope_version=4)

    def test_partial_is_terminal_after_known_reconciled_result(self):
        initial, events = happy_path()
        partial = snap("PARTIAL", "known", "partial", "reconciled")
        result = event(4, "terminal_result", events[2].after, partial,
                       (("status", "PARTIAL"), ("summary", "some items completed")), "partial")
        replayed = replay_events(initial, events[:3] + [result])
        self.assertEqual(replayed.snapshot.state, "PARTIAL")
        self.assertIn("PARTIAL", TERMINAL_STATES)

    def test_uncertain_state_can_be_reconciled(self):
        initial = snap()
        leased = snap("LEASED", "not_started", "lease")
        mutating = snap("MUTATION_STARTED", "unknown", "copy", "quarantined")
        uncertain = snap("UNCERTAIN", "unknown", "result-unknown", "quarantined")
        reconciled = snap("RECONCILED", "known", "reconcile", "reconciled")
        events = [
            event(1, "operation_created", initial, initial),
            event(2, "lease_acquired", initial, leased, (("lease_id", "lease-1"),), "lease"),
            event(3, "mutation_boundary", leased, mutating,
                  (("lease_id", "lease-1"), ("stage", "copy")), "copy"),
            event(4, "terminal_result", mutating, uncertain,
                  (("status", "UNCERTAIN"), ("summary", "remote result unknown")), "result-unknown"),
            event(5, "terminal_result", uncertain, reconciled,
                  (("status", "RECONCILED"), ("summary", "operator confirmed")), "reconcile"),
        ]
        self.assertEqual(replay_events(initial, events).snapshot, reconciled)

    def test_uncertain_and_quarantined_are_not_terminal(self):
        self.assertNotIn("UNCERTAIN", TERMINAL_STATES)
        self.assertNotIn("QUARANTINED", TERMINAL_STATES)
        self.assertIn("RECONCILED", ALLOWED_TRANSITIONS["UNCERTAIN"])
        self.assertIn("RECONCILED", ALLOWED_TRANSITIONS["QUARANTINED"])

    def test_pre_mutation_terminal_result_must_keep_remote_not_started(self):
        initial = snap()
        created = event(1, "operation_created", initial, initial)
        invalid = snap("FAILED", "known", "failed", "reconciled")
        result = event(2, "terminal_result", initial, invalid,
                       (("status", "FAILED"), ("summary", "preflight failed")), "failed")
        with self.assertRaisesRegex(EventContractError, "not_started"):
            replay_events(initial, [created, result])

    def test_direct_mutation_started_to_reconciled_is_rejected(self):
        initial, events = happy_path()
        direct = snap("RECONCILED", "known", "direct", "reconciled")
        result = event(4, "terminal_result", events[2].after, direct,
                       (("status", "RECONCILED"), ("summary", "direct")), "direct")
        with self.assertRaises(EventContractError):
            replay_events(initial, events[:3] + [result])

    def test_leased_to_quarantined_is_not_an_allowed_transition(self):
        self.assertNotIn("QUARANTINED", ALLOWED_TRANSITIONS["LEASED"])
        initial = snap()
        leased = snap("LEASED", "not_started", "lease")
        created = event(1, "operation_created", initial, initial)
        acquired = event(2, "lease_acquired", initial, leased, (("lease_id", "lease-1"),), "lease")
        quarantined = snap("QUARANTINED", "unknown", "bad", "quarantined")
        result = event(3, "terminal_result", leased, quarantined,
                       (("status", "UNCERTAIN"), ("summary", "bad")), "bad")
        with self.assertRaises(EventContractError):
            replay_events(initial, [created, acquired, result])

    def test_terminal_result_status_must_match_after_state(self):
        initial, events = happy_path()
        mismatches = (
            ("FAILED", "SUCCEEDED"),
            ("SUCCESS", "PARTIAL"),
            ("UNCERTAIN", "QUARANTINED"),
            ("UNKNOWN_STATUS", "SUCCEEDED"),
        )
        for status, after_state in mismatches:
            with self.subTest(status=status, after_state=after_state):
                after = snap(after_state, "known" if after_state in {"SUCCEEDED", "PARTIAL", "FAILED"} else "unknown",
                             "complete", "reconciled" if after_state in {"SUCCEEDED", "PARTIAL", "FAILED"} else "quarantined")
                invalid = event(4, "terminal_result", events[2].after, after,
                                (("status", status), ("summary", "mismatch")), "complete")
                with self.assertRaisesRegex(EventContractError, "metadata.status"):
                    replay_events(initial, events[:3] + [invalid])

    def test_terminal_result_status_alias_and_exact_state_are_accepted(self):
        initial, events = happy_path()
        self.assertEqual(replay_events(initial, events).snapshot.state, "SUCCEEDED")
        partial = snap("PARTIAL", "known", "partial", "reconciled")
        result = event(4, "terminal_result", events[2].after, partial,
                       (("status", "PARTIAL"), ("summary", "partial")), "partial")
        self.assertEqual(replay_events(initial, events[:3] + [result]).snapshot.state, "PARTIAL")

    def test_v5_golden_canonical_operation_created_fixture(self):
        initial = snap()
        created = event(1, "operation_created", initial, initial)
        expected = '{"after":{"last_stage":"","remote_outcome":"not_started","resources":[{"branch_name":"main","recovery_state":"locked","repository_key":"repo:1","resource_role":"source"},{"branch_name":"main","recovery_state":"locked","repository_key":"repo:2","resource_role":"destination"}],"state":"PENDING"},"before":{"last_stage":"","remote_outcome":"not_started","resources":[{"branch_name":"main","recovery_state":"locked","repository_key":"repo:1","resource_role":"source"},{"branch_name":"main","recovery_state":"locked","repository_key":"repo:2","resource_role":"destination"}],"state":"PENDING"},"created_at_utc":"2026-12-11T00:00:00.000000Z","envelope_version":5,"event_type":"operation_created","idempotency_key":"key-1","metadata":{},"operation_id":"00000000-0000-0000-0000-000000000001","sequence_no":1,"stage":""}'
        self.assertEqual(canonical_envelope(created), expected)
        self.assertEqual(parse_canonical_envelope(expected), created)

    def test_v4_and_v5_readers_reject_other_envelope_version(self):
        initial, events = happy_path()
        v5_raw = envelope_to_dict(events[0])
        v4_raw = dict(v5_raw, envelope_version=4)
        with self.assertRaises(EventContractErrorV4):
            envelope_from_dict_v4(v5_raw)
        with self.assertRaises(EventContractError):
            envelope_from_dict(v4_raw)
        v4_text = canonical_envelope(events[0]).replace('"envelope_version":5', '"envelope_version":4')
        with self.assertRaises(EventContractErrorV4):
            parse_canonical_envelope_v4(canonical_envelope(events[0]))
        with self.assertRaises(EventContractError):
            parse_canonical_envelope(v4_text)

    def test_v4_golden_canonical_fixture_remains_unchanged(self):
        resources = (
            ResourceSnapshotV4("repo:1", "main", "source", "locked"),
            ResourceSnapshotV4("repo:2", "main", "destination", "locked"),
        )
        initial = OperationSnapshotV4("PENDING", "not_started", "", resources)
        created = EventEnvelopeV4(
            operation_id="00000000-0000-0000-0000-000000000001",
            sequence_no=1, idempotency_key="key-1", event_type="operation_created",
            stage="", created_at_utc=STAMP, before=initial, after=initial,
        )
        expected_v4 = '{"after":{"last_stage":"","remote_outcome":"not_started","resources":[{"branch_name":"main","recovery_state":"locked","repository_key":"repo:1","resource_role":"source"},{"branch_name":"main","recovery_state":"locked","repository_key":"repo:2","resource_role":"destination"}],"state":"PENDING"},"before":{"last_stage":"","remote_outcome":"not_started","resources":[{"branch_name":"main","recovery_state":"locked","repository_key":"repo:1","resource_role":"source"},{"branch_name":"main","recovery_state":"locked","repository_key":"repo:2","resource_role":"destination"}],"state":"PENDING"},"created_at_utc":"2026-12-11T00:00:00.000000Z","envelope_version":4,"event_type":"operation_created","idempotency_key":"key-1","metadata":{},"operation_id":"00000000-0000-0000-0000-000000000001","sequence_no":1,"stage":""}'
        self.assertEqual(canonical_envelope_v4(created), expected_v4)
        self.assertEqual(parse_canonical_envelope_v4(expected_v4), created)


    def test_non_metadata_text_fields_enforce_character_and_utf8_limits(self):
        initial, events = happy_path()
        base = events[0]
        with self.assertRaisesRegex(EventContractError, "operation_id melampaui"):
            EventEnvelope("x" * 257, 1, "key", "operation_created", "", STAMP,
                          initial, initial)
        with self.assertRaisesRegex(EventContractError, "idempotency_key melampaui"):
            EventEnvelope(base.operation_id, 1, "k" * 257, "operation_created", "",
                          STAMP, initial, initial)
        with self.assertRaisesRegex(EventContractError, "stage melampaui"):
            EventEnvelope(base.operation_id, 2, "key", "lease_acquired", "s" * 129,
                          STAMP, initial, initial, metadata=(("lease_id", "L"),))
        with self.assertRaisesRegex(EventContractError, "last_stage melampaui"):
            OperationSnapshot("PENDING", "not_started", "s" * 129, initial.resources)
        with self.assertRaisesRegex(EventContractError, "repository_key melampaui"):
            ResourceSnapshot("r" * 257, "main", "source", "locked")
        with self.assertRaisesRegex(EventContractError, "branch_name melampaui"):
            ResourceSnapshot("repo", "b" * 257, "source", "locked")
        with self.assertRaisesRegex(EventContractError, "UTF-8 valid"):
            ResourceSnapshot("\ud800", "main", "source", "locked")

    def test_resource_count_limit_is_enforced(self):
        too_many = tuple(
            ResourceSnapshot(f"repo:{i:02d}", "main", "other", "locked")
            for i in range(MAX_RESOURCES_PER_OPERATION + 1)
        )
        with self.assertRaisesRegex(EventContractError, "Jumlah resource"):
            OperationSnapshot("PENDING", "not_started", "", too_many)

    def test_envelope_canonical_byte_limit_is_enforced(self):
        huge_resources = tuple(
            ResourceSnapshot("😀" * 256, f"b{i:02d}-" + "😀" * 250, "other", "locked")
            for i in range(MAX_RESOURCES_PER_OPERATION)
        )
        huge_snapshot = OperationSnapshot("PENDING", "not_started", "", huge_resources)
        with self.assertRaisesRegex(EventContractError, "Envelope melampaui"):
            EventEnvelope("op", 1, "key", "operation_created", "", STAMP,
                          huge_snapshot, huge_snapshot)

    def test_parser_rejects_oversized_payload_before_json_decode(self):
        payload = " " * (MAX_ENVELOPE_CANONICAL_BYTES + 1)
        with self.assertRaisesRegex(EventContractError, "melampaui batas ukuran"):
            parse_canonical_envelope(payload)

    def test_parser_rejects_excessive_nesting_and_handles_escaped_quotes(self):
        depth = MAX_JSON_NESTING_DEPTH + 1
        payload = "[" * depth + "0" + "]" * depth
        with self.assertRaisesRegex(EventContractError, "batas nesting"):
            parse_canonical_envelope(payload)
        initial, events = happy_path()
        special_lease = 'quote:" slash:\\ and []{}'
        leased = snap("LEASED", "not_started", "lease")
        escaped = event(2, "lease_acquired", initial, leased,
                        (("lease_id", special_lease),), "lease")
        encoded = canonical_envelope(escaped)
        self.assertEqual(parse_canonical_envelope(encoded), escaped)

    def test_parser_rejects_invalid_utf8_surrogate_and_malformed_deep_json(self):
        initial, events = happy_path()
        invalid_scalar = canonical_envelope(events[0]).replace(
            events[0].operation_id, "\ud800"
        )
        with self.assertRaisesRegex(EventContractError, "UTF-8 valid"):
            parse_canonical_envelope(invalid_scalar)
        with self.assertRaises(EventContractError):
            parse_canonical_envelope('{"x":')


    def test_replay_accepts_exact_event_count_limit_and_rejects_one_over(self):
        initial, events = happy_path()
        with patch("engine_v9.recovery_event_v5.MAX_REPLAY_EVENTS", len(events)):
            result = replay_events(initial, events)
            self.assertEqual(result.event_count, len(events))
        pulled = []
        def over_limit():
            for item in events + [events[-1]]:
                pulled.append(item)
                yield item
        with patch("engine_v9.recovery_event_v5.MAX_REPLAY_EVENTS", len(events)):
            with self.assertRaisesRegex(EventContractError, "melampaui batas replay"):
                replay_events(initial, over_limit())
        self.assertEqual(len(pulled), len(events) + 1)

    def test_replay_accepts_exact_total_bytes_and_rejects_one_byte_over(self):
        initial, events = happy_path()
        total = sum(len(canonical_envelope(item).encode("utf-8")) for item in events)
        with patch("engine_v9.recovery_event_v5.MAX_REPLAY_CANONICAL_BYTES", total):
            self.assertEqual(replay_events(initial, events).event_count, len(events))
        with patch("engine_v9.recovery_event_v5.MAX_REPLAY_CANONICAL_BYTES", total - 1):
            with self.assertRaisesRegex(EventContractError, "Total canonical bytes"):
                replay_events(initial, events)

    def test_replay_expected_event_count_detects_truncated_stream(self):
        initial, events = happy_path()
        self.assertEqual(
            replay_events(initial, events, expected_event_count=4).event_count, 4
        )
        with self.assertRaisesRegex(EventContractError, "terpotong"):
            replay_events(initial, events[:3], expected_event_count=4)

    def test_replay_generator_failure_is_fail_closed(self):
        initial, events = happy_path()
        def interrupted():
            yield events[0]
            yield events[1]
            raise OSError("simulated truncated stream")
        with self.assertRaisesRegex(EventContractError, "iterator gagal"):
            replay_events(initial, interrupted())

    def test_replay_rejects_event_count_above_configured_limit(self):
        initial, events = happy_path()
        with patch("engine_v9.recovery_event_v5.MAX_REPLAY_EVENTS", 3):
            with self.assertRaisesRegex(EventContractError, "expected_event_count"):
                replay_events(initial, events, expected_event_count=4)

    def test_sequence_number_has_explicit_upper_bound(self):
        initial, events = happy_path()
        base = events[0]
        with self.assertRaisesRegex(EventContractError, "antara 1 dan"):
            EventEnvelope(
                operation_id=base.operation_id, sequence_no=MAX_REPLAY_EVENTS + 1,
                idempotency_key="too-large-sequence", event_type="operation_created",
                stage="", created_at_utc=STAMP, before=initial, after=initial,
            )
        with self.assertRaisesRegex(EventContractError, "antara 1 dan"):
            parse_canonical_envelope(
                canonical_envelope(base).replace('"sequence_no":1',
                    '"sequence_no":' + str(MAX_REPLAY_EVENTS + 1), 1)
            )

    def test_expected_event_count_rejects_integer_subclass(self):
        initial, events = happy_path()
        class IntSubclass(int):
            pass
        with self.assertRaisesRegex(EventContractError, "integer positif"):
            replay_events(initial, events, expected_event_count=IntSubclass(4))

    def test_parser_rejects_malformed_escapes_and_unescaped_controls(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        malformed_escape = encoded.replace('"operation_id":"', '"operation_id":"\\q', 1)
        malformed_hex = encoded.replace('"operation_id":"', '"operation_id":"\\x01', 1)
        malformed_unicode_escape = encoded.replace('"operation_id":"', '"operation_id":"\\u12G4', 1)
        for malformed in (malformed_escape, malformed_hex, malformed_unicode_escape):
            with self.subTest(malformed=malformed[-80:]):
                with self.assertRaises(EventContractError):
                    parse_canonical_envelope(malformed)
        unescaped = encoded.replace('"operation_id":"', '"operation_id":"bad' + chr(1), 1)
        with self.assertRaisesRegex(EventContractError, "karakter kontrol"):
            parse_canonical_envelope(unescaped)

    def test_parser_rejects_unbalanced_delimiters_before_json_decode(self):
        for malformed in ('}', '{"x":1', '[]]'):
            with self.subTest(malformed=malformed):
                with self.assertRaisesRegex(EventContractError, "delimiter"):
                    parse_canonical_envelope(malformed)

    def test_parser_accepts_exact_nesting_limit(self):
        from engine_v9.recovery_event_v5 import _validate_json_nesting
        payload = "[" * MAX_JSON_NESTING_DEPTH + "0" + "]" * MAX_JSON_NESTING_DEPTH
        _validate_json_nesting(payload)
        too_deep = "[" * (MAX_JSON_NESTING_DEPTH + 1) + "0" + "]" * (MAX_JSON_NESTING_DEPTH + 1)
        with self.assertRaisesRegex(EventContractError, "batas nesting"):
            _validate_json_nesting(too_deep)

    def test_replay_expected_event_count_must_be_positive_integer(self):
        initial, events = happy_path()
        for invalid in (0, -1, True, 1.5, "4"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(EventContractError, "integer positif"):
                    replay_events(initial, events, expected_event_count=invalid)


    def test_replay_accepts_non_repeatable_single_pass_iterable(self):
        initial, events = happy_path()

        class SinglePass:
            def __init__(self, values):
                self.values = values
                self.iter_calls = 0

            def __iter__(self):
                self.iter_calls += 1
                if self.iter_calls > 1:
                    raise AssertionError("iterable dibaca lebih dari sekali")
                return iter(self.values)

        stream = SinglePass(events)
        result = replay_events(initial, stream, expected_event_count=4)
        self.assertEqual(result.event_count, 4)
        self.assertEqual(stream.iter_calls, 1)

    def test_replay_rejects_current_snapshot_with_untrusted_equality(self):
        initial, events = happy_path()

        class HostileSnapshot(OperationSnapshot):
            def __eq__(self, other):
                raise RuntimeError("equality must not run")

        hostile = HostileSnapshot(
            state="SUCCEEDED", remote_outcome="known", last_stage="complete",
            resources=events[-1].after.resources,
        )
        with self.assertRaisesRegex(EventContractError, "Current snapshot"):
            replay_events(initial, events, current=hostile)

    def test_replay_rejects_event_subclass_before_custom_equality(self):
        initial, events = happy_path()

        class HostileEvent(EventEnvelope):
            def __eq__(self, other):
                raise RuntimeError("equality must not run")

        original = events[0]
        hostile = HostileEvent(
            operation_id=original.operation_id,
            sequence_no=original.sequence_no,
            idempotency_key=original.idempotency_key,
            event_type=original.event_type,
            stage=original.stage,
            created_at_utc=original.created_at_utc,
            before=original.before,
            after=original.after,
            metadata=original.metadata,
        )
        with self.assertRaisesRegex(EventContractError, "konkret"):
            replay_events(initial, [hostile])

    def test_replay_rejects_initial_snapshot_subclass(self):
        initial, events = happy_path()

        class HostileSnapshot(OperationSnapshot):
            def __eq__(self, other):
                raise RuntimeError("equality must not run")

        hostile = HostileSnapshot(
            state=initial.state, remote_outcome=initial.remote_outcome,
            last_stage=initial.last_stage, resources=initial.resources,
        )
        with self.assertRaisesRegex(EventContractError, "Initial snapshot"):
            replay_events(hostile, events)

    def test_replay_rejects_extreme_sequence_number_at_envelope_boundary(self):
        initial, events = happy_path()
        with self.assertRaisesRegex(EventContractError, "antara 1 dan"):
            EventEnvelope(
                operation_id=events[0].operation_id,
                sequence_no=10 ** 1000,
                idempotency_key="extreme-sequence",
                event_type="operation_created", stage="", created_at_utc=STAMP,
                before=initial, after=initial, metadata=(),
            )

    def test_replay_current_mismatch_does_not_mutate_snapshots(self):
        initial, events = happy_path()
        before_state = initial.state
        before_after_state = events[-1].after.state
        stale = snap("QUARANTINED", "unknown", "stale", "quarantined")
        with self.assertRaisesRegex(EventContractError, "read-only mismatch"):
            replay_events(initial, events, current=stale)
        self.assertEqual(initial.state, before_state)
        self.assertEqual(events[-1].after.state, before_after_state)


    def test_parser_rejects_duplicate_top_level_json_keys(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        duplicated = encoded.replace('"operation_id":', '"operation_id":"shadow","operation_id":', 1)
        with self.assertRaisesRegex(EventContractError, "Duplicate JSON key"):
            parse_canonical_envelope(duplicated)

    def test_parser_rejects_duplicate_nested_json_keys(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        duplicated = encoded.replace('"repository_key":', '"repository_key":"shadow","repository_key":', 1)
        with self.assertRaisesRegex(EventContractError, "Duplicate JSON key"):
            parse_canonical_envelope(duplicated)

    def test_parser_rejects_nonstandard_json_constants(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                altered = encoded.replace('"sequence_no":1', '"sequence_no":' + constant, 1)
                with self.assertRaisesRegex(EventContractError, "non-standard"):
                    parse_canonical_envelope(altered)

    def test_parser_rejects_oversized_json_integer_cleanly(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        altered = encoded.replace('"sequence_no":1', '"sequence_no":' + ("9" * 5000), 1)
        with self.assertRaises(EventContractError):
            parse_canonical_envelope(altered)

    def test_parser_rejects_escaped_unpaired_surrogate(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        altered = encoded.replace('"operation_id":', '"operation_id":"\\\ud800-shadow","operation_id":', 1)
        with self.assertRaises(EventContractError):
            parse_canonical_envelope(altered)

    def test_canonical_unicode_escape_round_trip_is_stable(self):
        resources = (
            ResourceSnapshot("仓库🚀", "分支/测试", "source", "locked"),
            ResourceSnapshot("資料庫", "feature/é", "destination", "locked"),
        )
        initial = OperationSnapshot("PENDING", "not_started", "", resources)
        created = EventEnvelope(
            operation_id="操作-α", sequence_no=1, idempotency_key="ключ-🔑",
            event_type="operation_created", stage="", created_at_utc=STAMP,
            before=initial, after=initial, metadata=(),
        )
        encoded = canonical_envelope(created)
        restored = parse_canonical_envelope(encoded)
        self.assertEqual(restored, created)
        self.assertEqual(canonical_envelope(restored), encoded)

    def test_envelope_version_requires_exact_integer_type(self):
        initial, events = happy_path()
        base = events[0]
        for invalid in (5.0, True, "5"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(EventContractError, "integer tepat v5"):
                    EventEnvelope(
                        operation_id=base.operation_id, sequence_no=1,
                        idempotency_key=base.idempotency_key, event_type=base.event_type,
                        stage=base.stage, created_at_utc=base.created_at_utc,
                        before=base.before, after=base.after, metadata=base.metadata,
                        envelope_version=invalid,
                    )

    def test_sequence_number_rejects_float_and_boolean(self):
        initial, events = happy_path()
        base = events[0]
        for invalid in (1.0, True):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(EventContractError, "sequence_no harus integer"):
                    EventEnvelope(
                        operation_id=base.operation_id, sequence_no=invalid,
                        idempotency_key=base.idempotency_key, event_type=base.event_type,
                        stage=base.stage, created_at_utc=base.created_at_utc,
                        before=base.before, after=base.after, metadata=base.metadata,
                    )

    def test_parser_rejects_float_and_boolean_sequence_numbers(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        for replacement in ("1.0", "true"):
            with self.subTest(replacement=replacement):
                altered = encoded.replace('"sequence_no":1', '"sequence_no":' + replacement, 1)
                with self.assertRaisesRegex(EventContractError, "sequence_no harus integer"):
                    parse_canonical_envelope(altered)

    def test_identifier_control_characters_are_rejected(self):
        initial, events = happy_path()
        for field, value in (
            ("operation_id", "op\x00id"),
            ("idempotency_key", "key\x7f"),
            ("stage", "copy\x1b"),
            ("repository_key", "repo\x85"),
            ("branch_name", "branch\nname"),
        ):
            with self.subTest(field=field):
                if field in {"repository_key", "branch_name"}:
                    resources = dict(repository_key="repo", branch_name="main",
                                     resource_role="source", recovery_state="locked")
                    resources[field] = value
                    with self.assertRaisesRegex(EventContractError, "karakter kontrol"):
                        ResourceSnapshot(**resources)
                    continue
                args = dict(
                    operation_id=events[0].operation_id, sequence_no=1,
                    idempotency_key=events[0].idempotency_key, event_type="operation_created",
                    stage="", created_at_utc=STAMP, before=initial, after=initial, metadata=(),
                )
                args[field] = value
                with self.assertRaisesRegex(EventContractError, "karakter kontrol"):
                    EventEnvelope(**args)

    def test_combining_marks_and_non_bmp_unicode_are_preserved(self):
        decomposed = "e\u0301"
        rocket = "🚀"
        resources = (
            ResourceSnapshot("repo-" + decomposed, "branch-" + rocket, "source", "locked"),
            ResourceSnapshot("repo-z", "branch-z", "destination", "locked"),
        )
        initial = OperationSnapshot("PENDING", "not_started", "", resources)
        created = EventEnvelope(
            operation_id="op-" + decomposed + rocket, sequence_no=1,
            idempotency_key="key-" + rocket, event_type="operation_created",
            stage="", created_at_utc=STAMP, before=initial, after=initial, metadata=(),
        )
        encoded = canonical_envelope(created)
        restored = parse_canonical_envelope(encoded)
        self.assertEqual(restored, created)
        self.assertIn(decomposed, encoded)
        self.assertIn(rocket, encoded)

    def test_parser_rejects_escaped_non_ascii_when_literal_unicode_is_canonical(self):
        resources = (
            ResourceSnapshot("repo-z", "main", "destination", "locked"),
            ResourceSnapshot("仓库", "main", "source", "locked"),
        )
        snapshot = OperationSnapshot("PENDING", "not_started", "", resources)
        event_with_unicode = EventEnvelope(
            operation_id="操作", sequence_no=1, idempotency_key="key",
            event_type="operation_created", stage="", created_at_utc=STAMP,
            before=snapshot, after=snapshot, metadata=(),
        )
        canonical = canonical_envelope(event_with_unicode)
        escaped = canonical.replace("仓库", "\\u4ed3\\u5e93")
        self.assertNotEqual(canonical, escaped)
        self.assertEqual(parse_canonical_envelope(canonical), event_with_unicode)
        with self.assertRaisesRegex(EventContractError, "bukan representasi kanonis"):
            parse_canonical_envelope(escaped)

    def test_parser_preserves_json_escaped_control_in_metadata_summary(self):
        initial, events = happy_path()
        base = events[-1]
        event_with_line_break = EventEnvelope(
            operation_id=base.operation_id, sequence_no=4,
            idempotency_key="linebreak-summary", event_type="terminal_result",
            stage="complete", created_at_utc=STAMP, before=base.before,
            after=base.after, metadata=(("status", "SUCCESS"), ("summary", "line1\nline2")),
        )
        encoded = canonical_envelope(event_with_line_break)
        self.assertIn("\\n", encoded)
        self.assertEqual(parse_canonical_envelope(encoded), event_with_line_break)

    def test_replay_result_is_identical_for_list_tuple_and_generator(self):
        initial, events = happy_path()
        from_list = replay_events(initial, events, expected_event_count=len(events))
        from_tuple = replay_events(initial, tuple(events), expected_event_count=len(events))
        from_generator = replay_events(initial, (item for item in events),
                                       expected_event_count=len(events))
        self.assertEqual(from_list, from_tuple)
        self.assertEqual(from_list, from_generator)


    def test_nested_objects_require_exact_keys_at_every_level(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        cases = (
            encoded.replace('"before":{', '"before":{"extra":"x",', 1),
            encoded.replace('"resources":[{', '"resources":[{"extra":"x",', 1),
            encoded.replace('"after":{', '"after":{"extra":"x",', 1),
        )
        for altered in cases:
            with self.subTest(payload=altered[:80]):
                with self.assertRaises(EventContractError):
                    parse_canonical_envelope(altered)

    def test_metadata_rejects_empty_whitespace_control_and_surrogate_identifiers(self):
        initial = snap()
        invalid_values = ("", "   ", "lease\n1", "\ud800")
        for value in invalid_values:
            with self.subTest(value=repr(value)):
                with self.assertRaises(EventContractError):
                    event(2, "lease_acquired", initial, snap("LEASED", "not_started", "lease"),
                          (("lease_id", value),), "lease")

    def test_metadata_summary_allows_empty_and_json_control_characters_round_trip(self):
        initial, events = happy_path()
        for summary in ("", "".join(chr(i) for i in range(0x20)), "e\u0301🚀\\\\\\\""):
            terminal = EventEnvelope(
                operation_id=events[-1].operation_id, sequence_no=4,
                idempotency_key="summary-" + str(len(summary)), event_type="terminal_result",
                stage="complete", created_at_utc=STAMP, before=events[-1].before,
                after=events[-1].after,
                metadata=(("status", "SUCCESS"), ("summary", summary)),
            )
            encoded = canonical_envelope(terminal)
            restored = parse_canonical_envelope(encoded)
            self.assertEqual(restored, terminal)
            self.assertEqual(canonical_envelope(restored), encoded)

    def test_parser_integer_digit_limit_is_explicit_and_interpreter_independent(self):
        initial, events = happy_path()
        encoded = canonical_envelope(events[0])
        for digits in ("9" * 10, "9" * 11, "9" * 5000):
            altered = encoded.replace('"sequence_no":1', '"sequence_no":' + digits, 1)
            with self.subTest(digit_count=len(digits)):
                with self.assertRaises(EventContractError):
                    parse_canonical_envelope(altered)

    def test_deterministic_mutation_corpus_parser_never_accepts_noncanonical_variants(self):
        initial, events = happy_path()
        canonical = canonical_envelope(events[0])
        rng = random.Random(104)
        mutations = []
        for _ in range(80):
            index = rng.randrange(len(canonical))
            replacement = rng.choice(("{", "}", "[", "]", "\\", '"', "x", " "))
            mutations.append(canonical[:index] + replacement + canonical[index + 1:])
        for index, altered in enumerate(mutations):
            with self.subTest(case=index):
                try:
                    parsed = parse_canonical_envelope(altered)
                except EventContractError:
                    continue
                self.assertEqual(canonical_envelope(parsed), altered)

    def test_timestamp_canonical_boundaries_and_leap_second_policy(self):
        initial = snap()
        valid = (
            "0001-01-01T00:00:00.000000Z",
            "2000-02-29T23:59:59.999999Z",
            "9999-12-31T23:59:59.999999Z",
        )
        for stamp in valid:
            with self.subTest(stamp=stamp):
                value = event(1, "operation_created", initial, initial)
                candidate = EventEnvelope(
                    value.operation_id, value.sequence_no, value.idempotency_key,
                    value.event_type, value.stage, stamp, value.before, value.after,
                    value.metadata,
                )
                self.assertEqual(parse_canonical_envelope(canonical_envelope(candidate)), candidate)

        invalid = (
            "0000-01-01T00:00:00.000000Z",
            "1900-02-29T00:00:00.000000Z",
            "2024-02-30T00:00:00.000000Z",
            "2024-01-01T00:00:60.000000Z",
            "2024-01-01T00:00:00.000000+00:00",
            "2024-01-01T01:00:00.000000+01:00",
            "2024-01-01T00:00:00Z",
            "2024-01-01T00:00:00.000Z",
            "2024-01-01T00:00:00.0000000Z",
        )
        for stamp in invalid:
            with self.subTest(stamp=stamp):
                with self.assertRaises(EventContractError):
                    value = event(1, "operation_created", initial, initial)
                    EventEnvelope(
                        value.operation_id, value.sequence_no, value.idempotency_key,
                        value.event_type, value.stage, stamp, value.before, value.after,
                        value.metadata,
                    )

    def test_equal_timestamps_are_allowed_but_backward_timestamp_is_rejected(self):
        initial, events = happy_path()
        equal_time = [
            EventEnvelope(
                e.operation_id, e.sequence_no, e.idempotency_key, e.event_type,
                e.stage, STAMP, e.before, e.after, e.metadata,
            ) for e in events
        ]
        self.assertEqual(replay_events(initial, equal_time).event_count, 4)

        earlier = "2026-12-10T23:59:59.999999Z"
        backwards = list(equal_time)
        last = backwards[-1]
        backwards[-1] = EventEnvelope(
            last.operation_id, last.sequence_no, last.idempotency_key,
            last.event_type, last.stage, earlier, last.before, last.after,
            last.metadata,
        )
        with self.assertRaisesRegex(EventContractError, "Timestamp"):
            replay_events(initial, backwards)

    def test_all_event_types_round_trip_through_canonical_parser(self):
        initial, normal = happy_path()
        pre_failed = snap("FAILED", "not_started", "preflight", "reconciled")
        pre_exception = event(
            2, "workflow_exception", initial, pre_failed,
            (("exception_type", "OSError"), ("phase", "pre_mutation")),
            "preflight",
        )
        started = normal[2].after
        post_quarantined = snap("QUARANTINED", "unknown", "copy", "quarantined")
        post_exception = event(
            4, "workflow_exception", started, post_quarantined,
            (("exception_type", "OSError"), ("phase", "post_mutation")),
            "copy",
        )
        corpus = normal + [pre_exception, post_exception]
        event_types = {e.event_type for e in corpus}
        self.assertEqual(event_types, {
            "operation_created", "lease_acquired", "mutation_boundary",
            "terminal_result", "workflow_exception",
        })
        for original in corpus:
            with self.subTest(event_type=original.event_type, seq=original.sequence_no):
                encoded = canonical_envelope(original)
                decoded = parse_canonical_envelope(encoded)
                self.assertEqual(decoded, original)
                self.assertEqual(canonical_envelope(decoded), encoded)
        self.assertEqual(replay_events(initial, normal).event_count, len(normal))
        self.assertEqual(replay_events(initial, [normal[0], pre_exception]).snapshot, pre_failed)
        self.assertEqual(replay_events(initial, normal[:3] + [post_exception]).snapshot, post_quarantined)

    def test_semantic_events_reject_unintended_snapshot_field_drift(self):
        initial, events = happy_path()
        leased = events[1]
        drifted_lease = snap("LEASED", "unknown", "lease")
        bad_lease = event(2, "lease_acquired", initial, drifted_lease,
                          (("lease_id", "lease-1"),), "lease")
        with self.assertRaises(EventContractError):
            replay_events(initial, [events[0], bad_lease])

        mutating = events[2]
        drifted_mutation = OperationSnapshot(
            "MUTATION_STARTED", "unknown", "unexpected_stage",
            tuple(ResourceSnapshot(r.repository_key, r.branch_name, r.resource_role, "quarantined")
                  for r in mutating.before.resources),
        )
        bad_boundary = event(3, "mutation_boundary", leased.after, drifted_mutation,
                             (("lease_id", "lease-1"), ("stage", "copy")), "copy")
        with self.assertRaises(EventContractError):
            replay_events(initial, [events[0], events[1], bad_boundary])



    def test_mutation_boundary_must_reuse_acquired_lease_identity(self):
        initial, events = happy_path()
        mismatched = event(
            3, "mutation_boundary", events[1].after, events[2].after,
            (("lease_id", "lease-from-another-owner"), ("stage", "copy")), "copy",
        )
        with self.assertRaisesRegex(EventContractError, "lease_id.*tidak cocok"):
            replay_events(initial, [events[0], events[1], mismatched])

    def test_idempotency_key_is_unique_within_operation_stream(self):
        initial, events = happy_path()
        duplicate = EventEnvelope(
            operation_id=events[2].operation_id, sequence_no=3,
            idempotency_key=events[1].idempotency_key,
            event_type="mutation_boundary", stage="copy",
            created_at_utc=STAMP, before=events[2].before, after=events[2].after,
            metadata=(("lease_id", "lease-1"), ("stage", "copy")),
        )
        with self.assertRaisesRegex(EventContractError, "Duplikasi event/idempotency"):
            replay_events(initial, [events[0], events[1], duplicate])

    def test_duplicate_sequence_is_rejected_even_when_idempotency_key_differs(self):
        initial, events = happy_path()
        duplicate_sequence = EventEnvelope(
            operation_id=events[2].operation_id, sequence_no=2,
            idempotency_key="different-idempotency-key",
            event_type="mutation_boundary", stage="copy",
            created_at_utc=STAMP, before=events[2].before, after=events[2].after,
            metadata=(("lease_id", "lease-1"), ("stage", "copy")),
        )
        with self.assertRaisesRegex(EventContractError, "Sequence"):
            replay_events(initial, [events[0], events[1], duplicate_sequence])

    def test_stream_cannot_continue_after_success_terminal_state(self):
        initial, events = happy_path()
        terminal = events[-1]
        continuation = EventEnvelope(
            operation_id=terminal.operation_id, sequence_no=5,
            idempotency_key="after-terminal", event_type="terminal_result",
            stage="again", created_at_utc=STAMP,
            before=terminal.after, after=terminal.after,
            metadata=(("status", "SUCCESS"), ("summary", "duplicate terminal")),
        )
        with self.assertRaisesRegex(EventContractError, "setelah terminal"):
            replay_events(initial, events + [continuation])

    def test_stream_cannot_continue_after_reconciliation_terminal_state(self):
        initial, events = happy_path()
        quarantined = snap("QUARANTINED", "unknown", "copy", "quarantined")
        post_exception = event(
            4, "workflow_exception", events[2].after, quarantined,
            (("exception_type", "OSError"), ("phase", "post_mutation")), "copy",
        )
        reconciled = snap("RECONCILED", "known", "reconcile", "reconciled")
        terminal = event(
            5, "terminal_result", quarantined, reconciled,
            (("status", "RECONCILED"), ("summary", "resolved")), "reconcile",
        )
        continuation = EventEnvelope(
            operation_id=terminal.operation_id, sequence_no=6,
            idempotency_key="after-reconcile", event_type="terminal_result",
            stage="again", created_at_utc=STAMP,
            before=reconciled, after=reconciled,
            metadata=(("status", "RECONCILED"), ("summary", "again")),
        )
        with self.assertRaisesRegex(EventContractError, "setelah terminal"):
            replay_events(initial, [events[0], events[1], events[2],
                                    post_exception, terminal, continuation])


    def test_operation_id_cannot_change_inside_one_stream(self):
        initial, events = happy_path()
        base = events[1]
        foreign_operation = EventEnvelope(
            operation_id="00000000-0000-0000-0000-000000000099",
            sequence_no=3, idempotency_key="foreign-operation-key",
            event_type="mutation_boundary", stage="copy",
            created_at_utc=STAMP, before=events[2].before,
            after=events[2].after,
            metadata=(("lease_id", "lease-1"), ("stage", "copy")),
        )
        with self.assertRaisesRegex(EventContractError, "operation_id berubah"):
            replay_events(initial, [events[0], base, foreign_operation])

    def test_same_idempotency_key_is_allowed_in_distinct_operation_streams(self):
        first = snap()
        second = snap()
        first_event = EventEnvelope(
            operation_id="operation-A", sequence_no=1,
            idempotency_key="same-client-key", event_type="operation_created",
            stage="", created_at_utc=STAMP, before=first, after=first, metadata=(),
        )
        second_event = EventEnvelope(
            operation_id="operation-B", sequence_no=1,
            idempotency_key="same-client-key", event_type="operation_created",
            stage="", created_at_utc=STAMP, before=second, after=second, metadata=(),
        )
        self.assertEqual(replay_events(first, [first_event]).event_count, 1)
        self.assertEqual(replay_events(second, [second_event]).event_count, 1)

    def test_one_lease_identity_is_preserved_across_multiple_mutation_stages(self):
        initial, events = happy_path()
        second_boundary = event(
            4, "mutation_boundary", events[2].after,
            snap("MUTATION_STARTED", "unknown", "verify", "quarantined"),
            (("lease_id", "lease-1"), ("stage", "verify")), "verify",
        )
        terminal = event(
            5, "terminal_result", second_boundary.after,
            snap("SUCCEEDED", "known", "complete", "reconciled"),
            (("status", "SUCCESS"), ("summary", "verified")), "complete",
        )
        result = replay_events(initial, [events[0], events[1], events[2],
                                         second_boundary, terminal],
                               expected_event_count=5)
        self.assertEqual(result.snapshot, terminal.after)

    def test_nonterminal_prefix_is_valid_without_manifest_but_truncation_with_manifest_fails(self):
        initial, events = happy_path()
        prefix = events[:3]
        result = replay_events(initial, prefix)
        self.assertEqual(result.event_count, 3)
        self.assertEqual(result.snapshot.state, "MUTATION_STARTED")
        with self.assertRaisesRegex(EventContractError, "Stream replay terpotong"):
            replay_events(initial, prefix, expected_event_count=len(events))

    def test_terminal_operation_outcomes_require_all_resources_reconciled(self):
        initial, events = happy_path()
        before = events[2].after
        for status, state in (
            ("SUCCEEDED", "SUCCEEDED"),
            ("FAILED", "FAILED"),
            ("CANCELLED", "CANCELLED"),
            ("PARTIAL", "PARTIAL"),
        ):
            with self.subTest(status=status):
                invalid_after = snap(state, "known", "terminal", "quarantined")
                invalid_terminal = event(
                    4, "terminal_result", before, invalid_after,
                    (("status", status), ("summary", "bad resource lifecycle")),
                    "terminal",
                )
                with self.assertRaisesRegex(EventContractError, "merekonsiliasi"):
                    replay_events(initial, events[:3] + [invalid_terminal])

    def test_reconciliation_terminal_requires_every_resource_reconciled(self):
        initial, events = happy_path()
        quarantined = snap("QUARANTINED", "unknown", "copy", "quarantined")
        post_exception = event(
            4, "workflow_exception", events[2].after, quarantined,
            (("exception_type", "OSError"), ("phase", "post_mutation")), "copy",
        )
        partially_reconciled = OperationSnapshot(
            "RECONCILED", "known", "reconcile",
            (
                ResourceSnapshot("repo:1", "main", "source", "reconciled"),
                ResourceSnapshot("repo:2", "main", "destination", "quarantined"),
            ),
        )
        bad_terminal = event(
            5, "terminal_result", quarantined, partially_reconciled,
            (("status", "RECONCILED"), ("summary", "only one resource reconciled")),
            "reconcile",
        )
        with self.assertRaisesRegex(EventContractError, "resource reconciled"):
            replay_events(initial, [events[0], events[1], events[2],
                                    post_exception, bad_terminal])

if __name__ == "__main__":
    unittest.main()
