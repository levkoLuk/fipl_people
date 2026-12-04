"""Регистронезависимая уникальность email пользователей.

Порядок операций:

1. существующие адреса приводятся к нижнему регистру (нормализация
   :func:`apps.accounts.models.normalize_email_address`);
2. добавляется функциональный уникальный индекс ``LOWER(email)``.

Если в базе уже есть адреса, различающиеся только регистром, шаг 1 остановится
с ошибкой уникальности — такие учётные записи нужно объединить вручную.
"""

from django.db import migrations, models
from django.db.models.functions import Lower


def lowercase_emails(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    for user in User.objects.only("pk", "email").iterator():
        normalized = (user.email or "").strip().lower()
        if normalized and normalized != user.email:
            User.objects.filter(pk=user.pk).update(email=normalized)


def restore_case_noop(apps, schema_editor):
    """Исходный регистр адресов неизвестен, обратное преобразование не выполняется."""


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(lowercase_emails, restore_case_noop),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                Lower("email"),
                name="uniq_user_email_case_insensitive",
            ),
        ),
    ]
