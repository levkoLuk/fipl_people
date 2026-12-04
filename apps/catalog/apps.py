"""Конфигурация приложения catalog."""

from django.apps import AppConfig


class CatalogConfig(AppConfig):
    """Учебный каталог: семестры, дисциплины и типы материалов."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.catalog"
    label = "catalog"
    verbose_name = "Учебный каталог"
