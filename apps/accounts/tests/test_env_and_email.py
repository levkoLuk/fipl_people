"""Тесты нормализации email и загрузчика файла .env."""

import os
import pathlib
from unittest import mock

from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase

from apps.accounts.models import User, normalize_email_address
from apps.testing import create_student


class EmailNormalizationTests(TestCase):
    def test_normalizer_lowercases_and_strips(self):
        self.assertEqual(
            normalize_email_address("  Ivan.Petrov@G.NSU.RU "),
            "ivan.petrov@g.nsu.ru",
        )

    def test_user_manager_normalizes_email(self):
        user = User.objects.create_user(email="Ivan@G.NSU.RU")
        self.assertEqual(user.email, "ivan@g.nsu.ru")

    def test_save_normalizes_email(self):
        user = create_student("Case@g.nsu.ru")
        self.assertEqual(user.email, "case@g.nsu.ru")

    def test_case_insensitive_duplicate_is_rejected_by_database(self):
        User.objects.create_user(email="dup@g.nsu.ru")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create(email="DUP@g.nsu.ru")

    def test_model_form_rejects_case_insensitive_duplicate(self):
        from apps.accounts.forms import UserUpdateForm

        User.objects.create_user(email="busy@g.nsu.ru")
        target = User.objects.create_user(email="free@g.nsu.ru")
        form = UserUpdateForm(
            data={"email": "BUSY@g.nsu.ru"},
            instance=target,
            actor=None,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

    def test_login_field_uses_normalized_email(self):
        user = User.objects.create_user(email="Login@G.NSU.RU", password="pass-12345")
        authenticated = self.client.login(email="login@g.nsu.ru", password="pass-12345")
        self.assertTrue(authenticated)


class EnvFileTests(SimpleTestCase):
    """Проверяем механизм загрузки .env, на который ссылается README."""

    def setUp(self):
        base = pathlib.Path(settings.BASE_DIR) / ".tmp" / "test-env"
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / ".env"
        self.path.write_text(
            "# комментарий\n"
            "\n"
            "FIPL_TEST_ALPHA=value-a\n"
            "export FIPL_TEST_BETA='quoted value'\n"
            "FIPL_TEST_GAMMA=\"double\"\n"
            "MALFORMED_LINE\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.path.unlink(missing_ok=True)

    def test_parse_env_file(self):
        from config.env import parse_env_file

        values = parse_env_file(self.path)
        self.assertEqual(values["FIPL_TEST_ALPHA"], "value-a")
        self.assertEqual(values["FIPL_TEST_BETA"], "quoted value")
        self.assertEqual(values["FIPL_TEST_GAMMA"], "double")
        self.assertNotIn("MALFORMED_LINE", values)

    def test_existing_environment_wins(self):
        from config.env import load_env_file

        with mock.patch.dict(os.environ, {"FIPL_TEST_ALPHA": "from-env"}, clear=False):
            load_env_file(self.path.parent)
            # Значение из окружения не перезаписано файлом…
            self.assertEqual(os.environ["FIPL_TEST_ALPHA"], "from-env")
            # …а отсутствующие ключи добавлены из файла.
            self.assertEqual(os.environ["FIPL_TEST_BETA"], "quoted value")

    def test_missing_file_is_not_an_error(self):
        from config.env import load_env_file

        self.assertIsNone(load_env_file(self.path.parent / "absent-dir"))

    def test_django_env_file_variable_overrides_path(self):
        from config.env import load_env_file

        with mock.patch.dict(os.environ, {"DJANGO_ENV_FILE": str(self.path)}):
            with mock.patch.dict(os.environ, {"FIPL_TEST_ALPHA": "unchanged"}):
                loaded = load_env_file(settings.BASE_DIR)
        self.assertEqual(loaded, self.path)

    def test_settings_expose_loaded_env_file(self):
        # В репозитории .env отсутствует, поэтому значение по умолчанию — None.
        self.assertTrue(hasattr(settings, "LOADED_ENV_FILE"))
