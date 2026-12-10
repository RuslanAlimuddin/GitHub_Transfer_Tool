# Checkpoint 86 — Crash window after mutex release and before handle close

Branch: v9-engine-foundation

Starting point: Checkpoint 85.

## Audit question

If the process terminates after the Windows named mutex has been released but before its process handle is closed, can a new process safely acquire the same mutex? Does the durable journal remain independently recoverable after that process termination?

## Existing guarantees reviewed

- Checkpoint 85 established that ReleaseMutex and CloseHandle are separate native effects. A failed CloseHandle leaves an old handle reference but does not restore mutex ownership.
- SingleInstanceGuard retains the exact backend after close failure and reports ownership as UNKNOWN; callers must not interpret the retained reference as proof of OS ownership.
- ApplicationHost completes worker/component shutdown, unresolved-operation quarantine, and journal checkpoint before entering guard release. A retry after partial release must be handle-cleanup-only.
- SQLiteRecoveryJournal uses SQLite WAL with synchronous=FULL, validates existing database/WAL headers, and refuses to replace an invalid pre-existing journal with an empty database.
- RecoveryBootstrap validates the full journal and all unresolved resource claims before restoring quarantine. Invalid metadata or overlapping claims enter global SAFE_MODE.
- Existing hard-crash tests use child processes terminated with os._exit, then reopen the same journal and restore unresolved resources before UI/worker activation. On Windows those host-restart tests use the real named mutex and therefore also verify that process termination releases the OS mutex.

## New regression test

Added tests/test_guard_release_crash_window.py.

On Windows only, the child process:
1. Acquires a real uniquely named Windows mutex through SingleInstanceGuard.
2. Calls native ReleaseMutex.
3. Terminates immediately with os._exit, deliberately skipping CloseHandle.

The parent verifies that a fresh SingleInstanceGuard can acquire the same mutex and then release it normally. This isolates the exact post-release/pre-close process-crash window. Non-Windows CI skips this native-specific test; portable lifecycle and journal crash tests remain active there.

## Safety interpretation

- A crashed process cannot retain a live process handle after the OS tears down that process. The kernel closes its outstanding handle during process teardown.
- If ReleaseMutex already succeeded, the mutex is available even before process teardown. If the process dies before CloseHandle, process teardown still disposes the remaining handle.
- The journal is not inferred from mutex state. On restart, the new host must reacquire the guard first, then validate and recover the durable journal. Unresolved operations remain quarantined; no automatic retry or remote-state inference is permitted.
- The old process's in-memory guard/journal objects do not survive process termination and cannot perform a later retry.

## Verification

Implementation/test commit: f7c6be506e5eb6f02cf910ae26db12a4d3b3d12e.

GitHub Actions workflow: V9 Engine Safety Tests, run #451 (48637696871): SUCCESS on both Ubuntu and Windows. Compile and full test-discovery steps succeeded on both platforms. The Windows-only native mutex crash-window test ran on Windows; it is skipped on Ubuntu by design. Existing hard-crash journal recovery coverage remains in the full suite.

Checkpoint documentation commit: fd38bc71591899f0a7682a5a2af64046c4de5c06.

## Scope boundaries

No force-kill, GUI page, mutating recovery action, or real GitHub transport was added. No changes were made to main.
