# Checkpoint 83 — Shutdown completion, dispatcher admission, and final release

Branch: `v9-engine-foundation`

Starting point: Checkpoint 82.

## Audit finding

The shutdown controller previously treated a successful result placed in its result queue as proof that the shutdown thread had terminated. The queue write is the final operation in the worker function, but the thread may still be alive briefly after publishing that result. Final root destruction and dispatcher disposal must therefore wait for `Thread.is_alive() == False`.

A second callback-admission issue was found: the diagnostics polling callback invoked the owner dispatcher before validating whether its timer token was stale or whether the controller had already closed. A late callback after teardown could therefore touch a disposed dispatcher.

## Changes

- Added read-only `shutdown_worker_liveness` evidence: thread reference, alive state, queued result, lifecycle state, terminal success, scheduler errors, and error code.
- Shutdown completion is now accepted only after the shutdown thread is confirmed dead and its result is consumed.
- Repeated close while shutdown is active observes the existing worker; it does not start another lifecycle worker.
- If shutdown polling `root.after()` fails, the controller retains the worker and result state. A subsequent close request can invoke owner-thread observation without starting another worker.
- Thread factory/start failures are surfaced as safe error codes. A possibly-live thread remains tracked.
- Late diagnostics and shutdown timer callbacks validate state/token before touching the dispatcher. Callbacks after `CLOSED` are inert.
- Added `TkOwnerThreadDispatcher.close_after_drain()`: under the dispatcher lock it atomically refuses disposal if callbacks remain pending/running, otherwise closes admission. This removes the race between a separate idle check and a concurrent worker dispatch.
- Application state remains retryable if final dispatcher disposal or root destruction fails; it does not falsely publish terminal closure.
- Bootstrap close requests during `CLOSING` now provide a manual observation path when timer scheduling failed.

## Deterministic regression coverage

Added tests for:

1. Result queued while shutdown thread is deliberately held alive; no destroy until thread exits.
2. Shutdown polling `after()` failure followed by manual observation, with exactly one shutdown worker.
3. Shutdown worker `Thread.start()` failure and safe retry.
4. Late shutdown timer callback after `CLOSED`.
5. Late diagnostics polling callback after shutdown.
6. Dispatcher close-after-drain refusing pending work, then atomically closing after drain.

## Verification

GitHub Actions: `V9 Engine Safety Tests`, run #446.

- Ubuntu: **429 tests passed**, 1 skipped.
- Windows: **429 tests passed**.
- Both jobs completed successfully; Python compile and full unittest discovery passed.

Final code commit: `81887532df353b74a1d85cd283196d48bfe31285`.

## Validation history

An intermediate CI attempt exposed an application-state ordering regression in final disposal. The state transition was corrected so the disposal guard sees the required terminal state, while failed disposal rolls the application back to `CLOSE_BLOCKED`. The final run #446 passed on both operating systems.

## Safety boundary retained

No force-kill, GUI page, mutating recovery action, or live GitHub transport was added. The dispatcher remains owner-thread-only. Worker threads are cooperative, and final resource release is not inferred from a queued result alone. `main` was not modified.
