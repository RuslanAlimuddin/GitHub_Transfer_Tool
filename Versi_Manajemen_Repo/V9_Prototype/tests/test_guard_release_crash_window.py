"""Windows process-crash coverage for the mutex release/handle-close gap."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from uuid import uuid4

from engine_v9.instance_guard import SingleInstanceGuard


_CHILD = r"""
import os
import sys
from engine_v9.instance_guard import SingleInstanceGuard

guard = SingleInstanceGuard(sys.argv[1]).acquire()
backend = guard._backend
# Reproduce the exact native boundary: ReleaseMutex succeeded, but
# CloseHandle has not yet been called when the process terminates.
if not backend._kernel32.ReleaseMutex(backend._handle):
    os._exit(88)
os._exit(77)
"""


@unittest.skipUnless(os.name == "nt", "Requires a real Windows named mutex.")
class GuardReleaseCrashWindowTests(unittest.TestCase):
    def test_process_exit_after_release_before_close_allows_new_owner(self):
        name = "Local\\GitHubTransferTool.V9.CrashWindow." + uuid4().hex
        prototype_root = Path(__file__).resolve().parents[1]
        completed = subprocess.run(
            [sys.executable, "-c", _CHILD, name],
            cwd=str(prototype_root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(
            completed.returncode,
            77,
            f"Child did not exit in the release/close gap: {completed.stderr!r}",
        )

        # Process termination closes its outstanding handle. The mutex must
        # be acquirable even though the child never reached CloseHandle.
        replacement = SingleInstanceGuard(name).acquire()
        self.assertEqual(replacement.ownership_state, "HELD")
        replacement.close()
        self.assertEqual(replacement.ownership_state, "RELEASED")


if __name__ == "__main__":
    unittest.main()
