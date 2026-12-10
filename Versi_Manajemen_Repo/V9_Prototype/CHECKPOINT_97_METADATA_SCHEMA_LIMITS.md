# Checkpoint 97 — metadata schema and resource limits for event journal v5

## 1. Scope and safety boundary

- Repository: `RuslanAlimuddin/GitHub_Transfer_Tool`
- Branch: `v9-engine-foundation`
- Scope: isolated `engine_v9/recovery_event_v5.py` and `tests/test_recovery_event_v5.py`.
- v4 source and v4 serialization contract remain unchanged.
- No SQLite journal v3, database, production workflow, V8, main, transport, mutative recovery, or worker force-kill changes.

## 2. Source findings

Before this checkpoint, v5 checked that metadata was JSON-safe and had unique, sorted string keys. However:
- arbitrary nested objects and arrays were accepted;
- event-specific key contracts were only partly enforced later in semantic validation;
- there was no upper bound on canonical metadata size;
- long strings could make an otherwise structurally valid event very large.

The current event semantics use a small, known set of metadata fields. Therefore this checkpoint deliberately chooses a flat, event-specific schema instead of permitting arbitrary extensible JSON.

## 3. Implemented v5 schema

| Event type | Exact keys | Value type | Per-field limit |
|---|---|---|---|
| `operation_created` | none | — | empty object only |
| `lease_acquired` | `lease_id` | string | 256 characters |
| `mutation_boundary` | `lease_id`, `stage` | string | 256 / 128 characters |
| `terminal_result` | `status`, `summary` | string | 32 / 4096 characters |
| `workflow_exception` | `exception_type`, `phase` | string | 256 / 32 characters |

Global metadata bound: **4096 canonical UTF-8 bytes**. The limit is calculated on compact, sorted canonical JSON, including quotes, key names, escaping, and UTF-8 multibyte encoding.

Additional rules:
- No unknown or cross-event keys.
- No nested object, array, number, boolean, or null values; all metadata values must be strings.
- Schema registry is exposed through immutable mapping proxies so callers cannot mutate the allowed-key/limit registry at runtime.
- Canonical serialization itself is unchanged for valid prior payloads. Existing v4/v5 empty-metadata golden fixtures remain structurally unchanged.

The 4096-character summary ceiling is a field ceiling, not a promise that a 4096-character summary fits: the total canonical UTF-8 byte cap is independently authoritative and may reject it earlier.

## 4. Tests added

Five deterministic tests were added:
1. Reject unknown and wrong-event keys.
2. Reject nested objects, arrays, and non-string values.
3. Enforce per-field character limits.
4. Enforce total canonical UTF-8 byte limit using multibyte text.
5. Accept a multibyte UTF-8 value below the total byte cap.

The prior golden canonical serialization and v4/v5 cross-reader compatibility tests remain in place.

Expected suite count, if the previous 501-test baseline is unchanged: 506 tests. This is an arithmetic expectation only, not a test result.

## 5. CI verification status

Source/schema commit: `5eb986e72a5968c36e533be79706775f1f3a46e2`.
Test commit: `68ff16b1e42502b49856c84f817e6587f955af23`.
Immutable schema-registry follow-up: `5922af809f926683df97c0f73f7dd5cc631067d1`.

Run [48659895315](https://github.com/RuslanAlimuddin/GitHub_Transfer_Tool/actions/runs/48659895315) completed successfully on both platforms for code/test commit `5922af809f926683df97c0f73f7dd5cc631067d1`.
- Ubuntu: `Ran 506 tests`, `OK (skipped=2)`; compileall step succeeded.
- Windows: `Ran 506 tests`, `OK` (0 skipped); compileall step succeeded.
- This CI run includes the schema-registry immutability follow-up. Documentation-only commits were added afterward; latest branch HEAD is `b4f82bb5ed9033d329211f5f6702c87c987636b6`.

CI verification is complete for the latest code/test commit. No claim is made that documentation commits themselves were re-run, because they do not change source or tests.

## 6. Remaining limitations

- Event metadata schema is now intentionally closed. Adding a field requires an explicit v5 contract change and tests; silently adding arbitrary extension keys is not supported.
- The summary field is still descriptive text and is not a machine-verifiable result.
- This bounds metadata only. Other envelope fields (IDs, stage, resource identifiers) still need their own size/encoding policy before treating an envelope as safe for untrusted bulk ingestion.
- This is an in-memory immutable event contract, not durable storage, authenticated records, or tamper evidence.
- No adapter, migrator, SQLite schema, or database write path was implemented.

## 7. Checkpoint decision

Status: **schema and limits implemented; CI SUCCESS on Ubuntu and Windows**.

Keep v5 isolated. Do not integrate it into SQLite v3 or production workflow. Next: run CI for latest HEAD, fix any test/compile failures, then audit size limits for non-metadata envelope fields and JSON parser resource consumption. Keep v4 unchanged.
