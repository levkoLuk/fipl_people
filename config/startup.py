"""Инициализация схемы базы данных перед запуском development-сервера."""

from __future__ import annotations

import os

from django.conf import settings
from django.core.management import call_command
from django.db import OperationalError


def should_auto_migrate(argv: list[str], *, environ: dict | None = None) -> bool:
    """Проверяет, нужно ли применить миграции перед runserver."""
    if argv[1:2] != ["runserver"]:
        return False
    if any(argument in {"-h", "--help"} for argument in argv[2:]):
        return False

    env = os.environ if environ is None else environ
    if str(env.get("RUN_MAIN", "")).lower() == "true":
        return False

    return bool(getattr(settings, "DJANGO_AUTO_MIGRATE", False))


def maybe_auto_migrate(argv: list[str], *, environ: dict | None = None) -> bool:
    """Применяет миграции один раз перед запуском runserver."""
    if not should_auto_migrate(argv, environ=environ):
        return False

    import django

    django.setup()
    try:
        call_command("migrate", interactive=False, verbosity=1)
    except OperationalError as exc:
        raise SystemExit(
            "Не удалось инициализировать базу данных. Проверьте DATABASE_URL, "
            f"доступность PostgreSQL и существование базы: {exc}"
        ) from exc
    return True
