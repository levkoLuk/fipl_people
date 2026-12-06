"""Валидаторы приложения content."""

from django.conf import settings
from django.core.exceptions import ValidationError


def validate_attachment_size(file_obj) -> None:
    """Проверяет размер загружаемого файла.

    Ограничение берётся из настройки :attr:`settings.MAX_ATTACHMENT_SIZE_BYTES`
    и применяется штатными средствами Django: валидатор вызывается при
    ``full_clean()``, то есть в формах административной панели и в формах,
    созданных на основе модели. Прямая запись через ``Model.objects.create()``
    валидаторы не выполняет, поэтому прикладной слой (API/сервисы) обязан
    вызывать ``full_clean()``.
    """
    limit = getattr(settings, "MAX_ATTACHMENT_SIZE_BYTES", None)
    if not limit or getattr(file_obj, "_committed", False):
        return
    size = getattr(file_obj, "size", None)
    if size is None:
        return
    if size > limit:
        raise ValidationError(
            "Размер файла %(size).1f МБ превышает допустимый %(limit).1f МБ.",
            code="attachment_too_large",
            params={
                "size": size / (1024 * 1024),
                "limit": limit / (1024 * 1024),
            },
        )
