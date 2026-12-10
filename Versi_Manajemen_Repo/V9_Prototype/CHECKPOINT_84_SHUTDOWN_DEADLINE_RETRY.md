# Checkpoint 84 — Shared shutdown deadline and retry phase ledger

Branch: `v9-engine-foundation`

Starting point: Checkpoint 83.

## Audit findings

- `ShutdownDeadline` is an absolute monotonic deadline. A timeout is not evidence that a worker has stopped.
- `WorkerExecutor.stop()` requests cooperative stop and joins only for the remaining shared budget. It reports still-alive workers and active job IDs; it never force-kills a thread.
- `ApplicationHost.shutdown()` retains the process guard and journal when workers remain alive or a phase is incomplete. Successful queue close, worker/component stop, quarantine, and journal checkpoint phases are tracked so retries can continue from incomplete phases.
- The diagnostics service's `shutdown()` is idempotent and joins its worker before returning. The orchestrator must not advance to host journal/guard cleanup when the diagnostics worker has not terminated.
- A narrow retry gap existed in the orchestrator: diagnostics shutdown could return successfully just as the shared deadline expired. Host shutdown was correctly deferred, but a retry would invoke the already-completed diagnostics shutdown phase again.

## Changes

- Added an orchestrator phase ledger, `diagnostics_stopped`.
- The ledger is set only after the diagnostics lifecycle port returns successfully, which is its contract that its worker has terminated.
- If the shared deadline is expired after that successful phase, host shutdown is not entered and the host guard/journal remain held.
- A retry with a fresh deadline skips the completed diagnostics phase and proceeds to host shutdown.
- If diagnostics shutdown raises (including a timeout while its worker is still alive), the ledger remains false; retry must still re-observe/join that worker before touching host cleanup.

## Deterministic regression

Added `test_expired_deadline_after_diagnostics_stop_does_not_repeat_completed_phase`. A deterministic lifecycle fake returns success with an already-expired absolute deadline. The test verifies:
1. The completed diagnostics phase is recorded exactly once.
2. Host cleanup does not start under the expired deadline.
3. Host admission remains closed while its guard and journal remain retained.
4. A fresh-deadline retry does not repeat diagnostics shutdown and completes host cleanup.

Existing deterministic coverage also verifies a blocked executor worker survives timeout without force-kill, guard release, quarantine, or journal checkpoint; after cooperative worker exit, retry completes the remaining phases once.

## Verification

GitHub Actions workflow: `V9 Engine Safety Tests`, run #449.

- Ubuntu: **430 tests passed**, 1 skipped.
- Windows: **430 tests passed**.
- Both jobs completed successfully, including `compileall` and complete `unittest discover`.

Implementation commits:
- `290c8bb48a80c01d0b7a53f78d8f7141c1cf46b5` — orchestrator phase ledger.
- `540225672f765dbcf201a1c22af41bf8bf8ee6cd` — deterministic regression correction.

## Safety boundary retained

No force-kill, GUI page, mutating recovery action, or live GitHub transport was added. Worker threads remain cooperative. Expired deadlines do not authorize final resource release. `main` was not modified.
