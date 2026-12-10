"""Uji kontrak event v4 terisolasi; tidak membuat atau membuka database."""
import unittest
from dataclasses import FrozenInstanceError

from engine_v9.recovery_event_v4 import (
    EventContractError, EventEnvelope, OperationSnapshot, ResourceSnapshot,
    canonical_envelope, replay_events,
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


class RecoveryEventV4Tests(unittest.TestCase):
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
        with self.assertRaisesRegex(EventContractError, "dikar antina".replace(" ", "")):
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


if __name__ == "__main__":
    unittest.main()
