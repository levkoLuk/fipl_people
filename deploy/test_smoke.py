import subprocess
import time
import unittest
from unittest.mock import patch

from deploy.smoke import get, get_static


class SmokeTests(unittest.TestCase):
    @patch("deploy.smoke.subprocess.run")
    def test_tls_checks_hostname_without_redirect_following(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, b"release\n200\nno-store")
        self.assertTrue(get("app.example.invalid", "/_ops/ready/", port=None,
                            deadline=time.monotonic() + 5, expected=b"release", no_store=True))
        command = run.call_args.args[0]
        self.assertIn("app.example.invalid:443:127.0.0.1", command)
        self.assertNotIn("--insecure", command)
        self.assertNotIn("--location", command)

    @patch("deploy.smoke.subprocess.run")
    def test_rejects_wrong_sha_redirect_and_cached_readiness(self, run):
        for body in (b"wrong\n200\nno-store", b"release\n301\nno-store",
                     b"release\n200\npublic, max-age=60"):
            with self.subTest(body=body):
                run.return_value = subprocess.CompletedProcess([], 0, body)
                self.assertFalse(get("app.example.invalid", "/_ops/ready/", port=8001,
                                     deadline=time.monotonic() + 5,
                                     expected=b"release", no_store=True))

    @patch("deploy.smoke.subprocess.run")
    def test_exact_static_bytes(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, b"stylesheet\n200\n")
        self.assertTrue(get("app.example.invalid", "/static/css/style.css", port=None,
                            deadline=time.monotonic() + 5, expected=b"stylesheet"))

    @patch("deploy.smoke.subprocess.run")
    def test_cloud_static_requires_exact_bytes_and_no_redirect(self, run):
        for response, expected in ((b"stylesheet\n200", True), (b"wrong\n200", False), (b"stylesheet\n302", False)):
            run.return_value = subprocess.CompletedProcess([], 0, response)
            self.assertEqual(get_static("https://storage.yandexcloud.net/bucket/static/file",
                                        deadline=time.monotonic() + 5, expected=b"stylesheet"), expected)
        self.assertNotIn("--location", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
