import unittest
from uuid import uuid4

from engine_v9.contracts import OperationStatus, RepositoryIdentity, SnapshotState
from engine_v9.jobs import JobLifecycle, JobState
from engine_v9.transfer import SourceDeleteOutcome, TransferItem, TransferPlan
from engine_v9.workflow_adapter import MockTransferBackend, MockTransferWorkflowAdapter


class MockTransferWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.src = RepositoryIdentity("alice", "source", 11)
        self.dst = RepositoryIdentity("bob", "destination", 22)
        self.src_snap = SnapshotState(self.src, "main", "src-head-1", True)
        self.dst_snap = SnapshotState(self.dst, "main", "dst-head-1", True)
        self.items = (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),)
        self.plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, self.items, move=True)

    def backend(self, **kwargs):
        values = dict(
            source_snapshot=self.src_snap,
            destination_snapshot=self.dst_snap,
            source_path_shas={"docs/a.txt": "blob-A"},
            destination_path_shas={"archive/a.txt": None},
        )
        values.update(kwargs)
        return MockTransferBackend(**values)

    def execute(self, backend, plan=None, src_paths=None, dst_paths=None):
        return MockTransferWorkflowAdapter(backend).execute(
            plan or self.plan,
            self.src_snap,
            self.dst_snap,
            src_paths if src_paths is not None else {"docs/a.txt": "blob-A"},
            dst_paths if dst_paths is not None else {"archive/a.txt": None},
        )

    def test_stage_hooks_cover_all_move_boundaries(self):
        stages = []
        backend = self.backend(stage_hook=stages.append)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(stages, [
            "preflight_started", "preflight_completed", "before_copy",
            "before_copy_effect", "after_copy_effect", "after_copy",
            "before_destination_verification", "after_destination_verification",
            "before_source_refresh", "after_source_refresh", "before_source_delete",
            "before_delete_effect", "after_delete_effect", "after_source_delete",
        ])

    def test_cancel_during_blocked_pre_copy_stage_prevents_mutation(self):
        import threading
        entered = threading.Event()
        release = threading.Event()

        def hook(stage):
            if stage == "before_copy":
                entered.set()
                self.assertTrue(release.wait(2))

        backend = self.backend(stage_hook=hook)
        job = JobLifecycle(self.plan.operation_id)
        results = []
        errors = []

        def run():
            try:
                results.append(MockTransferWorkflowAdapter(backend).execute(
                    self.plan, self.src_snap, self.dst_snap,
                    {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
                ))
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        self.assertTrue(entered.wait(2))
        self.assertTrue(job.request_cancel())
        release.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results[0].status, OperationStatus.CANCELLED)
        self.assertFalse(job.mutation_started)
        self.assertEqual(backend.calls, [])

    def test_cancel_during_blocked_pre_delete_stage_skips_delete(self):
        import threading
        entered = threading.Event()
        release = threading.Event()

        def hook(stage):
            if stage == "before_source_delete":
                entered.set()
                self.assertTrue(release.wait(2))

        backend = self.backend(stage_hook=hook)
        job = JobLifecycle(self.plan.operation_id)
        results = []
        errors = []

        def run():
            try:
                results.append(MockTransferWorkflowAdapter(backend).execute(
                    self.plan, self.src_snap, self.dst_snap,
                    {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
                ))
            except BaseException as exc:
                errors.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        self.assertTrue(entered.wait(2))
        self.assertFalse(job.request_cancel())  # Mutation already started; cancellation is cooperative only.
        self.assertTrue(job.cancel_requested)
        release.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results[0].status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertIn("docs/a.txt", backend.source_path_shas)
        self.assertNotIn("delete_source", [call[0] for call in backend.calls])

    def test_shutdown_cancellation_at_each_blocking_stage(self):
        import threading
        cases = (
            ("preflight_started", OperationStatus.CANCELLED, []),
            ("preflight_completed", OperationStatus.CANCELLED, []),
            ("after_copy", OperationStatus.PARTIAL, ["copy", "verify_destination"]),
            ("before_destination_verification", OperationStatus.PARTIAL, ["copy", "verify_destination"]),
            ("after_destination_verification", OperationStatus.PARTIAL, ["copy", "verify_destination"]),
            ("before_source_refresh", OperationStatus.PARTIAL, ["copy", "verify_destination"]),
            ("after_source_refresh", OperationStatus.PARTIAL, ["copy", "verify_destination", "refresh_source"]),
            ("before_source_delete", OperationStatus.PARTIAL, ["copy", "verify_destination", "refresh_source"]),
            ("after_source_delete", OperationStatus.SUCCESS, ["copy", "verify_destination", "refresh_source", "delete_source"]),
        )
        for stage, expected_status, expected_calls in cases:
            with self.subTest(stage=stage):
                entered = threading.Event()
                release = threading.Event()

                def hook(current):
                    if current == stage:
                        entered.set()
                        if not release.wait(2):
                            raise TimeoutError("test release timeout")

                backend = self.backend(stage_hook=hook)
                job = JobLifecycle(self.plan.operation_id)
                results, errors = [], []

                def run():
                    try:
                        results.append(MockTransferWorkflowAdapter(backend).execute(
                            self.plan, self.src_snap, self.dst_snap,
                            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
                        ))
                    except BaseException as exc:
                        errors.append(exc)

                thread = threading.Thread(target=run)
                thread.start()
                self.assertTrue(entered.wait(2), stage)
                job.request_cancel()
                release.set()
                thread.join(2)
                self.assertFalse(thread.is_alive(), stage)
                self.assertEqual(errors, [], stage)
                self.assertEqual(results[0].status, expected_status, stage)
                self.assertEqual([call[0] for call in backend.calls], expected_calls, stage)
                if stage == "after_source_delete":
                    self.assertNotIn("docs/a.txt", backend.source_path_shas)
                else:
                    self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_move_order_and_latest_head_are_explicit(self):
        backend = self.backend()
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(
            [call[0] for call in backend.calls],
            ["copy", "verify_destination", "refresh_source", "delete_source"],
        )
        self.assertEqual(backend.calls[-1], ("delete_source", "src-head-1"))

    def test_delete_uses_refreshed_latest_source_head(self):
        backend = self.backend(refreshed_source_head_sha="src-head-latest")
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(backend.calls[-1], ("delete_source", "src-head-latest"))

    def test_destination_conflict_stops_before_copy(self):
        backend = self.backend()
        with self.assertRaisesRegex(ValueError, "sudah ada"):
            self.execute(backend, dst_paths={"archive/a.txt": "occupied"})
        self.assertEqual(backend.calls, [])

    def test_copy_not_confirmed_never_verifies_or_deletes(self):
        backend = self.backend(copy_commit_sha=None)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.FAILED)
        self.assertEqual([call[0] for call in backend.calls], ["copy"])

    def test_destination_content_mismatch_never_refreshes_or_deletes(self):
        backend = self.backend()
        backend.destination_path_shas["archive/a.txt"] = "wrong-blob"
        backend.copy_to_destination = lambda plan: (
            backend.calls.append(("copy",)) or "mock-commit"
        )
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(
            [call[0] for call in backend.calls], ["copy", "verify_destination"]
        )

    def test_source_change_after_copy_blocks_delete(self):
        backend = self.backend(
            mutate_source_on_refresh={"docs/a.txt": "blob-B"}
        )
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(
            [call[0] for call in backend.calls],
            ["copy", "verify_destination", "refresh_source"],
        )
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_delete_failure_is_partial_without_rollback_or_retry(self):
        backend = self.backend(delete_outcome=SourceDeleteOutcome.FAILED)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(
            [call[0] for call in backend.calls].count("delete_source"), 1
        )
        self.assertIn("archive/a.txt", backend.destination_path_shas)
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_delete_uncertain_is_not_retried(self):
        backend = self.backend(delete_outcome=SourceDeleteOutcome.UNCERTAIN)
        result = self.execute(backend)
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(
            [call[0] for call in backend.calls].count("delete_source"), 1
        )

    def test_copy_only_never_refreshes_or_deletes_source(self):
        plan = TransferPlan(
            uuid4(), self.src_snap, self.dst_snap, self.items, move=False
        )
        backend = self.backend()
        result = self.execute(backend, plan=plan)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(
            [call[0] for call in backend.calls], ["copy", "verify_destination"]
        )
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_multi_file_move_verifies_all_items_before_deleting_any(self):
        items = (
            TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),
            TransferItem("docs/b.txt", "archive/b.txt", "blob-B"),
            TransferItem("images/c.png", "archive/c.png", "blob-C"),
        )
        plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, items, move=True)
        source = {"docs/a.txt": "blob-A", "docs/b.txt": "blob-B", "images/c.png": "blob-C"}
        destination = {"archive/a.txt": None, "archive/b.txt": None, "archive/c.png": None}
        backend = self.backend(source_path_shas=dict(source), destination_path_shas=dict(destination))
        result = MockTransferWorkflowAdapter(backend).execute(plan, self.src_snap, self.dst_snap, source, destination)
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual([call[0] for call in backend.calls], ["copy", "verify_destination", "refresh_source", "delete_source"])
        self.assertEqual(backend.source_path_shas, {})
        self.assertEqual({key: backend.destination_path_shas[key] for key in destination},
                         {"archive/a.txt": "blob-A", "archive/b.txt": "blob-B", "archive/c.png": "blob-C"})

    def test_one_bad_destination_blob_blocks_entire_multi_file_delete(self):
        items = (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),
                 TransferItem("docs/b.txt", "archive/b.txt", "blob-B"))
        plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, items, move=True)
        source = {"docs/a.txt": "blob-A", "docs/b.txt": "blob-B"}
        destination = {"archive/a.txt": None, "archive/b.txt": None}
        backend = self.backend(source_path_shas=dict(source), destination_path_shas=dict(destination))
        def incomplete_copy(_plan):
            backend.calls.append(("copy",))
            backend.destination_path_shas.update({"archive/a.txt": "blob-A", "archive/b.txt": "wrong-blob"})
            return "mock-commit"
        backend.copy_to_destination = incomplete_copy
        result = MockTransferWorkflowAdapter(backend).execute(plan, self.src_snap, self.dst_snap, source, destination)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertNotIn("delete_source", [call[0] for call in backend.calls])
        self.assertEqual(set(backend.source_path_shas), set(source))

    def test_one_changed_source_blocks_entire_multi_file_delete(self):
        items = (TransferItem("docs/a.txt", "archive/a.txt", "blob-A"),
                 TransferItem("docs/b.txt", "archive/b.txt", "blob-B"))
        plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, items, move=True)
        source = {"docs/a.txt": "blob-A", "docs/b.txt": "blob-B"}
        destination = {"archive/a.txt": None, "archive/b.txt": None}
        backend = self.backend(source_path_shas=dict(source), destination_path_shas=dict(destination),
                               mutate_source_on_refresh={"docs/b.txt": "blob-B-new"})
        result = MockTransferWorkflowAdapter(backend).execute(plan, self.src_snap, self.dst_snap, source, destination)
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertNotIn("delete_source", [call[0] for call in backend.calls])
        self.assertEqual(set(backend.source_path_shas), set(source))
    def test_cancel_before_copy_is_safe_and_performs_no_mutation(self):
        backend = self.backend(cancel_at="before_copy")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.CANCELLED)
        self.assertEqual(job.state, JobState.CANCELLED)
        self.assertFalse(job.mutation_started)
        self.assertEqual(backend.calls, [])

    def test_cancel_after_copy_verifies_destination_then_stops_before_refresh(self):
        backend = self.backend(cancel_at="after_copy")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertEqual([call[0] for call in backend.calls], ["copy", "verify_destination"])
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_cancel_after_destination_verification_stops_before_refresh(self):
        backend = self.backend(cancel_at="after_verify_destination")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertEqual([call[0] for call in backend.calls], ["copy", "verify_destination"])

    def test_cancel_after_source_refresh_stops_before_delete(self):
        backend = self.backend(cancel_at="after_refresh_source")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertEqual([call[0] for call in backend.calls],
                         ["copy", "verify_destination", "refresh_source"])

    def test_cancel_after_delete_started_reports_actual_success(self):
        backend = self.backend(cancel_at="after_delete")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(job.state, JobState.SUCCEEDED)
        self.assertTrue(job.cancel_requested)
        self.assertEqual([call[0] for call in backend.calls],
                         ["copy", "verify_destination", "refresh_source", "delete_source"])

    def test_cancel_after_delete_uncertain_preserves_uncertain_job_state(self):
        backend = self.backend(cancel_at="after_delete", delete_outcome=SourceDeleteOutcome.UNCERTAIN)
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)

    def test_copy_only_cancel_after_copy_finishes_verified_copy(self):
        copy_plan = TransferPlan(uuid4(), self.src_snap, self.dst_snap, self.items, move=False)
        backend = self.backend(cancel_at="after_copy")
        job = JobLifecycle(copy_plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            copy_plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.SUCCESS)
        self.assertEqual(job.state, JobState.SUCCEEDED)
        self.assertTrue(job.cancel_requested)
        self.assertEqual([call[0] for call in backend.calls], ["copy", "verify_destination"])
    def test_copy_timeout_is_uncertain_and_never_retried(self):
        backend = self.backend(raise_at="copy_after")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)
        self.assertEqual([call[0] for call in backend.calls], ["copy"])
        self.assertIn("archive/a.txt", backend.destination_path_shas)
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_destination_verification_timeout_stops_before_source_refresh(self):
        backend = self.backend(raise_at="verify_destination")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertEqual([call[0] for call in backend.calls], ["copy", "verify_destination"])
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_source_refresh_timeout_stops_before_delete(self):
        backend = self.backend(raise_at="refresh_source")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertEqual([call[0] for call in backend.calls],
                         ["copy", "verify_destination", "refresh_source"])
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_delete_timeout_before_effect_is_uncertain_without_retry(self):
        backend = self.backend(raise_at="delete_before")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)
        self.assertEqual([call[0] for call in backend.calls].count("delete_source"), 1)
        self.assertIn("docs/a.txt", backend.source_path_shas)

    def test_delete_timeout_after_effect_is_uncertain_without_retry(self):
        backend = self.backend(raise_at="delete_after")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)
        self.assertEqual([call[0] for call in backend.calls].count("delete_source"), 1)
        self.assertNotIn("docs/a.txt", backend.source_path_shas)

    def test_copy_timeout_before_effect_is_conservatively_uncertain(self):
        backend = self.backend(raise_at="copy_before")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)
        self.assertEqual([call[0] for call in backend.calls], ["copy"])
        self.assertIn("docs/a.txt", backend.source_path_shas)
    def test_adapter_rejects_second_execution(self):
        backend = self.backend()
        adapter = MockTransferWorkflowAdapter(backend)
        args = (
            self.plan,
            self.src_snap,
            self.dst_snap,
            {"docs/a.txt": "blob-A"},
            {"archive/a.txt": None},
        )
        adapter.execute(*args)
        with self.assertRaisesRegex(RuntimeError, "satu workflow"):
            adapter.execute(*args)
        self.assertEqual(
            [call[0] for call in backend.calls].count("delete_source"), 1
        )

    def test_cancel_after_copy_and_verification_timeout_finishes_partial(self):
        backend = self.backend(cancel_at="after_copy", raise_at="verify_destination")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertTrue(job.cancel_requested)
        self.assertEqual(job.progress, 45)
        self.assertIn("docs/a.txt", backend.source_path_shas)
        self.assertNotIn("delete_source", [call[0] for call in backend.calls])

    def test_cancel_after_source_refresh_prevents_delete_even_if_delete_would_timeout(self):
        backend = self.backend(cancel_at="after_refresh_source", raise_at="delete_before")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.PARTIAL)
        self.assertEqual(job.state, JobState.PARTIAL)
        self.assertTrue(job.cancel_requested)
        self.assertEqual(job.progress, 65)
        self.assertNotIn("delete_source", [call[0] for call in backend.calls])

    def test_cancel_after_delete_and_lost_response_remains_uncertain(self):
        backend = self.backend(cancel_at="after_delete", raise_at="delete_after")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)
        self.assertTrue(job.cancel_requested)
        self.assertEqual(job.progress, 85)
        self.assertNotIn("docs/a.txt", backend.source_path_shas)
        self.assertEqual([call[0] for call in backend.calls].count("delete_source"), 1)

    def test_cancel_before_copy_prevents_injected_copy_timeout(self):
        backend = self.backend(cancel_at="before_copy", raise_at="copy_before")
        job = JobLifecycle(self.plan.operation_id)
        result = MockTransferWorkflowAdapter(backend).execute(
            self.plan, self.src_snap, self.dst_snap,
            {"docs/a.txt": "blob-A"}, {"archive/a.txt": None}, job=job
        )
        self.assertEqual(result.status, OperationStatus.CANCELLED)
        self.assertEqual(job.state, JobState.CANCELLED)
        self.assertEqual(job.progress, 10)
        self.assertEqual(backend.calls, [])

if __name__ == "__main__":
    unittest.main()
