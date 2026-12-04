"""Тесты автоматической инициализации схемы при runserver."""

from unittest import mock

from django.db import OperationalError
from django.test import SimpleTestCase, override_settings

from config.startup import maybe_auto_migrate, should_auto_migrate


class AutoMigrateTests(SimpleTestCase):
    @override_settings(DJANGO_AUTO_MIGRATE=True)
    def test_other_commands_are_ignored(self):
        self.assertFalse(
            should_auto_migrate(["manage.py", "test"], environ={})
        )

    @override_settings(DJANGO_AUTO_MIGRATE=True)
    def test_help_is_ignored(self):
        self.assertFalse(
            should_auto_migrate(["manage.py", "runserver", "--help"], environ={})
        )

    @override_settings(DJANGO_AUTO_MIGRATE=True)
    def test_runserver_enables_migration(self):
        self.assertTrue(
            should_auto_migrate(["manage.py", "runserver"], environ={})
        )

    @override_settings(DJANGO_AUTO_MIGRATE=True)
    def test_autoreload_child_is_ignored(self):
        self.assertFalse(
            should_auto_migrate(
                ["manage.py", "runserver"],
                environ={"RUN_MAIN": "true"},
            )
        )

    @override_settings(DJANGO_AUTO_MIGRATE=False)
    def test_setting_disables_migration(self):
        self.assertFalse(
            should_auto_migrate(["manage.py", "runserver"], environ={})
        )

    @override_settings(DJANGO_AUTO_MIGRATE=True)
    @mock.patch("config.startup.call_command")
    def test_migrate_is_called_for_runserver(self, call_command):
        self.assertTrue(
            maybe_auto_migrate(["manage.py", "runserver"], environ={})
        )

        call_command.assert_called_once_with(
            "migrate",
            interactive=False,
            verbosity=1,
        )

    @override_settings(DJANGO_AUTO_MIGRATE=True)
    @mock.patch(
        "config.startup.call_command",
        side_effect=OperationalError("database is unavailable"),
    )
    def test_database_error_is_reported(self, call_command):
        with self.assertRaises(SystemExit):
            maybe_auto_migrate(["manage.py", "runserver"], environ={})
