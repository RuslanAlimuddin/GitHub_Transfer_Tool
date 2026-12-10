"""Deterministic controller -> transactional render integration tests."""
import unittest

from engine_v9.recovery_center_presentation import RecoveryCenterView
from engine_v9.recovery_center_render_adapter import RecoveryCenterRenderAdapter
from engine_v9.recovery_center_render_consumer import RecoveryCenterRenderConsumer
from engine_v9.recovery_center_tk_controller import RecoveryCenterRefreshState, RecoveryCenterTkController
from engine_v9.recovery_diagnostics_service import RecoveryDiagnosticsResult


def make_view(label):
    return RecoveryCenterView(1, True, "Siap", (), "Tersedia", label, (), (), "Kosong", "Read-only", ())


class Scheduler:
    def __init__(self):
        self.callbacks, self.count = {}, 0
    def after(self, _ms, callback):
        self.count += 1
        self.callbacks[self.count] = callback
        return self.count
    def after_cancel(self, token):
        self.callbacks.pop(token, None)
    def fire(self):
        token = next(iter(self.callbacks))
        self.callbacks.pop(token)()


class Diagnostics:
    def __init__(self):
        self.next_id, self.result = 0, None
    def request_refresh(self):
        self.next_id += 1
        return self.next_id
    def poll_result(self):
        result, self.result = self.result, None
        return result


class Port:
    def __init__(self):
        self.visible = self.previous = None
        self.fail_commit = self.fail_rollback = False
    def prepare(self, view):
        self.previous = self.visible
        return view
    def commit(self, prepared):
        self.visible = prepared
        if self.fail_commit:
            raise RuntimeError("private branch identifier")
    def rollback(self, _prepared):
        if self.fail_rollback:
            raise RuntimeError("private rollback detail")
        self.visible = self.previous


class Orchestrator:
    def begin_shutdown(self):
        pass


class ControllerRenderIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.scheduler, self.diagnostics, self.port = Scheduler(), Diagnostics(), Port()
        self.adapter = RecoveryCenterRenderAdapter(self.port)
        self.controller = RecoveryCenterTkController(
            self.diagnostics, Orchestrator(), self.scheduler,
            on_result=RecoveryCenterRenderConsumer(self.adapter),
            on_shutdown_blocked=lambda _message: None, on_destroy=lambda: None,
        )
        self.controller.start_polling()

    def deliver(self, result):
        self.diagnostics.result = result
        self.scheduler.fire()

    def test_loaded_requires_committed_render(self):
        request, view = self.controller.request_refresh(), make_view("current")
        self.deliver(RecoveryDiagnosticsResult(request, "ok", view, "NONE"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.LOADED)
        self.assertIs(self.adapter.current_view, view)
        self.assertIs(self.adapter.last_good_view, view)
        self.assertIs(self.port.visible, view)

    def test_stale_requires_committed_visibly_marked_snapshot(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.deliver(RecoveryDiagnosticsResult(second, "error", None, "DIAGNOSTICS_REFRESH_FAILED"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.STALE)
        self.assertIs(self.controller.last_good_result.view, trusted)
        self.assertIsNot(self.adapter.current_view, trusted)
        self.assertEqual(self.adapter.current_view.banners[-1].code, "RECOVERY_CENTER_SNAPSHOT_STALE")
        self.assertIs(self.adapter.last_good_view, self.adapter.current_view)

    def test_commit_failure_with_successful_rollback_sets_error(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.port.fail_commit = True
        self.deliver(RecoveryDiagnosticsResult(second, "ok", make_view("new"), "NONE"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIs(self.adapter.current_view, trusted)
        self.assertIs(self.adapter.last_good_view, trusted)
        self.assertIs(self.port.visible, trusted)
        self.assertEqual(self.controller.last_good_result.request_id, first)

    def test_rollback_failure_sets_error_and_render_state_unknown(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.port.fail_commit = self.port.fail_rollback = True
        self.deliver(RecoveryDiagnosticsResult(second, "ok", make_view("partial"), "NONE"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertTrue(self.adapter.state_unknown)
        self.assertIsNone(self.adapter.current_view)
        self.assertIs(self.adapter.last_good_view, trusted)
        self.assertEqual(self.controller.last_good_result.request_id, first)

    def test_stale_retry_after_unknown_commits_full_replacement_or_remains_unknown(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.port.fail_commit = self.port.fail_rollback = True
        self.deliver(RecoveryDiagnosticsResult(second, "ok", make_view("partial"), "NONE"))
        self.assertTrue(self.adapter.state_unknown)
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)

        third = self.controller.request_refresh()
        # Diagnostics failure asks the consumer to render a stale full replacement.
        self.port.fail_commit = self.port.fail_rollback = False
        self.deliver(RecoveryDiagnosticsResult(third, "error", None, "DIAGNOSTICS_REFRESH_FAILED"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.STALE)
        self.assertFalse(self.adapter.state_unknown)
        self.assertIsNotNone(self.adapter.current_view)
        self.assertEqual(self.adapter.current_view.summary, "trusted")
        self.assertEqual(self.adapter.current_view.banners[-1].code, "RECOVERY_CENTER_SNAPSHOT_STALE")

    def test_stale_retry_after_unknown_failed_commit_remains_error_unknown(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.port.fail_commit = self.port.fail_rollback = True
        self.deliver(RecoveryDiagnosticsResult(second, "ok", make_view("partial"), "NONE"))
        third = self.controller.request_refresh()
        self.port.fail_commit = True
        self.port.fail_rollback = False
        self.deliver(RecoveryDiagnosticsResult(third, "error", None, "DIAGNOSTICS_REFRESH_FAILED"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertTrue(self.adapter.state_unknown)
        self.assertIsNone(self.adapter.current_view)
        self.assertIs(self.adapter.last_good_view, trusted)

    def test_stale_commit_failure_never_sets_stale(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.port.fail_commit = True
        self.deliver(RecoveryDiagnosticsResult(second, "error", None, "DIAGNOSTICS_REFRESH_FAILED"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIs(self.adapter.current_view, trusted)


    def test_success_unknown_retry_success_then_stale_preserves_last_good_data(self):
        first, original = self.controller.request_refresh(), make_view("original")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", original, "NONE"))
        self.assertIs(self.controller.last_good_result.view, original)

        second = self.controller.request_refresh()
        self.port.fail_commit = self.port.fail_rollback = True
        self.deliver(RecoveryDiagnosticsResult(second, "ok", make_view("partial"), "NONE"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertTrue(self.adapter.state_unknown)
        self.assertIs(self.controller.last_good_result.view, original)

        third, replacement = self.controller.request_refresh(), make_view("replacement")
        self.port.fail_commit = self.port.fail_rollback = False
        self.deliver(RecoveryDiagnosticsResult(third, "ok", replacement, "NONE"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.LOADED)
        self.assertFalse(self.adapter.state_unknown)
        self.assertIs(self.controller.last_good_result.view, replacement)
        self.assertIs(self.adapter.current_view, replacement)

        fourth = self.controller.request_refresh()
        self.deliver(RecoveryDiagnosticsResult(fourth, "error", None, "DIAGNOSTICS_REFRESH_FAILED"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.STALE)
        self.assertIs(self.controller.last_good_result.view, replacement)
        self.assertIsNot(self.controller.last_good_result.view, self.adapter.current_view)
        self.assertEqual(self.adapter.current_view.summary, "replacement")
        self.assertEqual(self.adapter.current_view.banners[-1].code, "RECOVERY_CENTER_SNAPSHOT_STALE")

    def test_invalid_diagnostics_payload_after_success_renders_stale_without_replacing_last_good(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        secret = "private-repo branch-secret 550e8400-e29b-41d4-a716-446655440000"
        self.deliver(RecoveryDiagnosticsResult(second, "ok", {"bad": secret}, secret))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.STALE)
        self.assertIs(self.controller.last_good_result.view, trusted)
        self.assertEqual(self.adapter.current_view.summary, "trusted")
        self.assertEqual(self.adapter.current_view.banners[-1].code, "RECOVERY_CENTER_SNAPSHOT_STALE")
        self.assertNotIn(secret, repr(self.adapter.current_view))
        self.assertNotIn(secret, repr(self.controller.last_good_result))

    def test_stale_retry_commit_failure_keeps_both_last_good_records(self):
        first, trusted = self.controller.request_refresh(), make_view("trusted")
        self.deliver(RecoveryDiagnosticsResult(first, "ok", trusted, "NONE"))
        second = self.controller.request_refresh()
        self.port.fail_commit = True
        self.deliver(RecoveryDiagnosticsResult(second, "error", None, "DIAGNOSTICS_REFRESH_FAILED"))
        self.assertEqual(self.controller.refresh_state, RecoveryCenterRefreshState.ERROR)
        self.assertIs(self.controller.last_good_result.view, trusted)
        self.assertIs(self.adapter.last_good_view, trusted)
        self.assertIs(self.adapter.current_view, trusted)
