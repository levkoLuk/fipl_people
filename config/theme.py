"""Выбор сезонного оформления сайта.

Период задаётся в настройках парами ``(месяц, день)``, поэтому оформление
включается каждый год автоматически. Диапазон может переходить через границу
года (например, с 15 декабря по 14 января).
"""

from __future__ import annotations

from datetime import date

from django.conf import settings
from django.utils import timezone


def is_christmas_period(today: date | None = None) -> bool:
    """Возвращает ``True``, если дата попадает в новогодний период.

    :param today: дата для проверки; по умолчанию — текущая дата в часовом
        поясе проекта (``TIME_ZONE``).
    """
    start = settings.CHRISTMAS_THEME_START
    end = settings.CHRISTMAS_THEME_END
    if not start or not end:
        return False
    value = today or timezone.localdate()
    current = (value.month, value.day)
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end


def christmas_theme(request):
    """Контекстный процессор: добавляет флаг сезонного оформления."""
    return {"christmas_theme": is_christmas_period()}
