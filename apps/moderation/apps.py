"""Конфигурация приложения moderation."""

from django.apps import AppConfig


class ModerationConfig(AppConfig):
    """История модерации, жалобы и обращения администрации."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.moderation"
    label = "moderation"
    verbose_name = "Модерация и обратная связь"
