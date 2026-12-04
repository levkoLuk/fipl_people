"""Проверочные ограничения для статусов жалоб и обращений.

Python-перечисление (``TextChoices``) не защищает данные от записи в обход
ORM, поэтому домены статусов продублированы CHECK-ограничениями базы данных.
"""

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("content", "0002_attachment_validators_and_pending_unique"),
        ("moderation", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="feedbackmessage",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["new", "in_progress", "answered", "closed"])
                ),
                name="feedback_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="report",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["new", "in_review", "resolved", "rejected"])
                ),
                name="report_status_valid",
            ),
        ),
    ]
