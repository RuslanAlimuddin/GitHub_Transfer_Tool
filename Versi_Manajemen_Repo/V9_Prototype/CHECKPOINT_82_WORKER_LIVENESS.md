# Checkpoint 82 — Worker liveness under event-loop stalls

Branch: `v9-engine-foundation`

Starting point: Checkpoint 81, commit `4e1031c0b5fb538133b5b56e25652844c7db86ec`.

## Scope

Audit and harden asynchronous desktop startup/shutdown when the Tk event loop is delayed or unavailable. No GUI page, force-kill, mutating recovery action, or live GitHub transport was introduced.

## Changes

- `AsyncDesktopBootstrap.worker_liveness` exposes the current worker operation, whether a thread reference exists, whether it is alive, whether a result is queued, and scheduler/cancellation error codes.
- Worker operation ownership is retained until the thread is confirmed terminated. A queued result alone is not treated as thread termination.
- Owner-thread dispatcher work is drained before checking worker termination; otherwise a worker waiting for a Tk-owner callback could deadlock.
- Startup `root.after()`, result-poll `root.after()`, thread factory, and `Thread.start()` failures are recorded and handled without discarding a possibly-live worker reference.
- A close event can drain pending owner-thread callbacks and observe a completed worker when a poll timer could not be scheduled.
- `CLOSED` is committed before timer cancellation. Failed `after_cancel()` calls are recorded, and late/dequeued callbacks are inert.
- Destruction is refused while the bootstrap worker is still alive. Retry cannot acquire the lifecycle slot while the prior worker operation remains active.

## Deterministic regressions

Added `tests/test_bootstrap_worker_liveness.py` covering:

1. Event-loop stall during startup, repeated close, worker liveness visibility, and no duplicate worker.
2. Poll timer scheduling failure and manual owner-thread result drain after worker termination.
3. Initial startup timer scheduling failure.
4. Thread factory and thread-start failures.
5. `after_cancel()` failure with a late callback that must not start work after `CLOSED`.

## Verification

GitHub Actions workflow: `V9 Engine Safety Tests`, run #434.

- Ubuntu: **423 tests passed**, 1 skipped.
- Windows: **423 tests passed**.
- Both jobs completed successfully, including `compileall` and full `unittest discover`.

Final implementation/test commit: `7c8da8ae29e1f19af44622846012bc0de5b54e2f`.

## Safety boundary retained

Worker threads remain cooperative; no thread is force-killed. The existing host shutdown path retains the instance guard and journal when workers remain alive. All new tests use local/mock components. `main` was not modified.
