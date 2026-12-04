"""Один внешний аккаунт провайдера на локального пользователя."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_user_email_case_insensitive_unique"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="externalaccount",
            constraint=models.UniqueConstraint(
                fields=("user", "provider"),
                name="uniq_external_account_user_provider",
            ),
        ),
    ]
