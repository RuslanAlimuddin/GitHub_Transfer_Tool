# Checkpoint 96 — v5 status consistency, golden serialization, and version compatibility

## 1. Scope and safety boundary

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Scope: isolated candidate `engine_v9/recovery_event_v5.py` and its unit tests.
- The v4 implementation is read-only in this checkpoint and was not edited.
- No SQLite journal v3, database, workflow production, V8, main, transport, mutative recovery, or worker force-kill changes.

## 2. Source findings and implementation

### F-96-01 — terminal status metadata could contradict the resulting state

Before this checkpoint, `terminal_result.metadata.status` was only checked to be a string. For example, a `status="FAILED"` could accompany `after.state="SUCCEEDED"` and pass the metadata shape check.

Implemented in v5:
- Explicit status-to-state mapping.
- Historical `SUCCESS` alias maps only to `SUCCEEDED`.
- `SUCCEEDED`, `FAILED`, `CANCELLED`, `PARTIAL`, `UNCERTAIN`, `QUARANTINED`, and `RECONCILED` map to the identically named state.
- Unknown status values and any mapped-state mismatch are rejected.
- The status consistency check runs before the remaining event-specific lifecycle checks.

Decision: keep the legacy `SUCCESS` spelling as a deliberate compatibility alias, not as a general fuzzy or case-insensitive parser. Future status changes require an explicit mapping and tests.

### F-96-02 — golden canonical serialization

Added deterministic golden-string assertions for an `operation_created` envelope:
- v4 golden output locks the existing version-4 representation.
- v5 golden output locks the version-5 representation.
- The fixtures include stable nested field ordering, compact separators, UTF-8 JSON behavior, timestamp, metadata shape, and envelope version.

These are inline immutable golden strings in the tests; they are not runtime fixture files and do not introduce external fixture loading.

### F-96-03 — reader compatibility boundary

Added cross-version tests:
- v4 reader rejects an envelope with version 5.
- v5 reader rejects an envelope with version 4.
- Both canonical-string parsers reject the opposite version as well.
- v4 golden serialization remains unchanged.

No v4 source code was modified. Compatibility is intentionally rejection-based; no implicit v4-to-v5 conversion exists.

## 3. Test additions

Added deterministic tests for:
- status/state mismatch (including unknown status);
- valid `SUCCESS` alias to `SUCCEEDED`;
- exact `PARTIAL` mapping;
- v5 canonical golden serialization;
- v4 canonical golden serialization unchanged;
- dictionary and canonical-string cross-version rejection.

No property-based random test dependency was introduced. Existing deterministic v5 tests remain in place.

## 4. Durable adapter — design only, not implemented

A future adapter should be a separate version-aware persistence boundary, not a modification of SQLite journal v3 in this checkpoint.

Minimum transaction contract proposed:
1. Parse and validate the envelope using the parser for its declared version; unknown versions fail closed.
2. Within one database transaction, enforce unique `(operation_id, sequence_no)` and unique `(operation_id, idempotency_key)`.
3. Append only when the expected predecessor sequence/snapshot matches; concurrent writers must serialize per operation or use compare-and-swap on the expected sequence.
4. Commit the event and the updated projection/snapshot atomically, or keep the projection rebuildable from the immutable event stream.
5. On duplicate idempotency key, compare the canonical payload: identical retry may return the prior result; different payload is a conflict, never overwrite.
6. Replay and diagnostics remain read-only. Recovery/mutation must be a separate explicitly authorized workflow.
7. Treat remote side effects as at-least-once/uncertain unless the remote service itself provides idempotency. A local transaction cannot prove exactly-once remote mutation.
8. Optional hash chaining can detect accidental stream alteration; authenticity requires separately managed signatures/keys and is not provided by hashing alone.

Important: these are design prerequisites only. No adapter, schema, migration, uniqueness index, or database write path was created.

## 5. CI evidence

- Prior baseline CI Run [48657788493](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48657788493) was rechecked: both Ubuntu and Windows jobs completed successfully, including compile and full V9 suite. This run tested source commit `bf6f41ebebb8350d49b89fe6614fc084c78cb721`.
- The first Checkpoint 96 source+test commit `7f0b266bd9db7773be1c5865a8f66a08a5e5b6f0` triggered Run [48658861709](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48658861709); both platform jobs ultimately completed successfully.
- The final Checkpoint 96 code/test commit is `693d6a2f8380ba1ad6f31d6a7ff4f06f98ecf71b`. Run [48658971804](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48658971804) completed successfully on Ubuntu and Windows.
- Both jobs completed `python -m compileall -q engine_v9 tests` and the complete V9 suite.
- Exact test results from run logs: Ubuntu `Ran 501 tests`, `OK (skipped=2)`; Windows `Ran 501 tests`, `OK` (0 skipped).

## 6. Remaining risks / limitations

- The v5 status map is now explicit, but metadata `summary` remains descriptive text, not a machine-validated result.
- `TERMINAL_STATES` remains descriptive; the full event validator still enforces terminal semantics through event-specific branches.
- Canonical JSON is deterministic for the supported Python JSON values; it is not a signature, authenticated record, or tamper-evident log.
- Idempotency is still replay-stream-local. There is no cross-process or durable uniqueness guarantee.
- The durable adapter design has not been implemented or tested.
- No native Windows desktop/manual user test was performed.

## 7. Checkpoint decision

Status: **Checkpoint 96 complete; v5 candidate passes CI on Ubuntu and Windows**.

Latest code/test commit: `693d6a2f8380ba1ad6f31d6a7ff4f06f98ecf71b`. Latest branch HEAD after documentation updates: `569de3e8faa87667fc8ae251c90fac6c7fb89dcb`.

Do not integrate v5 into SQLite v3 or production workflow. Preserve v4 unchanged. Next, audit metadata schema boundaries (allowed keys, nested types, and size limits) before any durable adapter design is reconsidered.
