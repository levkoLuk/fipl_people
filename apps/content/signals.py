"""Сигналы приложения content.

Здесь реализован жизненный цикл файлов вложений: файл удаляется из хранилища
только после успешного коммита транзакции, удалившей запись
:class:`~apps.content.models.FileAttachment`. Откат транзакции файл не трогает.
"""

from django.db.models.signals import post_delete
from django.dispatch import receiver

from apps.content.models import FileAttachment
from config.media import retire_media


@receiver(
    post_delete,
    sender=FileAttachment,
    dispatch_uid="content.delete_attachment_file",
)
def delete_attachment_file(sender, instance: FileAttachment, **kwargs) -> None:
    """Планирует удаление файла из хранилища после коммита.

    Сигнал ``post_delete`` срабатывает и при каскадном удалении (например,
    при удалении редакции), поэтому обход ``QuerySet.delete()`` также
    обрабатывается. Сам файл удаляется отложенно:

    * при откате транзакции файл остаётся на месте — данные и хранилище не
      расходятся;
    * перед удалением проверяется, не ссылается ли на тот же путь другая
      запись (защита от случайного удаления используемого файла).
    """
    retire_media(sender, "file", instance.file, kwargs.get("using"))
