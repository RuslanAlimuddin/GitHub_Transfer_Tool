import unittest
from uuid import uuid4
from engine_v9 import ContractError
from engine_v9.jobs import JobLifecycle, JobState
from engine_v9.transport import ScriptedMockTransport, execute_with_safe_retry
from engine_v9.validation import (validate_branch_name, validate_repository_path, repository_path_collision_key, validate_path_set_no_collisions)

class ValidationTests(unittest.TestCase):
    def test_valid_branch(self):
        self.assertEqual(validate_branch_name("feature/v9-engine"), "feature/v9-engine")

    def test_rejects_invalid_branch_patterns(self):
        for value in ("", "-bad", "bad name", "bad..name", "bad//name", "bad.lock", "a@{b}", "a\\b"):
            with self.subTest(value=value), self.assertRaises(ContractError):
                validate_branch_name(value)

    def test_valid_repository_path(self):
        self.assertEqual(validate_repository_path("docs/guide-v9.md"), "docs/guide-v9.md")

    def test_rejects_traversal_and_windows_reserved_names(self):
        for value in ("../secret.txt", "a//b", "folder/CON.txt", "file.txt.", "a\\b", "C:/temp"):
            with self.subTest(value=value), self.assertRaises(ContractError):
                validate_repository_path(value)

class JobLifecycleTests(unittest.TestCase):
    def test_safe_cancel_before_mutation(self):
        job = JobLifecycle(uuid4())
        job.start()
        self.assertTrue(job.request_cancel())
        self.assertEqual(job.state, JobState.CANCELLED)

    def test_cancel_after_mutation_is_uncertain_not_cancelled(self):
        job = JobLifecycle(uuid4())
        job.start()
        job.mark_mutation_started()
        self.assertFalse(job.request_cancel())
        self.assertEqual(job.state, JobState.CANCELLING)
        job.finish(JobState.UNCERTAIN)
        self.assertEqual(job.state, JobState.UNCERTAIN)

    def test_progress_is_monotonic(self):
        job = JobLifecycle(uuid4())
        job.start()
        job.update_progress(40, "upload")
        with self.assertRaises(ContractError):
            job.update_progress(20, "rollback")

    def test_terminal_result_partial_and_uncertain_are_supported(self):
        for state in (JobState.PARTIAL, JobState.UNCERTAIN):
            job = JobLifecycle(uuid4())
            job.start()
            job.finish(state)
            self.assertEqual(job.state, state)

class MockTransportTests(unittest.TestCase):
    def test_post_timeout_is_not_retried(self):
        mock = ScriptedMockTransport([TimeoutError("simulated")])
        result = execute_with_safe_retry(mock, "POST", "/git/refs")
        self.assertEqual(result.status, "uncertain")
        self.assertEqual(result.attempts, 1)
        self.assertEqual(len(mock.calls), 1)

    def test_get_timeout_retries_within_limit(self):
        mock = ScriptedMockTransport([TimeoutError(), (200, "ok")])
        result = execute_with_safe_retry(mock, "GET", "/repos")
        self.assertEqual(result.status, "success")
        self.assertEqual(result.attempts, 2)

    def test_post_503_is_not_retried(self):
        mock = ScriptedMockTransport([(503, "server error")])
        result = execute_with_safe_retry(mock, "POST", "/contents")
        self.assertEqual(result.status, "uncertain")
        self.assertEqual(result.attempts, 1)

    def test_case_insensitive_path_collision_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "bertabrakan"):
            validate_path_set_no_collisions(["Dokumen/Readme.txt", "dokumen/README.TXT"], "Path uji")

    def test_unicode_normalization_collision_is_rejected(self):
        composed = "caf\u00e9.txt"
        decomposed = "cafe\u0301.txt"
        self.assertEqual(repository_path_collision_key(composed), repository_path_collision_key(decomposed))
        with self.assertRaisesRegex(ContractError, "Unicode"):
            validate_path_set_no_collisions([composed, decomposed])

    def test_file_and_folder_prefix_collision_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "file dan folder"):
            validate_path_set_no_collisions(["laporan", "laporan/data.txt"])
    def test_rejects_control_characters(self):
        with self.assertRaises(ContractError):
            validate_branch_name("bad\x01name")
        with self.assertRaises(ContractError):
            validate_repository_path("bad\x01name")

if __name__ == "__main__":
    unittest.main()
