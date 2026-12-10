"""Isolated main-thread polling and asynchronous shutdown lifecycle tests."""
import threading
import time
import unittest

from engine_v9.recovery_diagnostics_service import RecoveryDiagnosticsResult
from engine_v9.recovery_diagnostics import RecoveryDiagnosticReport
from engine_v9.recovery_center_presentation import build_recovery_center_view
from engine_v9.recovery_center_tk_controller import (
    RecoveryCenterControllerState,
    RecoveryCenterRefreshState,
    RecoveryCenterTkController,
)


class FakeScheduler:
    def __init__(self):
        self.next_id = 0
        self.callbacks = {}
        self.cancelled = []

    def after(self, milliseconds, callback):
        if getattr(self, "fail_after", False):
            raise RuntimeError("injected after failure")
        self.next_id += 1
        token = f"after-{self.next_id}"
        self.callbacks[token] = callback
        return token

    def after_cancel(self, token):
        self.cancelled.append(token)
        self.callbacks.pop(token, None)

    def fire_next(self):
        token = next(iter(self.callbacks))
        callback = self.callbacks.pop(token)
        callback()
        return token

    def fire(self, token):
        callback = self.callbacks.pop(token)
        callback()


class FakeDiagnostics:
    def __init__(self):
        self.next_id = 0
        self.result = None
        self.calls = []
        self.thread_ids = []
        self.poll_error = None

    def request_refresh(self):
        self.next_id += 1
        self.calls.append(("request", threading.get_ident()))
        return self.next_id

    def poll_result(self):
        self.calls.append(("poll", threading.get_ident()))
        if self.poll_error is not None:
            raise self.poll_error
        result, self.result = self.result, None
        return result

    def shutdown(self, deadline):
        self.calls.append(("shutdown", threading.get_ident()))


class FakeOrchestrator:
    def __init__(self, failures=0, gate=None):
        self.failures = failures
        self.gate = gate
        self.calls = []
        self.deadlines = []
        self.admission_closed_thread = None

    def begin_shutdown(self):
        self.admission_closed_thread = threading.get_ident()

    def shutdown(self, deadline):
        self.calls.append(threading.get_ident())
        self.deadlines.append(deadline)
        if self.gate is not None:
            self.gate.wait(2)
        if self.failures:
            self.failures -= 1
            raise TimeoutError("private exception detail")


def make_view():
    report = RecoveryDiagnosticReport(
        contract_version=1,
        host_state="ready",
        safe_mode=False,
        safe_reason_code="NONE",
        journal_available=True,
        journal_error_code="NONE",
        unresolved_operations=(),
        quarantined_resources=(),
        next_action="NO_RECOVERY_ACTION_REQUIRED",
    )
    return build_recovery_center_view(report)


class RecoveryCenterTkControllerTests(unittest.TestCase):
    def make_controller(self, orchestrator=None):
        scheduler = FakeScheduler()
        diagnostics = FakeDiagnostics()
        events = []
        main_id = threading.get_ident()
        controller = RecoveryCenterTkController(
            diagnostics,
            orchestrator or FakeOrchestrator(),
            scheduler,
            on_result=lambda result: events.append(("result", result, threading.get_ident())),
            on_shutdown_blocked=lambda message: events.append(("blocked", message, threading.get_ident())),
            on_destroy=lambda: events.append(("destroy", threading.get_ident())),
            poll_interval_ms=10,
            shutdown_poll_interval_ms=5,
        )
        return controller, scheduler, diagnostics, events, main_id

    def wait_for_callbacks(self, scheduler, controller, expected_state, timeout=1):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if scheduler.callbacks:
                token = next(iter(scheduler.callbacks))
                scheduler.fire(token)
            if controller.state is expected_state:
                return
            time.sleep(0.002)
        self.fail(f"Controller tidak mencapai state {expected_state}.")

    def test_polling_runs_and_delivers_result_only_on_main_thread(self):
        controller, scheduler, diagnostics, events, main_id = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(request_id, "ok", make_view(), "NONE")
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(events[0][0], "result")
        self.assertEqual(events[0][2], main_id)
        self.assertTrue(all(thread_id == main_id for _, thread_id in diagnostics.calls))
        self.assertIsNotNone(controller.poll_after_id)

    def test_refresh_failure_keeps_last_good_snapshot_and_marks_stale(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        first_id = controller.request_refresh()
        good_view = make_view()
        diagnostics.result = RecoveryDiagnosticsResult(first_id, "ok", good_view, "NONE")
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)
        second_id = controller.request_refresh()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        diagnostics.result = RecoveryDiagnosticsResult(
            second_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.STALE)
        self.assertEqual(events[-1][1].status, "stale")
        self.assertEqual(events[-1][1].request_id, second_id)
        self.assertIs(events[-1][1].view, good_view)
        self.assertEqual(events[-1][1].error_code, "DIAGNOSTICS_REFRESH_FAILED")

    def test_skin_or_page_generation_invalidates_stale_callback_result(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(request_id, "ok", object(), "NONE")
        controller.start_polling()
        old_token = controller.poll_after_id
        controller.invalidate_view()
        scheduler.fire(old_token)
        self.assertEqual(events, [])
        self.assertIsNotNone(controller.poll_after_id)

    def test_cancel_polling_cancels_after_token_and_late_callback_is_noop(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        controller.request_refresh()
        controller.start_polling()
        token = controller.poll_after_id
        controller.cancel_polling()
        self.assertIn(token, scheduler.cancelled)
        self.assertIsNone(controller.poll_after_id)
        self.assertEqual(scheduler.callbacks, {})

    def test_cancelled_stale_timer_cannot_clear_new_timer_token(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        controller.start_polling()
        old_token = controller.poll_after_id
        old_callback = scheduler.callbacks[old_token]
        controller.cancel_polling()
        controller.start_polling()
        new_token = controller.poll_after_id
        self.assertNotEqual(old_token, new_token)
        old_callback()
        self.assertEqual(controller.poll_after_id, new_token)
        self.assertIn(new_token, scheduler.callbacks)

    def test_out_of_order_result_from_older_request_is_ignored(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        old_id = controller.request_refresh()
        new_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(old_id, "ok", make_view(), "NONE")
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(events, [])
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        self.assertEqual(controller.last_good_result, None)
        self.assertEqual(new_id, controller._latest_request_id)

    def test_malformed_result_is_replaced_with_generic_error_not_forwarded(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        secret = "550e8400-e29b-41d4-a716-446655440000 repo-private secret-branch"
        diagnostics.result = RecoveryDiagnosticsResult(
            request_id, "ok", {"private": secret}, secret
        )
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertEqual(len(events), 1)
        delivered = events[0][1]
        self.assertEqual(delivered.status, "error")
        self.assertIsNone(delivered.view)
        self.assertEqual(delivered.error_code, "DIAGNOSTICS_RESULT_INVALID")
        self.assertNotIn(secret, repr(delivered))

    def test_error_payload_with_untrusted_error_code_is_sanitized(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            request_id, "error", None, "RuntimeError: private-repo branch-secret"
        )
        controller.start_polling()
        scheduler.fire_next()
        delivered = events[0][1]
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertEqual(delivered.error_code, "DIAGNOSTICS_RESULT_INVALID")
        self.assertNotIn("private-repo", repr(delivered))
        self.assertNotIn("branch-secret", repr(delivered))

    def test_callback_failure_sets_error_and_keeps_polling_without_leaking_exception(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(request_id, "ok", make_view(), "NONE")
        controller._on_result = lambda result: (_ for _ in ()).throw(
            RuntimeError("private-repo branch-secret 550e8400-e29b-41d4-a716-446655440000")
        )
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIsNone(controller.last_good_result)
        self.assertIsNotNone(controller.poll_after_id)
        self.assertEqual(len(scheduler.callbacks), 1)

    def test_callback_failure_on_error_path_does_not_stop_polling(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            request_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        controller._on_result = lambda result: (_ for _ in ()).throw(
            RuntimeError("private sql/path/credential")
        )
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIsNotNone(controller.poll_after_id)
        self.assertEqual(len(scheduler.callbacks), 1)

    def test_invalidated_generation_does_not_consume_queued_result(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        expected = RecoveryDiagnosticsResult(request_id, "ok", make_view(), "NONE")
        diagnostics.result = expected
        controller.start_polling()
        old_token = controller.poll_after_id
        old_callback = scheduler.callbacks.pop(old_token)
        controller.invalidate_view()
        old_callback()
        self.assertIs(diagnostics.result, expected)
        self.assertEqual(events, [])
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        self.assertIsNotNone(controller.poll_after_id)
        scheduler.fire_next()
        self.assertEqual(events[0][1], expected)
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)

    def test_poll_port_failure_is_contained_and_polling_continues(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        controller.request_refresh()
        diagnostics.poll_error = RuntimeError("private-repo branch-secret")
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIsNotNone(controller.poll_after_id)
        self.assertEqual(events, [])

    def test_shutdown_cancels_diagnostics_poll_and_destroys_only_after_success(self):
        gate = threading.Event()
        orchestrator = FakeOrchestrator(gate=gate)
        controller, scheduler, diagnostics, events, main_id = self.make_controller(orchestrator)
        controller.start_polling()
        poll_token = controller.poll_after_id
        controller.begin_shutdown(1)
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSING)
        self.assertIn(poll_token, scheduler.cancelled)
        self.assertFalse(any(event[0] == "destroy" for event in events))
        self.assertEqual(orchestrator.admission_closed_thread, main_id)
        gate.set()
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        self.assertEqual(events[-1], ("destroy", main_id))
        self.assertNotEqual(orchestrator.calls[0], main_id)

    def test_repeated_close_while_shutdown_worker_is_alive_does_not_spawn_retry(self):
        gate = threading.Event()
        orchestrator = FakeOrchestrator(gate=gate)
        controller, scheduler, diagnostics, events, _ = self.make_controller(orchestrator)
        controller.begin_shutdown(0.01)
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSING)
        controller.begin_shutdown(0.01)
        controller.begin_shutdown(0.01)
        self.assertEqual(len(orchestrator.calls), 1)
        self.assertFalse(any(event[0] == "destroy" for event in events))
        self.assertEqual(len(orchestrator.deadlines), 1)
        gate.set()
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        self.assertEqual(len(orchestrator.calls), 1)
        self.assertEqual(events[-1][0], "destroy")

    def test_late_diagnostics_poll_callback_is_inert_after_shutdown(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        drains = []
        controller._on_owner_dispatch = lambda: drains.append("drain")
        controller.start_polling()
        token = controller.poll_after_id
        late_callback = scheduler.callbacks.pop(token)
        controller.begin_shutdown(1)
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        before = len(drains)
        late_callback()
        self.assertEqual(len(drains), before)
        self.assertIsNone(controller.poll_after_id)
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSED)

    def test_shutdown_result_is_not_terminal_until_worker_thread_exits(self):
        published = threading.Event()
        release_thread = threading.Event()
        orchestrator = FakeOrchestrator()
        class PostResultGateThread:
            def __init__(self, target, **kwargs):
                self._target = target
                self._thread = threading.Thread(target=self._run, daemon=kwargs.get("daemon", True))
            def _run(self):
                self._target()
                published.set()
                release_thread.wait(2)
            def start(self):
                self._thread.start()
            def is_alive(self):
                return self._thread.is_alive()
        controller, scheduler, diagnostics, events, _ = self.make_controller(orchestrator)
        controller._thread_factory = PostResultGateThread
        controller.begin_shutdown(1)
        self.assertTrue(published.wait(1))
        self.assertTrue(controller.shutdown_worker_liveness["alive"])
        self.assertTrue(controller.shutdown_worker_liveness["result_ready"])
        scheduler.fire_next()
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSING)
        self.assertFalse(any(event[0] == "destroy" for event in events))
        self.assertTrue(controller.shutdown_worker_liveness["thread_present"])
        self.assertEqual(len(orchestrator.calls), 1)
        release_thread.set()
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        self.assertFalse(controller.shutdown_worker_liveness["alive"])
        self.assertEqual(len(orchestrator.calls), 1)

    def test_shutdown_after_failure_can_be_observed_manually_without_second_worker(self):
        orchestrator = FakeOrchestrator()
        controller, scheduler, diagnostics, events, main_id = self.make_controller(orchestrator)
        scheduler.fail_after = True
        controller.begin_shutdown(1)
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSING)
        self.assertEqual(controller.shutdown_worker_liveness["scheduler_errors"], ("RuntimeError",))
        deadline = time.monotonic() + 1
        while controller.shutdown_worker_liveness["alive"] and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertTrue(controller.shutdown_worker_liveness["result_ready"])
        controller.observe_shutdown()
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSED)
        self.assertEqual(len(orchestrator.calls), 1)
        self.assertEqual(events[-1], ("destroy", main_id))
        scheduler.fail_after = False
        self.assertEqual(scheduler.callbacks, {})

    def test_late_shutdown_timer_is_inert_after_closed(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        calls = []
        controller._on_owner_dispatch = lambda: calls.append("drain")
        controller.begin_shutdown(1)
        token = controller.shutdown_after_id
        late_callback = scheduler.callbacks.pop(token)
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        count = len(calls)
        late_callback()
        self.assertEqual(len(calls), count)
        self.assertIsNone(controller.shutdown_after_id)
        self.assertEqual(events[-1][0], "destroy")

    def test_shutdown_worker_start_failure_is_visible_and_retryable(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        class StartFailure:
            def __init__(self, **kwargs):
                pass
            def start(self):
                raise RuntimeError("injected start failure")
            def is_alive(self):
                return False
        controller._thread_factory = StartFailure
        controller.begin_shutdown(1)
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSE_BLOCKED)
        self.assertEqual(controller.shutdown_worker_liveness["error_code"],
                         "SHUTDOWN_WORKER_START_FAILED:RuntimeError")
        self.assertFalse(controller.shutdown_worker_liveness["thread_present"])
        controller._thread_factory = threading.Thread
        controller.begin_shutdown(1)
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        self.assertEqual(controller.state, RecoveryCenterControllerState.CLOSED)

    def test_shutdown_failure_keeps_root_and_retry_uses_new_deadline(self):
        orchestrator = FakeOrchestrator(failures=1)
        controller, scheduler, diagnostics, events, main_id = self.make_controller(orchestrator)
        controller.begin_shutdown(0.5)
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSE_BLOCKED)
        self.assertFalse(any(event[0] == "destroy" for event in events))
        self.assertEqual(events[-1][0], "blocked")
        self.assertNotIn("private exception", events[-1][1])
        first_deadline = orchestrator.deadlines[0]
        controller.begin_shutdown(1)
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        self.assertEqual(len(orchestrator.deadlines), 2)
        self.assertIsNot(first_deadline, orchestrator.deadlines[1])
        self.assertEqual(events[-1], ("destroy", main_id))

    def test_no_diagnostics_poll_is_rescheduled_after_closing_starts(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        controller.start_polling()
        controller.begin_shutdown(1)
        self.assertIsNone(controller.poll_after_id)
        self.assertFalse(any(token.startswith("after-") and token == controller.poll_after_id
                             for token in scheduler.callbacks))
        self.wait_for_callbacks(scheduler, controller, RecoveryCenterControllerState.CLOSED)
        self.assertEqual(len([call for call in diagnostics.calls if call[0] == "poll"]), 0)

    def test_ui_methods_reject_calls_from_non_main_thread(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        errors = []
        thread = threading.Thread(target=lambda: self._capture(errors, controller.start_polling))
        thread.start()
        thread.join(1)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], RuntimeError)

    def test_loaded_state_is_committed_only_after_consumer_returns(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            request_id, "ok", make_view(), "NONE"
        )
        observed = []
        controller._on_result = lambda result: observed.append(controller.refresh_state)
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(observed, [RecoveryCenterRefreshState.LOADING])
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)

    def test_stale_state_is_committed_only_after_consumer_returns(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        first_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(first_id, "ok", make_view(), "NONE")
        controller.start_polling()
        scheduler.fire_next()
        second_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            second_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        observed = []
        controller._on_result = lambda result: observed.append(
            (result.status, controller.refresh_state)
        )
        scheduler.fire_next()
        self.assertEqual(
            observed, [("stale", RecoveryCenterRefreshState.LOADING)]
        )
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.STALE)
        self.assertEqual(controller.last_good_result.request_id, first_id)

    def test_error_state_is_not_committed_before_error_consumer_returns(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            request_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        observed = []
        controller._on_result = lambda result: observed.append(controller.refresh_state)
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(observed, [RecoveryCenterRefreshState.LOADING])
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)

    def test_empty_queue_preserves_loading_and_retry_recovers_after_error(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        first_id = controller.request_refresh()
        diagnostics.poll_error = RuntimeError("private detail")
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        diagnostics.poll_error = None
        second_id = controller.request_refresh()
        self.assertGreater(second_id, first_id)
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        scheduler.fire_next()  # Empty queue is not evidence of success or failure.
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        diagnostics.result = RecoveryDiagnosticsResult(
            second_id, "ok", make_view(), "NONE"
        )
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)
        self.assertEqual(controller.last_good_result.request_id, second_id)

    def test_repeated_callback_failures_keep_error_and_polling_alive(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        controller._on_result = lambda result: (_ for _ in ()).throw(
            RuntimeError("private identifier must not escape")
        )
        first_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            first_id, "ok", make_view(), "NONE"
        )
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIsNone(controller.last_good_result)
        second_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            second_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIsNotNone(controller.poll_after_id)
        self.assertEqual(len(scheduler.callbacks), 1)


    def test_duplicate_latest_result_is_consumed_only_once(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        first_view = make_view()
        first = RecoveryDiagnosticsResult(request_id, "ok", first_view, "NONE")
        diagnostics.result = first
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)
        self.assertIs(controller.last_good_result, first)
        duplicate_view = make_view()
        diagnostics.result = RecoveryDiagnosticsResult(request_id, "ok", duplicate_view, "NONE")
        scheduler.fire_next()
        self.assertEqual(len(events), 1)
        self.assertIs(controller.last_good_result, first)
        self.assertIsNot(controller.last_good_result.view, duplicate_view)
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)

    def test_duplicate_latest_error_cannot_replace_loaded_state_or_render_stale(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        request_id = controller.request_refresh()
        good = RecoveryDiagnosticsResult(request_id, "ok", make_view(), "NONE")
        diagnostics.result = good
        controller.start_polling()
        scheduler.fire_next()
        diagnostics.result = RecoveryDiagnosticsResult(
            request_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        scheduler.fire_next()
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADED)
        self.assertEqual(len(events), 1)
        self.assertIs(controller.last_good_result, good)

    def test_diagnostics_request_ids_must_be_strictly_monotonic(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        first = controller.request_refresh()
        diagnostics.next_id = first - 1
        with self.assertRaises(RuntimeError):
            controller.request_refresh()
        self.assertEqual(controller._latest_request_id, first)
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)


    def test_success_callback_that_starts_new_refresh_cannot_overwrite_loading(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        first_id = controller.request_refresh()
        first = RecoveryDiagnosticsResult(first_id, "ok", make_view(), "NONE")
        diagnostics.result = first
        started = []
        def consumer(result):
            events.append(("result", result, threading.get_ident()))
            if not started:
                started.append(controller.request_refresh())
        controller._on_result = consumer
        controller.start_polling()
        scheduler.fire_next()
        self.assertEqual(started, [first_id + 1])
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        self.assertIsNone(controller.last_good_result)

    def test_stale_callback_that_starts_new_refresh_cannot_overwrite_loading(self):
        controller, scheduler, diagnostics, events, _ = self.make_controller()
        first_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(first_id, "ok", make_view(), "NONE")
        controller.start_polling()
        scheduler.fire_next()
        second_id = controller.request_refresh()
        diagnostics.result = RecoveryDiagnosticsResult(
            second_id, "error", None, "DIAGNOSTICS_REFRESH_FAILED"
        )
        started = []
        def consumer(result):
            events.append(("result", result, threading.get_ident()))
            if result.status == "stale" and not started:
                started.append(controller.request_refresh())
        controller._on_result = consumer
        scheduler.fire_next()
        self.assertEqual(started, [second_id + 1])
        self.assertEqual(controller.refresh_state, RecoveryCenterRefreshState.LOADING)
        self.assertEqual(controller.last_good_result.request_id, first_id)

    @staticmethod
    def _capture(errors, callback):
        try:
            callback()
        except BaseException as exc:
            errors.append(exc)


if __name__ == "__main__":
    unittest.main()
