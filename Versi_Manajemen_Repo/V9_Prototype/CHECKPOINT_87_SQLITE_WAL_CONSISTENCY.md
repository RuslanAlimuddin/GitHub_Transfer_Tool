# Checkpoint 87 — SQLite WAL crash recovery and checkpoint consistency

Branch: v9-engine-foundation

Starting point: Checkpoint 86.

## Audit scope

This checkpoint examines whether SQLite journal durability is interpreted correctly across transaction crashes and whether shutdown treats an incomplete WAL checkpoint as a hard stop.

## Existing implementation reviewed

- Journal-owned SQLite connections use WAL mode, synchronous=FULL, and foreign keys.
- Each write uses BEGIN IMMEDIATE and commits as a transaction. A failure before commit rolls back while the connection is alive; a hard process exit relies on SQLite recovery from the durable database/WAL state.
- Existing fault-injection coverage already distinguishes failure before commit from failure after commit acknowledgement. The post-commit acknowledgement-loss case confirms the committed mutation barrier is durable even though the caller receives an exception; the mock backend is not called after an ambiguous barrier write.
- Existing subprocess hard-crash tests terminate with os._exit before and after transaction commit and reopen the journal. They verify that the previous committed stage is preserved or the newly committed stage is recovered, rather than assuming the caller's acknowledgement determines durability.
- SQLiteRecoveryJournal.checkpoint() uses PRAGMA wal_checkpoint(TRUNCATE), inspects the returned status tuple, and raises JournalIntegrityError when SQLite reports a busy checkpoint. ApplicationHost shutdown retains the guard and journal when checkpointing fails, and retry reattempts cleanup.

## New regression test

Updated tests/test_recovery_journal.py with test_checkpoint_reports_busy_reader_and_succeeds_after_reader_closes.

Test sequence:
1. Create a durable operation.
2. Open an independent SQLite reader and pin a read snapshot.
3. Append a journal event from a separate journal-owned connection.
4. Call checkpoint while the reader still holds the snapshot; SQLite reports a busy TRUNCATE checkpoint and the journal raises JournalIntegrityError.
5. Close the reader transaction and retry checkpoint.
6. Verify the checkpoint reports no busy readers and no remaining WAL frames, then validate the journal and confirm the committed operation state remains intact.

This verifies the shutdown boundary directly: an incomplete checkpoint is not reported as successful, and a later retry can complete once the blocking reader is gone.

## Crash-consistency interpretation

- A crash before transaction commit must not expose a partially written transaction.
- A crash after the SQLite commit but before the application receives its acknowledgement can leave the event durable. The caller must treat the outcome as ambiguous and must not repeat a remote mutation merely because it saw an exception.
- WAL presence after a crash is not itself corruption. SQLite must be allowed to recover it; the journal is then validated before unresolved resources are restored.
- A malformed WAL header or invalid database remains a fail-closed integrity error; it must never be silently replaced by a new empty journal.
- A busy TRUNCATE checkpoint means shutdown cleanup is incomplete. The host must retain its guard/journal and retry checkpoint cleanup without repeating completed worker or coordinator phases.

## Verification

Test commit: f656933a309299d2edc7f4d74b3f5865dd006608.

GitHub Actions workflow: V9 Engine Safety Tests, run #452 (48640890442): SUCCESS on both platforms.
- Ubuntu: 432 tests passed; 2 platform-specific tests skipped.
- Windows: 432 tests passed; no skips reported.
- Compile and full test-discovery steps succeeded on both platforms.

## Scope boundaries

No production journal behavior was changed in this checkpoint; this was a targeted regression-test addition. No real GitHub transport, mutating recovery action, GUI page, force-kill behavior, or main-branch change was introduced.
