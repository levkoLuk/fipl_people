import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bootstrap.sh"
BASH = shutil.which("bash")
requires_posix_bash = unittest.skipUnless(
    BASH and os.name != "nt", "POSIX bash is required to execute the installer"
)


class BootstrapScriptTests(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(
            [BASH, str(SCRIPT), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )

    @requires_posix_bash
    def test_shell_syntax(self):
        result = subprocess.run(
            [BASH, "-n", str(SCRIPT)], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @requires_posix_bash
    def test_help_lists_required_options(self):
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for option in (
            "--host",
            "--email",
            "--repo",
            "--env-file",
            "--generate-env",
            "--policy-labels",
            "--backup-dir",
            "--backup-size",
            "--require-backup-mount",
            "--ci-pubkey",
            "--known-hosts-file",
            "--skip-deploy",
            "--skip-certbot",
        ):
            self.assertIn(option, result.stdout)

    @requires_posix_bash
    def test_unknown_option_is_rejected(self):
        result = self.run_script("--definitely-not-an-option")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown argument", result.stderr)

    @requires_posix_bash
    def test_requires_root_before_touching_the_system(self):
        if getattr(os, "geteuid", lambda: -1)() == 0:
            self.skipTest("running as root")
        result = self.run_script(
            "--host", "app.example.invalid",
            "--email", "admin@example.invalid",
            "--repo", "https://example.invalid/repo.git",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("run as root", result.stderr)

    def test_reviewed_install_contract(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("\r\n", text)
        for needle in (
            "set -euo pipefail",
            "/usr/local/sbin/fiplhub-control",
            "/usr/local/lib/fiplhub/entrypoint.py",
            "/etc/fiplhub/compatible-migrations.json",
            "/etc/letsencrypt/renewal-hooks/deploy/fiplhub",
            "certbot.timer",
            "authorized_keys",
            "ENABLE_PRODUCTION_DEPLOY",
            "mountpoint -q",
            "first deploy requires --policy-labels",
            "mkfs.ext4",
            "--require-backup-mount",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_secrets_are_not_passed_on_the_command_line(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for unsafe in ("--password", "--secret", "--token"):
            with self.subTest(flag=unsafe):
                self.assertNotIn(unsafe, text)

    def policy_writer_code(self):
        text = SCRIPT.read_text(encoding="utf-8")
        match = re.search(r"<<'PY'\n(.*?)\nPY\n", text, re.S)
        self.assertIsNotNone(match, "embedded policy writer not found")
        return match.group(1)

    def run_policy_writer(self, policy, labels, sha):
        env = {
            **os.environ,
            "SHA": sha,
            "LABELS_FILE": str(labels),
            "POLICY": str(policy),
        }
        subprocess.run(
            [sys.executable, "-"],
            input=self.policy_writer_code(),
            text=True,
            env=env,
            check=True,
            timeout=30,
            capture_output=True,
        )

    def test_embedded_policy_writer_records_bootstrap_and_preserves_releases(self):
        sha = "c" * 40
        earlier = "a" * 40
        with tempfile.TemporaryDirectory() as tmp:
            policy = Path(tmp) / "compatible-migrations.json"
            labels = Path(tmp) / "labels"
            labels.write_text("accounts.0001_initial\ncatalog.0002_add\n", encoding="utf-8")
            policy.write_text(
                json.dumps({"releases": {earlier: {"expand": []}}}), encoding="utf-8"
            )
            self.run_policy_writer(policy, labels, sha)
            data = json.loads(policy.read_text(encoding="utf-8"))
        self.assertEqual(
            data["bootstrap"][sha], ["accounts.0001_initial", "catalog.0002_add"]
        )
        self.assertIn(earlier, data["releases"])

    def test_embedded_policy_writer_rejects_empty_labels(self):
        sha = "d" * 40
        with tempfile.TemporaryDirectory() as tmp:
            policy = Path(tmp) / "compatible-migrations.json"
            labels = Path(tmp) / "labels"
            labels.write_text("\n", encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_policy_writer(policy, labels, sha)
