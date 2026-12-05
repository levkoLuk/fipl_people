"""Конфигурация приложения content."""

from django.apps import AppConfig


class ContentConfig(AppConfig):
    """Учебные материалы: статьи, редакции, вложения и комментарии."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.content"
    label = "content"
    verbose_name = "Учебные материалы"

    def ready(self) -> None:
        # Регистрация обработчиков жизненного цикла файлов вложений.
        from apps.content import signals  # noqa: F401
