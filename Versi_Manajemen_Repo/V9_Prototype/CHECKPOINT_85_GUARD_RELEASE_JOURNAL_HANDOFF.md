# Checkpoint 85 — Guard release boundary and journal ownership handoff

Branch: `v9-engine-foundation`

Starting point: Checkpoint 84.

## Audit question

Can a second process acquire the single-instance mutex after the first process has completed `ReleaseMutex` but failed `CloseHandle`, while the first host still retains its guard object and journal reference? If so, can retry from the first host touch the journal or coordinator again?

## Findings

- Windows mutex release and process-handle close are two distinct native effects.
- `_WindowsMutexBackend.close()` first calls `ReleaseMutex`, then `CloseHandle`.
- If `ReleaseMutex` succeeds but `CloseHandle` fails, the mutex is already available to another process. The old handle remains for cleanup, but it no longer represents mutex ownership.
- `SingleInstanceGuard` deliberately reports `ownership_state == "UNKNOWN"` and retains the backend reference after a failed close. `is_held` means a backend handle/reference is retained; it must not be interpreted as proof that the OS mutex remains owned.
- The host has already completed worker stop, component stop, unresolved-operation quarantine, and journal checkpoint before entering guard release. On guard-release failure it remains `STOPPING`, closes job admission, enters coordinator SAFE_MODE, and does not report shutdown success.
- A subsequent shutdown retry sees the successful earlier phases as complete. It retries only the old backend handle cleanup. It must not checkpoint, quarantine, or otherwise use the journal again.
- A second process can legitimately acquire the mutex during this narrow post-ReleaseMutex / pre-CloseHandle cleanup window. This is safe only because the first host has crossed its final journal-use boundary before attempting guard release.

## Regression test strengthened

Updated `test_guard_close_partial_release_keeps_unknown_handle_until_retry`:

1. Inject a backend that releases the fake mutex and then raises while closing its handle.
2. Verify the first host remains STOPPING, retains the same guard/journal references, and reports UNKNOWN ownership.
3. Verify journal checkpoint and coordinator quarantine have each completed exactly once.
4. Start a second `ApplicationHost` against the same journal path and same mutex name. It successfully acquires the mutex and becomes READY.
5. Retry shutdown on the first host. The old backend completes handle cleanup without a second mutex release.
6. Verify the first host performs no additional journal checkpoint or coordinator quarantine while the second host owns the mutex.
7. Verify the second host still owns the mutex until its own orderly shutdown.

This test checks the actual second-host lifecycle, not merely a standalone competing guard.

## Verification

GitHub Actions workflow: `V9 Engine Safety Tests`, run #450.

- Ubuntu: **430 tests passed**, 1 skipped.
- Windows: **430 tests passed**.
- Both jobs completed successfully, including compile and full test discovery.

Implementation/test commit:
- `0280e54b251d794b10191494494abeac20878157`

## Conclusion and remaining boundary

The post-release handle-cleanup window is real: another process may acquire the mutex after native `ReleaseMutex` succeeds, even if the first host's `CloseHandle` attempt fails. The correct safety boundary is therefore not “the old guard object still exists”; it is “the old host has completed every journal/coordinator operation before releasing the mutex, and retry is strictly handle-cleanup-only.”

No force-kill, GUI page, mutating recovery action, or real GitHub transport was added. `main` was not modified.
