"""Тесты моделей учебного каталога."""

from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
from apps.testing import create_catalog


class SemesterTests(TestCase):
    def test_number_is_unique(self):
        Semester.objects.create(number=1, name="1 семестр")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Semester.objects.create(number=1, name="Первый семестр")

    def test_number_must_be_positive(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Semester.objects.create(number=0, name="Нулевой семестр")

    def test_default_is_active(self):
        semester = Semester.objects.create(number=2, name="2 семестр")
        self.assertTrue(semester.is_active)
        self.assertEqual(str(semester), "2 семестр")


class DisciplineTests(TestCase):
    def test_slug_is_unique(self):
        Discipline.objects.create(name="Морфология", slug="morfologiya")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Discipline.objects.create(name="Другая", slug="morfologiya")

    def test_discipline_can_belong_to_several_semesters(self):
        semester_3 = Semester.objects.create(number=3, name="3 семестр")
        semester_4 = Semester.objects.create(number=4, name="4 семестр")
        discipline = Discipline.objects.create(name="СРЯ", slug="srya")
        SemesterDiscipline.objects.create(semester=semester_3, discipline=discipline)
        SemesterDiscipline.objects.create(semester=semester_4, discipline=discipline)
        self.assertEqual(discipline.semester_links.count(), 2)


class SemesterDisciplineTests(TestCase):
    def test_pair_is_unique(self):
        semester, discipline, _, _ = create_catalog()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SemesterDiscipline.objects.create(semester=semester, discipline=discipline)

    def test_full_name(self):
        _, _, semester_discipline, _ = create_catalog()
        self.assertEqual(
            semester_discipline.full_name, "3 семестр — Морфология"
        )

    def test_catalog_entry_with_versions_is_protected(self):
        from django.db.models.deletion import ProtectedError

        from apps.testing import create_article, create_student

        semester, discipline, semester_discipline, material_type = create_catalog()
        create_article(
            create_student(),
            catalog=(semester, discipline, semester_discipline, material_type),
        )
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                semester_discipline.delete()

    def test_semester_cannot_be_deleted_with_links(self):
        from django.db.models.deletion import ProtectedError

        semester, _, _, _ = create_catalog()
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                semester.delete()


class MaterialTypeTests(TestCase):
    EXPECTED = {
        "Лекции",
        "Семинары",
        "Домашние задания",
        "Коллоквиумы",
        "Экзаменационные билеты",
        "Контрольные работы",
        "Учебники",
        "Дополнительная литература",
        "Прочее",
    }

    def test_initial_set_created_by_migration(self):
        names = set(MaterialType.objects.values_list("name", flat=True))
        self.assertEqual(names, self.EXPECTED)

    def test_slug_is_unique(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MaterialType.objects.create(name="Лекции 2", slug="lektsii")

    def test_name_is_unique(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MaterialType.objects.create(name="Лекции", slug="lektsii-2")

    def test_active_queryset(self):
        MaterialType.objects.filter(slug="prochee").update(is_active=False)
        self.assertNotIn("Прочее", set(MaterialType.objects.active().values_list("name", flat=True)))
        self.assertEqual(MaterialType.objects.active().count(), len(self.EXPECTED) - 1)
