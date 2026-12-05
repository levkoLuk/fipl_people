"""Ограничения редакций и вложений.

1. Частичный уникальный индекс ``uniq_pending_version_per_article``: у статьи
   не может быть двух редакций на проверке одновременно. Если в базе уже
   накопилось несколько ``pending`` для одной статьи, миграция остановится —
   лишние редакции нужно вернуть в ``draft`` вручную.
2. Валидатор размера файла вложения (настройка ``MAX_ATTACHMENT_SIZE_BYTES``)
   применяется при ``full_clean()``, то есть в формах, включая админку.
"""

from django.conf import settings
from django.db import migrations, models

import apps.content.models
import apps.content.validators


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_initial_material_types"),
        ("content", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="fileattachment",
            name="file",
            field=models.FileField(
                help_text=(
                    "Файл хранится вне БД; размер ограничен настройкой "
                    "MAX_ATTACHMENT_SIZE_BYTES."
                ),
                max_length=500,
                upload_to=apps.content.models.material_upload_path,
                validators=[apps.content.validators.validate_attachment_size],
                verbose_name="файл",
            ),
        ),
        migrations.AddConstraint(
            model_name="articleversion",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "pending")),
                fields=("article",),
                name="uniq_pending_version_per_article",
            ),
        ),
    ]
