"""Наполняет локальную демонстрационную базу оригинальными примерами."""

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
from apps.content.models import Article, ArticleVersion, FileAttachment


SEMESTER_NAME = "1 семестр · демо"
DEMO_EMAIL = "demo-editor@example.invalid"
DISCIPLINES = (
    (
        "vvedenie-v-yazykoznanie",
        "Введение в языкознание",
        "Языковые знаки, звуковые системы и принципы анализа языковых данных.",
        (
            ("lektsii", "Звук и фонема", "Фонема — единица звуковой системы, которая различает слова. Сравните «дом» и «том»: меняется только первый согласный, а вместе с ним меняется и значение слова."),
            ("seminary", "Практикум по морфемному анализу", "Разберите слова «поездка», «переписка» и «пересказ». Сопоставьте их с однокоренными словами и объясните, как вы определили границы морфем."),
            ("kontrolnye-raboty", "Самопроверка: уровни языка", "Определите, на каком уровне языка рассматриваются различие звуков, образование слов и порядок слов. Приведите по одному примеру для каждого уровня."),
        ),
    ),
    (
        "lineynaya-algebra",
        "Линейная алгебра",
        "Векторы, матрицы, системы уравнений и линейные преобразования.",
        (
            ("lektsii", "Векторы и линейные комбинации", "Линейная комбинация векторов строится умножением векторов на числа и сложением результатов. Например, (3, 2) = 3(1, 0) + 2(0, 1)."),
            ("seminary", "Метод Гаусса на двух уравнениях", "Решите систему x + y = 5, 2x − y = 1. Сложите уравнения, найдите x и подставьте его в первое уравнение. Ответ: x = 2, y = 3."),
            ("domashnie-zadaniya", "Матрицы: три задания", "Сложите две матрицы размера 2 × 2, умножьте одну из них на единичную матрицу и объясните, почему результат второго действия не изменился."),
        ),
    ),
    (
        "matematicheskiy-analiz",
        "Математический анализ",
        "Пределы, непрерывность и исследование функций.",
        (
            ("lektsii", "Предел последовательности", "Члены последовательности 1/n приближаются к нулю при росте n. Для любого ε > 0 достаточно взять n > 1/ε, чтобы неравенство 1/n < ε выполнилось."),
            ("seminary", "Производная и касательная", "Найдите уравнение касательной к y = x² в точке x = 1. Производная равна 2x; подстановка даёт наклон 2 и уравнение y = 2x − 1."),
            ("ekzamenatsionnye-bilety", "Вопросы для повторения", "Сформулируйте определение непрерывности. Как связаны знак производной и монотонность? Назовите пример непрерывной функции, у которой производная существует не везде."),
        ),
    ),
    (
        "programmirovanie",
        "Программирование",
        "Python, обработка текста и первые программы для лингвистических задач.",
        (
            ("lektsii", "Строки и коллекции в Python", "Строка хранит последовательность символов, список — упорядоченный набор элементов, а словарь — пары ключей и значений. Словарь удобен для хранения частот слов."),
            ("seminary", "Частотный словарь текста", "Приведите текст к нижнему регистру, разбейте его на слова и посчитайте вхождения с помощью collections.Counter. Проверьте, как пунктуация влияет на результат."),
            ("dopolnitelnaya-literatura", "Документация Python: структуры данных", "В официальном руководстве есть раздел про списки, множества и словари: https://docs.python.org/3/tutorial/datastructures.html"),
        ),
    ),
)


class Command(BaseCommand):
    help = "Добавляет демонстрационный семестр с текстовыми вложениями в локальную SQLite."

    def handle(self, *args, **options):
        if (
            not settings.DEBUG
            or settings.DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3"
            or settings.MEDIA_STORAGE != "local"
        ):
            raise CommandError("Демоданные можно загрузить только в локальную SQLite при DJANGO_DEBUG=true.")

        slugs = {kind for _, _, _, examples in DISCIPLINES for kind, _, _ in examples}
        material_types = MaterialType.objects.in_bulk(slugs, field_name="slug")
        if slugs.difference(material_types):
            raise CommandError("Не созданы типы материалов. Выполните manage.py migrate.")

        files = []
        try:
            with transaction.atomic():
                created_count = self.seed(material_types, files)
        except Exception:
            for storage, name in files:
                storage.delete(name)
            raise
        self.stdout.write(self.style.SUCCESS(f"Демонстрационный семестр готов. Новых материалов: {created_count}."))

    def seed(self, material_types, files):
        semester, _ = Semester.objects.get_or_create(number=1, defaults={"name": SEMESTER_NAME})
        if semester.name != SEMESTER_NAME:
            raise CommandError("Первый семестр уже существует. Укажите отдельную SQLite-базу для показа.")

        author = User.objects.filter(email=DEMO_EMAIL).first()
        if author is None:
            author = User.objects.create_user(DEMO_EMAIL)
            author.profile.display_name = "Редакция ФИПЛХАБа · демо"
            author.profile.bio = "Демонстрационный профиль для примеров в учебном каталоге."
            author.profile.save(update_fields=["display_name", "bio"])

        created_count = 0
        for slug, name, description, examples in DISCIPLINES:
            discipline, _ = Discipline.objects.get_or_create(
                slug=slug, defaults={"name": name, "description": description}
            )
            link, _ = SemesterDiscipline.objects.get_or_create(semester=semester, discipline=discipline)
            for kind, title, text in examples:
                title = f"{title} · демо"
                if ArticleVersion.objects.filter(
                    semester_discipline=link, title=title, article__author=author
                ).exists():
                    continue
                version = ArticleVersion.objects.create(
                    article=Article.objects.create(author=author),
                    version_number=1,
                    semester_discipline=link,
                    material_type=material_types[kind],
                    title=title,
                    content=f"{text}\n\nДемонстрационный материал для промежуточного показа.",
                    status=ArticleVersion.Status.PUBLISHED,
                    created_by=author,
                    published_at=timezone.now(),
                )
                filename = f"{title.replace(' · демо', '')} — демо.txt"
                attachment = FileAttachment(version=version, uploaded_by=author, original_name=filename)
                attachment.file.save(
                    filename, ContentFile(f"{title}\n\n{version.content}\n".encode("utf-8")), save=False
                )
                files.append((attachment.file.storage, attachment.file.name))
                attachment.save()
                created_count += 1
        return created_count
