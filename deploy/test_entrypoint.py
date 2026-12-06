import os
import subprocess
import unittest
from unittest.mock import patch

from deploy import entrypoint

SHA = "a" * 40


class EntrypointTests(unittest.TestCase):
    @patch("deploy.entrypoint.subprocess.run")
    def test_rejects_commands_other_than_full_sha_deploy(self, run):
        for command in ("deploy abc123", f"deploy {SHA}; true", "rollback", "sh", ""):
            with self.subTest(command=command), patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": command}):
                self.assertEqual(entrypoint.main(), 64)
        run.assert_not_called()

    @patch("deploy.entrypoint.subprocess.run")
    def test_submits_managed_job_and_propagates_result(self, run):
        with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": f"deploy {SHA}"}):
            self.assertEqual(entrypoint.main(), 0)
            run.assert_called_once_with(["/usr/bin/sudo", "-n", "/usr/local/sbin/fiplhub-control",
                                         "deploy", SHA], check=True, timeout=23 * 60)
            run.side_effect = subprocess.CalledProcessError(1, "systemctl")
            self.assertEqual(entrypoint.main(), 1)
