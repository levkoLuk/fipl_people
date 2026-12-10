from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.roles import sync_roles
from apps.catalog.models import MaterialType
from apps.content.models import Article, ArticleVersion
from apps.testing import create_admin, create_catalog, create_moderator, create_student


class BulkMaterialUploadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.catalog = create_catalog()
        cls.author = create_student()
        cls.moderator = create_moderator()
        cls.admin = create_admin()
        cls.seminar_type, _ = MaterialType.objects.get_or_create(
            slug="seminary", defaults={"name": "Семинары"}
        )

    def bulk_payload(self, rows, *, publish=False):
        _, _, slot, material_type = self.catalog
        data = {
            "semester_discipline": slot.pk,
            "material_type": material_type.pk,
            "form-TOTAL_FORMS": str(len(rows)),
            "form-INITIAL_FORMS": "0",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "1000",
        }
        if publish:
            data["publish_now"] = "on"
        for index, row in enumerate(rows):
            data[f"form-{index}-title"] = row.get("title", "")
            data[f"form-{index}-content"] = row.get("content", "")
            data[f"form-{index}-material_type"] = row.get("material_type", "")
            data[f"form-{index}-lesson_number"] = row.get("lesson_number", "")
            files = row.get("file")
            if files:
                names = files if isinstance(files, (list, tuple)) else [files]
                data[f"form-{index}-file"] = [
                    SimpleUploadedFile(name, b"payload") for name in names
                ]
        return data

    def test_access_is_limited_to_moderators_and_admins(self):
        url = reverse("content:bulk_new_materials")
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.author)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, self.bulk_payload([{"file": "x.txt"}])).status_code, 403)

        for user in (self.moderator, self.admin):
            client = Client()
            client.force_login(user)
            self.assertEqual(client.get(url).status_code, 200)

    def test_library_shows_bulk_link_only_to_privileged_roles(self):
        library = reverse("content:library")
        bulk = reverse("content:bulk_new_materials")
        self.client.force_login(self.author)
        self.assertNotContains(self.client.get(library), bulk)
        self.client.force_login(self.moderator)
        self.assertContains(self.client.get(library), bulk)

    def test_bulk_upload_creates_drafts_for_the_chosen_pair(self):
        self.client.force_login(self.moderator)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("content:bulk_new_materials"),
                self.bulk_payload([
                    {"title": "Лекция 1", "file": "lecture.txt"},
                    {"file": "seminar notes.txt"},
                    {"title": "Текст", "content": "Конспект без файла"},
                ]),
            )
            self.assertRedirects(response, reverse("content:library"))

        _, _, slot, material_type = self.catalog
        versions = list(
            ArticleVersion.objects.filter(article__author=self.moderator).order_by("pk")
        )
        self.assertEqual(len(versions), 3)
        self.assertEqual(
            {(version.semester_discipline_id, version.material_type_id) for version in versions},
            {(slot.pk, material_type.pk)},
        )
        self.assertTrue(
            all(version.status == ArticleVersion.Status.DRAFT for version in versions)
        )
        self.assertEqual(
            [version.title for version in versions],
            ["Лекция 1", "seminar notes", "Текст"],
        )
        self.assertEqual(versions[0].attachments.get().original_name, "lecture.txt")
        self.assertEqual(versions[1].attachments.get().original_name, "seminar notes.txt")
        self.assertFalse(versions[2].attachments.exists())
        self.assertEqual(Article.objects.filter(author=self.moderator).count(), 3)

    def test_bulk_row_can_attach_multiple_files(self):
        self.client.force_login(self.moderator)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("content:bulk_new_materials"),
                self.bulk_payload([
                    {"file": ["lecture.txt", "slides.txt", "notes.txt"]},
                    {"title": "Отдельный материал", "file": ["part-1.txt", "part-2.txt"]},
                ]),
            )
            self.assertRedirects(response, reverse("content:library"))

        versions = list(
            ArticleVersion.objects.filter(article__author=self.moderator).order_by("pk")
        )
        self.assertEqual(len(versions), 2)
        self.assertEqual(
            [attachment.original_name for attachment in versions[0].attachments.all()],
            ["lecture.txt", "slides.txt", "notes.txt"],
        )
        self.assertEqual(
            [attachment.original_name for attachment in versions[1].attachments.all()],
            ["part-1.txt", "part-2.txt"],
        )

    def test_published_material_shows_all_attachments(self):
        self.client.force_login(self.admin)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            self.client.post(
                reverse("content:bulk_new_materials"),
                self.bulk_payload(
                    [{"title": "Материал", "file": ["main.txt", "appendix.txt"]}],
                    publish=True,
                ),
            )
            version = ArticleVersion.objects.get(article__author=self.admin)
            detail = self.client.get(reverse("content:detail", args=[version.article_id]))
            self.assertContains(detail, "main.txt")
            self.assertContains(detail, "appendix.txt")
            self.assertEqual(version.attachments.count(), 2)

    def test_row_can_override_the_global_material_type(self):
        self.client.force_login(self.moderator)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("content:bulk_new_materials"),
                self.bulk_payload([
                    {"file": "lecture.txt"},
                    {"file": "seminar.txt", "material_type": self.seminar_type.pk},
                ]),
            )
            self.assertRedirects(response, reverse("content:library"))

        _, _, _, global_type = self.catalog
        versions = list(
            ArticleVersion.objects.filter(article__author=self.moderator).order_by("pk")
        )
        self.assertEqual(versions[0].material_type_id, global_type.pk)
        self.assertEqual(versions[1].material_type_id, self.seminar_type.pk)

    def test_bulk_page_exposes_lesson_number_like_single_material_form(self):
        self.client.force_login(self.moderator)
        response = self.client.get(reverse("content:bulk_new_materials"))
        self.assertContains(response, 'name="form-0-lesson_number"')
        self.assertEqual(
            list(response.context["formset"].forms[0].fields),
            ["title", "material_type", "lesson_number", "file", "content"],
        )

    def test_row_saves_its_lesson_number(self):
        self.client.force_login(self.moderator)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("content:bulk_new_materials"),
                self.bulk_payload([
                    {"file": "lecture.txt", "lesson_number": 3},
                    {"file": "seminar.txt", "lesson_number": 1},
                    {"file": "extra.txt"},
                ]),
            )
            self.assertRedirects(response, reverse("content:library"))

        versions = list(
            ArticleVersion.objects.filter(article__author=self.moderator).order_by("pk")
        )
        self.assertEqual(
            [version.lesson_number for version in versions], [3, 1, None]
        )

    def test_privileged_user_can_publish_immediately(self):
        self.client.force_login(self.admin)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("content:bulk_new_materials"),
                self.bulk_payload([{"file": "one.txt"}, {"file": "two.txt"}], publish=True),
            )
            self.assertRedirects(response, reverse("content:library"))

        versions = list(ArticleVersion.objects.filter(article__author=self.admin))
        self.assertEqual(len(versions), 2)
        self.assertTrue(
            all(version.status == ArticleVersion.Status.PUBLISHED for version in versions)
        )
        self.assertTrue(all(version.published_at for version in versions))

    def test_requires_at_least_one_filled_row(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("content:bulk_new_materials"), self.bulk_payload([])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Добавьте хотя бы один материал")
        self.assertFalse(Article.objects.filter(author=self.moderator).exists())

    def test_row_without_file_or_content_is_rejected(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("content:bulk_new_materials"),
            self.bulk_payload([{"title": "Только название"}]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "прикрепите файл или добавьте содержание")
        self.assertFalse(Article.objects.filter(author=self.moderator).exists())
