import unittest

from engine_v9.recovery_center_presentation import RecoveryCenterView
from engine_v9.recovery_center_render_adapter import (
    RecoveryCenterRenderAdapter,
    RecoveryCenterRenderStatus,
)


def make_view(summary):
    return RecoveryCenterView(
        contract_version=1,
        read_only=True,
        host_state_label="Siap",
        banners=(),
        journal_status_label="Tersedia",
        summary=summary,
        operations=(),
        quarantined_resources=(),
        empty_state_message="Kosong",
        footer_guidance="Read-only",
        available_actions=(),
    )


class FakeRenderPort:
    def __init__(self):
        self.visible = None
        self.staged = None
        self.fail_prepare = False
        self.fail_commit = False
        self.fail_rollback = False
        self.events = []

    def prepare(self, view):
        self.events.append("prepare")
        if self.fail_prepare:
            raise RuntimeError("private prepare detail")
        self.staged = view
        return view

    def commit(self, prepared):
        self.events.append("commit")
        # Model a partially applied widget update before a failure.
        self.visible = prepared
        if self.fail_commit:
            raise RuntimeError("private commit detail")

    def rollback(self, prepared):
        self.events.append("rollback")
        if self.fail_rollback:
            raise RuntimeError("private rollback detail")
        self.visible = None if self.staged is None else self._previous
        self.staged = None

    @property
    def _previous(self):
        return getattr(self, "previous", None)


class RecoveryCenterRenderAdapterTests(unittest.TestCase):
    def setUp(self):
        self.port = FakeRenderPort()
        self.adapter = RecoveryCenterRenderAdapter(self.port)

    def test_successful_view_is_committed_and_becomes_last_good(self):
        view = make_view("request A")
        result = self.adapter.present(view)
        self.assertEqual(result.status, RecoveryCenterRenderStatus.COMMITTED)
        self.assertEqual(result.error_code, "NONE")
        self.assertIs(self.adapter.current_view, view)
        self.assertIs(self.adapter.last_good_view, view)
        self.assertIs(self.port.visible, view)

    def test_prepare_failure_does_not_change_visible_or_last_good_view(self):
        first = make_view("trusted")
        self.adapter.present(first)
        self.port.previous = first
        self.port.fail_prepare = True
        result = self.adapter.present(make_view("new"))
        self.assertEqual(result.error_code, "PRESENTATION_PREPARE_FAILED")
        self.assertIs(self.adapter.current_view, first)
        self.assertIs(self.adapter.last_good_view, first)
        self.assertIs(self.port.visible, first)

    def test_commit_failure_rolls_back_partial_widget_changes(self):
        first = make_view("trusted")
        self.adapter.present(first)
        self.port.previous = first
        self.port.fail_commit = True
        result = self.adapter.present(make_view("partial new"))
        self.assertEqual(result.status, RecoveryCenterRenderStatus.FAILED_ROLLED_BACK)
        self.assertEqual(result.error_code, "PRESENTATION_COMMIT_FAILED")
        self.assertIs(self.port.visible, first)
        self.assertIs(self.adapter.current_view, first)
        self.assertIs(self.adapter.last_good_view, first)
        self.assertFalse(self.adapter.state_unknown)

    def test_rollback_failure_marks_visible_state_unknown_and_keeps_last_good(self):
        first = make_view("trusted")
        self.adapter.present(first)
        self.port.previous = first
        self.port.fail_commit = True
        self.port.fail_rollback = True
        result = self.adapter.present(make_view("uncertain"))
        self.assertEqual(result.status, RecoveryCenterRenderStatus.STATE_UNKNOWN)
        self.assertEqual(result.error_code, "PRESENTATION_ROLLBACK_FAILED")
        self.assertIsNone(self.adapter.current_view)
        self.assertIs(self.adapter.last_good_view, first)
        self.assertTrue(self.adapter.state_unknown)

    def test_successful_full_replacement_recovers_unknown_presentation_state(self):
        self.port.fail_commit = True
        self.port.fail_rollback = True
        self.adapter.present(make_view("uncertain"))
        self.port.fail_commit = False
        self.port.fail_rollback = False
        replacement = make_view("full replacement")
        result = self.adapter.present(replacement)
        self.assertEqual(result.status, RecoveryCenterRenderStatus.COMMITTED)
        self.assertIs(self.adapter.current_view, replacement)
        self.assertFalse(self.adapter.state_unknown)

    def test_failed_full_replacement_after_unknown_keeps_unknown_even_if_rollback_returns(self):
        self.port.fail_commit = True
        self.port.fail_rollback = True
        self.adapter.present(make_view("uncertain"))
        self.assertTrue(self.adapter.state_unknown)
        self.port.fail_rollback = False
        result = self.adapter.present(make_view("retry failed"))
        self.assertEqual(result.status, RecoveryCenterRenderStatus.STATE_UNKNOWN)
        self.assertEqual(result.error_code, "PRESENTATION_STATE_REMAINS_UNKNOWN")
        self.assertTrue(self.adapter.state_unknown)
        self.assertIsNone(self.adapter.current_view)
        self.assertIsNone(result.current_view)
        self.assertIsNone(self.port.visible)

    def test_prepare_failure_after_unknown_preserves_unknown_and_last_good(self):
        trusted = make_view("trusted")
        self.adapter.present(trusted)
        self.port.previous = trusted
        self.port.fail_commit = True
        self.port.fail_rollback = True
        self.adapter.present(make_view("uncertain"))
        self.assertTrue(self.adapter.state_unknown)
        self.port.fail_commit = False
        self.port.fail_prepare = True
        result = self.adapter.present(make_view("retry"))
        self.assertTrue(self.adapter.state_unknown)
        self.assertIsNone(self.adapter.current_view)
        self.assertIs(self.adapter.last_good_view, trusted)
        self.assertEqual(result.error_code, "PRESENTATION_PREPARE_FAILED")

    def test_invalid_payload_is_not_forwarded_to_render_port(self):
        result = self.adapter.present(object())
        self.assertEqual(result.error_code, "PRESENTATION_PAYLOAD_INVALID")
        self.assertEqual(self.port.events, [])
        self.assertIsNone(self.adapter.current_view)

    def test_error_codes_never_include_exception_details(self):
        self.port.fail_prepare = True
        result = self.adapter.present(make_view("safe"))
        self.assertNotIn("private", result.error_code)
        self.assertNotIn("detail", result.error_code)


if __name__ == "__main__":
    unittest.main()
