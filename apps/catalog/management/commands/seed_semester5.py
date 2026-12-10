"""Добавляет в каталог дисциплины 5-го семестра."""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import Discipline, Semester, SemesterDiscipline


DISCIPLINES = (
    ("angliyskiy-yazyk", "Английский язык"),
    ("bazy-dannyh", "Базы данных"),
    ("dgma", "Дополнительные главы математического анализа (ДГМА)"),
    (
        "instrumentalnye-i-programmnye-metody-lingvisticheskih-issledovaniy",
        "Инструментальные и программные методы лингвистических исследований",
    ),
    ("ispanskiy-yazyk", "Испанский язык"),
    ("korpusnaya-lingvistika", "Корпусная лингвистика"),
    ("osnovy-lingvisticheskoy-ekspertizy-teksta", "Основы лингвистической экспертизы текста"),
    ("prikladnaya-statistika", "Прикладная статистика"),
    ("rechevaya-defektologiya", "Речевая дефектология"),
    ("sovremennyy-russkiy-yazyk-sintaksis", "Современный русский язык (синтаксис)"),
    ("filosofiya", "Философия"),
    ("frantsuzskiy-yazyk", "Французский язык"),
)


class Command(BaseCommand):
    help = "Добавляет 12 дисциплин 5-го семестра, сохраняя существующие записи."

    def handle(self, *args, **options):
        added = 0
        with transaction.atomic():
            semester, _ = Semester.objects.get_or_create(number=5, defaults={"name": "5 семестр"})
            for slug, name in DISCIPLINES:
                discipline = Discipline.objects.filter(slug=slug).first()
                if discipline is None:
                    discipline = Discipline.objects.filter(name=name).order_by("pk").first()
                if discipline is None:
                    discipline, _ = Discipline.objects.get_or_create(slug=slug, defaults={"name": name})
                _, created = SemesterDiscipline.objects.get_or_create(semester=semester, discipline=discipline)
                added += created

        self.stdout.write(self.style.SUCCESS(f"5-й семестр: добавлено дисциплин — {added}."))
