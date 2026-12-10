import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from deploy import runtime
from deploy.transaction import DeploymentError, Transaction

OLD = "a" * 40
NEW = "b" * 40


@unittest.skipUnless(runtime.fcntl, "Linux release filesystem semantics required")
class TransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = runtime.Paths(root=root / "srv", state=root / "state")
        for sha in (OLD, NEW):
            release = self.paths.releases / sha
            release.mkdir(parents=True)
            (release / ".complete").write_text(sha + "\n", encoding="ascii")
        runtime.switch_current(self.paths.current, self.paths.releases / OLD)
        runtime.atomic_json(self.paths.last_good, [OLD])
        env = patch.dict(os.environ, DJANGO_DEBUG="false", DJANGO_DB_ENGINE="postgresql",
                         DJANGO_MEDIA_STORAGE="yandex")
        env.start()
        self.addCleanup(env.stop)
        self.job = Transaction(self.paths)
        self.job.fetch_exact = Mock()
        self.job.manage = Mock(return_value="[X]  accounts.0001_initial\n")
        self.job.classify = Mock(return_value={"auto": [], "review": []})
        self.job.restart = Mock()
        self.job.smoke = Mock()
        start = patch("deploy.runtime.start_candidate", return_value=Mock(poll=Mock(return_value=None)))
        stop = patch("deploy.runtime.stop_candidate")
        self.start_candidate = start.start()
        stop.start()
        self.addCleanup(start.stop)
        self.addCleanup(stop.stop)

    def test_stale_sha_does_not_prepare(self):
        self.job.fetch_exact.side_effect = DeploymentError("stale")
        with self.assertRaises(DeploymentError):
            self.job.deploy(NEW)
        self.job.manage.assert_not_called()
        self.assertEqual(runtime.selected_sha(self.paths), OLD)

    def test_post_switch_failure_restores_and_suppresses(self):
        self.job.smoke.side_effect = [None, DeploymentError("HTTPS failed"), None]
        with self.assertRaisesRegex(DeploymentError, "HTTPS failed"):
            self.job.deploy(NEW)
        self.assertEqual(runtime.selected_sha(self.paths), OLD)
        self.assertEqual(self.job.restart.call_count, 2)
        self.job.smoke.assert_called_with(OLD)
        self.assertFalse(self.paths.pending.exists())
        with self.assertRaisesRegex(DeploymentError, "suppressed"):
            self.job.deploy(NEW)

    def test_boot_recovers_pointer_before_starting_application(self):
        runtime.atomic_json(self.paths.pending, {"operation": "deploy", "target": NEW,
                            "committed": [OLD, NEW], "switching": True, "database": False})
        runtime.switch_current(self.paths.current, self.paths.releases / NEW)
        self.job.recover(boot=True)
        self.assertEqual(runtime.selected_sha(self.paths), OLD)
        self.job.restart.assert_not_called()
        self.assertTrue(self.paths.pending.exists())
        self.job.recover()
        self.job.smoke.assert_called_with(OLD)
        self.assertFalse(self.paths.pending.exists())

    def test_manual_rollback_does_not_run_migrations(self):
        self.job.deploy(NEW)
        self.job.manage.reset_mock()
        self.job.rollback()
        self.job.manage.assert_not_called()
        self.assertEqual(runtime.selected_sha(self.paths), OLD)
        self.assertIn(NEW, runtime.read_json(self.paths.failed))

    def test_failed_manual_rollback_preserves_history(self):
        self.job.deploy(NEW)
        self.job.smoke.side_effect = [DeploymentError("old release failed"), None]
        with self.assertRaisesRegex(DeploymentError, "old release failed"):
            self.job.rollback()
        self.assertEqual(runtime.selected_sha(self.paths), NEW)
        self.assertEqual(runtime.read_json(self.paths.last_good), [OLD, NEW])

    def test_failed_recovery_retains_pending_state(self):
        self.job.smoke.side_effect = [None, DeploymentError("candidate failed"), DeploymentError("old release failed")]
        with self.assertRaisesRegex(DeploymentError, "ALERT: recovery failed"):
            self.job.deploy(NEW)
        self.assertEqual(runtime.selected_sha(self.paths), OLD)
        self.assertTrue(self.paths.pending.exists())

    @patch("deploy.transaction.validate")
    def test_first_deploy_failure_unselects_candidate_and_stops_app(self, validate):
        runtime.durable_unlink(self.paths.current)
        runtime.durable_unlink(self.paths.last_good)
        self.job.backup = Mock()
        self.job.smoke.side_effect = [None, DeploymentError("HTTPS failed")]
        with self.assertRaisesRegex(DeploymentError, "HTTPS failed"):
            self.job.deploy(NEW)
        self.job.backup.assert_called_once_with(NEW)
        self.job.restart.assert_called_with("stop-app")
        self.assertIsNone(runtime.selected_sha(self.paths))

    @patch("deploy.transaction.validate")
    def test_failed_migration_probes_live_without_switch_or_restart(self, validate):
        self.job.manage.side_effect = ["[ ]  accounts.0002_example\n", DeploymentError("migrate failed")]
        self.job.backup = Mock()
        with self.assertRaisesRegex(DeploymentError, "migrate failed"):
            self.job.deploy(NEW)
        self.job.backup.assert_called_once_with(NEW)
        self.job.restart.assert_not_called()
        self.start_candidate.assert_not_called()
        self.job.smoke.assert_called_once_with(OLD)


class CloudStaticSmokeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = runtime.Paths(root=root / "srv", state=root / "state")
        env = patch.dict(os.environ, FIPLHUB_PUBLIC_HOST="app.example.invalid",
                         YANDEX_STORAGE_PUBLIC_BUCKET="bucket")
        env.start()
        self.addCleanup(env.stop)

    def make_release(self, sha, *, cloud_static):
        release = self.paths.releases / sha
        (release / "staticfiles" / "css").mkdir(parents=True)
        (release / "staticfiles" / "css" / "style.css").write_text("x", encoding="utf-8")
        if cloud_static:
            (release / ".cloud-static").write_text(sha + "\n", encoding="ascii")

    def test_cloud_static_probe_only_for_releases_that_published_it(self):
        runner = Mock()
        job = Transaction(self.paths, runner=runner)
        old = "a" * 40
        new = "b" * 40
        self.make_release(old, cloud_static=False)
        self.make_release(new, cloud_static=True)

        job.smoke(old)
        self.assertNotIn("--static-url", runner.call_args.args[0])

        job.smoke(new)
        self.assertIn("--static-url", runner.call_args.args[0])
