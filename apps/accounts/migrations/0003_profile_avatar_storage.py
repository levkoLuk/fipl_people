from django.db import migrations, models
import django.core.validators
import apps.accounts.models
import config.media


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_user_email_case_insensitive_unique")]

    operations = [
        migrations.AlterField(
            model_name="profile",
            name="avatar",
            field=models.ImageField(blank=True, max_length=255, storage=config.media.avatar_storage,
                                    upload_to=apps.accounts.models.avatar_upload_path,
                                    validators=[django.core.validators.FileExtensionValidator(["jpg", "jpeg", "png", "webp", "gif"])],
                                    verbose_name="аватар"),
        ),
    ]
