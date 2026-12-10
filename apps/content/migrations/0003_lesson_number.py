"""Добавляет необязательный номер занятия к редакции материала."""

from django.core.validators import MinValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("content", "0002_attachment_validators_and_pending_unique"),
    ]

    operations = [
        migrations.AddField(
            model_name="articleversion",
            name="lesson_number",
            field=models.PositiveIntegerField(
                "номер занятия",
                null=True,
                blank=True,
                validators=[MinValueValidator(1)],
                help_text="Необязательно. Определяет порядок лекций и семинаров в каталоге.",
            ),
        ),
        migrations.AddConstraint(
            model_name="articleversion",
            constraint=models.CheckConstraint(
                condition=models.Q(lesson_number__gte=1) | models.Q(lesson_number__isnull=True),
                name="article_version_lesson_number_positive",
            ),
        ),
    ]
