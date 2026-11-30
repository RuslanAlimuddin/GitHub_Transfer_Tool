"""Unit tests for the V9 job lifecycle safety invariants."""
import unittest
from uuid import uuid4

from engine_v9.contracts import ContractError
from engine_v9.jobs import JobLifecycle, JobState


class JobLifecycleSafetyTests(unittest.TestCase):
    def make_job(self):
        return JobLifecycle(uuid4())

    def test_mutated_job_cannot_be_finalized_as_cancelled(self):
        job = self.make_job()
        job.start()
        job.mark_mutation_started()
        self.assertFalse(job.request_cancel())
        with self.assertRaisesRegex(ContractError, "tidak boleh berakhir sebagai cancelled"):
            job.finish(JobState.CANCELLED)
        self.assertEqual(job.state, JobState.CANCELLING)

    def test_cancel_before_mutation_must_finish_cancelled(self):
        job = self.make_job()
        job.start()
        self.assertTrue(job.request_cancel())
        with self.assertRaises(ContractError):
            job.finish(JobState.FAILED)
        job.finish(JobState.CANCELLED)
        self.assertEqual(job.state, JobState.CANCELLED)

    def test_progress_must_be_monotonic_and_reject_boolean(self):
        job = self.make_job()
        job.start()
        job.update_progress(10, "preflight")
        with self.assertRaises(ContractError):
            job.update_progress(9, "regression")
        with self.assertRaises(ContractError):
            job.update_progress(True, "boolean is not a percentage")
        job.update_progress(20, "copy")
        self.assertEqual(job.progress, 20)

    def test_progress_cannot_change_after_terminal_state(self):
        job = self.make_job()
        job.start()
        job.finish(JobState.FAILED)
        with self.assertRaises(ContractError):
            job.update_progress(10, "late update")


if __name__ == "__main__":
    unittest.main()
