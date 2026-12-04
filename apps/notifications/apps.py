"""Конфигурация приложения notifications."""

from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    """Уведомления пользователей и журнал действий."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.notifications"
    label = "notifications"
    verbose_name = "Уведомления и журналирование"
