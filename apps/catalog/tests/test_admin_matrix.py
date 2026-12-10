"""Тесты матрицы «дисциплины × семестры» в админке каталога."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.catalog.models import Discipline, Semester, SemesterDiscipline
from apps.testing import (
    create_catalog,
    create_moderator,
    create_published_article,
    create_student,
)

User = get_user_model()


class SemesterDisciplineMatrixTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )
        cls.semester_1 = Semester.objects.create(number=1, name="1 семестр")
        cls.semester_2 = Semester.objects.create(number=2, name="2 семестр")
        cls.morphology = Discipline.objects.create(name="Морфология", slug="morfologiya")
        cls.syntax = Discipline.objects.create(name="Синтаксис", slug="sintaksis")

    def setUp(self):
        self.client.force_login(self.superuser)

    def matrix_url(self) -> str:
        return reverse("admin:catalog_semesterdiscipline_matrix")

    def cell(self, discipline: Discipline, semester: Semester) -> str:
        return f"{discipline.pk}:{semester.pk}"

    def test_get_renders_grid(self):
        response = self.client.get(self.matrix_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Морфология")
        self.assertContains(response, "Синтаксис")
        self.assertContains(response, "1 семестр")
        self.assertContains(response, "2 семестр")

    def test_post_adds_and_removes_links(self):
        removed = SemesterDiscipline.objects.create(
            semester=self.semester_2, discipline=self.morphology
        )
        kept = SemesterDiscipline.objects.create(
            semester=self.semester_1, discipline=self.morphology
        )
        response = self.client.post(
            self.matrix_url(),
            {
                "cell": [
                    self.cell(self.morphology, self.semester_1),
                    self.cell(self.syntax, self.semester_2),
                ]
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(SemesterDiscipline.objects.filter(pk=kept.pk).exists())
        self.assertFalse(SemesterDiscipline.objects.filter(pk=removed.pk).exists())
        self.assertTrue(
            SemesterDiscipline.objects.filter(
                semester=self.semester_2, discipline=self.syntax
            ).exists()
        )

    def test_link_with_materials_cannot_be_removed(self):
        catalog = create_catalog()
        _, _, link, _ = catalog
        author = create_student("author@g.nsu.ru")
        moderator = create_moderator("moder@g.nsu.ru")
        create_published_article(author, moderator, catalog=catalog)

        response = self.client.post(self.matrix_url(), {}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(SemesterDiscipline.objects.filter(pk=link.pk).exists())

    def test_requires_change_permission(self):
        self.client.logout()
        response = self.client.get(self.matrix_url())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])
