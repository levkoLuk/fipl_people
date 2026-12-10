"""Тесты версии приложения в подвале сайта."""

import os
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.version import (
    git_version,
    read_version_file,
    resolve_version,
    shorten_sha,
)

FULL_SHA = "0123456789abcdef0123456789abcdef01234567"


class VersionSourceTests(SimpleTestCase):
    def setUp(self):
        resolve_version.cache_clear()

    def tearDown(self):
        resolve_version.cache_clear()

    def test_shorten_sha(self):
        self.assertEqual(shorten_sha(FULL_SHA), "0123456")
        self.assertEqual(shorten_sha("  ABCDEF1 "), "abcdef1")
        self.assertEqual(shorten_sha("not-a-sha"), "")
        self.assertEqual(shorten_sha("abc"), "")

    def test_read_version_file_uses_first_non_empty_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "version.txt"
            path.write_text("\n  1.2.3  \nsecond\n", encoding="utf-8")
            self.assertEqual(read_version_file(path), "1.2.3")

    def test_read_missing_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(read_version_file(Path(tmp) / "absent.txt"), "")

    def test_git_version_prefers_release_environment(self):
        with mock.patch.dict(os.environ, {"FIPLHUB_RELEASE_SHA": FULL_SHA}):
            self.assertEqual(git_version(Path.cwd()), "0123456")

    def test_git_version_falls_back_to_git_command(self):
        completed = mock.Mock(returncode=0, stdout="abcdef123456\n")
        with mock.patch.dict(os.environ, {"FIPLHUB_RELEASE_SHA": ""}):
            with mock.patch("config.version.subprocess.run", return_value=completed):
                self.assertEqual(git_version(Path.cwd()), "abcdef1")

    def test_git_version_without_git(self):
        with mock.patch.dict(os.environ, {"FIPLHUB_RELEASE_SHA": ""}):
            with mock.patch("config.version.subprocess.run", side_effect=OSError):
                self.assertEqual(git_version(Path.cwd()), "")

    def test_resolve_version_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "version.txt").write_text("2.0.0\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"FIPLHUB_RELEASE_SHA": FULL_SHA}):
                self.assertEqual(resolve_version("file", tmp), "2.0.0")
                self.assertEqual(resolve_version("git", tmp), "0123456")
                self.assertEqual(resolve_version("auto", tmp), "2.0.0")
                self.assertEqual(resolve_version("off", tmp), "")

    def test_auto_falls_back_to_git_without_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"FIPLHUB_RELEASE_SHA": FULL_SHA}):
                self.assertEqual(resolve_version("auto", tmp), "0123456")


class FooterTemplateTests(TestCase):
    def setUp(self):
        resolve_version.cache_clear()

    def tearDown(self):
        resolve_version.cache_clear()

    def test_footer_shows_short_sha(self):
        with mock.patch.dict(os.environ, {"FIPLHUB_RELEASE_SHA": FULL_SHA}):
            with override_settings(FOOTER_VERSION_SOURCE="git"):
                response = self.client.get(reverse("home"))
        self.assertContains(response, "Версия:")
        self.assertContains(response, "<code>0123456</code>", html=True)

    def test_footer_shows_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "version.txt").write_text("9.9.9\n", encoding="utf-8")
            with override_settings(FOOTER_VERSION_SOURCE="file", BASE_DIR=Path(tmp)):
                response = self.client.get(reverse("home"))
        self.assertContains(response, "<code>9.9.9</code>", html=True)

    def test_footer_version_can_be_disabled(self):
        with override_settings(FOOTER_VERSION_SOURCE="off"):
            response = self.client.get(reverse("home"))
        self.assertNotContains(response, "Версия:")
        self.assertNotContains(response, "footer-version")
