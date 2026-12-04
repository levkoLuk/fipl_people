#!/usr/bin/env python
"""Утилита управления проектом FIPLPEOPLE.RU."""

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:  # pragma: no cover - защита от запуска вне окружения
        raise ImportError(
            "Не удалось импортировать Django. Установите зависимости: "
            "pip install -r requirements.txt."
        ) from exc

    from config.startup import maybe_auto_migrate

    maybe_auto_migrate(sys.argv)
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
