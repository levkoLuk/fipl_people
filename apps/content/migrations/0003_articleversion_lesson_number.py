import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("content", "0002_embedding_vector_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="articleversion",
            name="lesson_number",
            field=models.PositiveIntegerField(
                blank=True,
                help_text="Необязательно. Определяет порядок лекций и семинаров в каталоге.",
                null=True,
                validators=[django.core.validators.MinValueValidator(1)],
                verbose_name="номер занятия",
            ),
        ),
        migrations.AddConstraint(
            model_name="articleversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("lesson_number__gte", 1),
                    ("lesson_number__isnull", True),
                    _connector="OR",
                ),
                name="article_version_lesson_number_positive",
            ),
        ),
    ]
