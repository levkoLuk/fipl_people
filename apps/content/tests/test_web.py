from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.roles import sync_roles
from apps.catalog.models import MaterialType
from apps.content.models import Article, ArticleVersion, Comment
from apps.moderation.models import FeedbackMessage, Report
from apps.notifications.models import Notification
from apps.testing import create_admin, create_catalog, create_moderator, create_pending_article, create_published_article, create_student
from config.media import MediaWriteError, store_upload


class HubWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.catalog = create_catalog()
        cls.author = create_student()
        cls.other = create_student("other@g.nsu.ru")
        cls.moderator = create_moderator(is_staff=True)

    def moderate(self, route, pk, action):
        moderator = Client()
        moderator.force_login(self.moderator)
        response = moderator.post(reverse(route), {"action": action, ACTION_CHECKBOX_NAME: [pk]})
        self.assertEqual(response.status_code, 302)

    def test_guest_search_filters_on_title_content_and_active_catalog(self):
        semester, discipline, _, lecture = self.catalog
        article, version = create_published_article(self.author, self.moderator, catalog=self.catalog, title="Роль фонемы")
        version.content = "Пример: шёл, шёлк."
        version.save(update_fields=["content"])
        pending, _ = create_pending_article(self.author, catalog=self.catalog, title="Фонемы: черновик")
        search = reverse("catalog:search")
        page = self.client.get(search, {"q": "ФОНЕМЫ ШЁЛК", "semester": semester.number, "discipline": discipline.slug})
        self.assertContains(page, version.title)
        self.assertNotContains(self.client.get(search, {"q": "фонемы"}), "Фонемы: черновик")
        self.assertEqual(self.client.get(reverse("content:detail", args=[pending.pk])).status_code, 404)

        tab_url = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug])
        self.assertContains(self.client.get(tab_url, {"type": lecture.slug}), version.title)
        self.assertNotContains(self.client.get(search, {"q": "фонемы", "semester": create_catalog(semester_number=4)[0].number}), version.title)

        semester.is_active = False
        semester.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("content:detail", args=[article.pk])).status_code, 404)
        self.assertNotContains(self.client.get(search, {"q": "фонемы"}), version.title)

    def test_empty_sections_and_subject_description(self):
        semester, discipline, _, _ = create_catalog(semester_number=5, discipline_name="Базы данных")
        detail = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug])
        overview = self.client.get(detail)
        for slug, label in (
            ("lektsii", "Лекции"),
            ("seminary", "Семинары"),
            ("dopolnitelnaya-literatura", "Доп. литература"),
            ("ekzamenatsionnye-bilety", "Экзамен"),
            ("kontrolnye-raboty", "Контрольные"),
        ):
            with self.subTest(slug=slug):
                self.assertContains(overview, f'href="?type={slug}">{label} <span>0</span>')
                page = self.client.get(detail, {"type": slug})
                upload_url = f"{detail}?type={slug}&upload=1"
                login_url = reverse("accounts:login") + f"?next={quote(upload_url)}"
                self.assertContains(page, f'aria-current="page">{label} <span>0</span>')
                self.assertContains(page, f'href="{login_url}">Добавить материал</a>')

        self.assertContains(overview, 'href="?section=about">О предмете')
        about_url = detail + "?section=about"
        about = self.client.get(about_url)
        self.assertContains(about, 'aria-current="page">О предмете</a>')
        self.assertContains(about, "Описание предмета пока не добавлено.")
        self.assertNotContains(about, "Добавить материал")
        self.assertNotContains(about, "Добавить описание")
        self.client.force_login(self.moderator)
        self.assertNotContains(self.client.get(about_url), "Добавить описание")
        self.client.logout()

        editor = Client()
        editor.force_login(create_admin(is_staff=True))
        edit_url = reverse("admin:catalog_discipline_change", args=[discipline.pk])
        edit_link = f'<a class="button button-primary" href="{edit_url}#id_description">{{}}</a>'
        self.assertContains(editor.get(about_url), edit_link.format("Добавить описание"), html=True)
        self.assertEqual(editor.post(edit_url, {
            "name": discipline.name,
            "slug": discipline.slug,
            "description": "Описание дисциплины.\n\nВторой абзац.",
            "is_active": "on",
            "_save": "1",
        }).status_code, 302)
        self.assertContains(self.client.get(about_url), "<p>Второй абзац.</p>")
        self.assertContains(editor.get(about_url), edit_link.format("Редактировать описание"), html=True)

    def test_batch_upload_from_tab_through_staff_login_and_moderation(self):
        semester, discipline, slot, lecture = create_catalog(semester_number=5, discipline_name="Базы данных")
        other_semester, _, other_slot, _ = create_catalog(semester_number=6, discipline_name=discipline.name)
        literature = MaterialType.objects.get(slug="dopolnitelnaya-literatura")
        tab = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug], query={"type": literature.slug})
        other_tab = reverse("catalog:semester_discipline", args=[other_semester.number, discipline.slug], query={"type": literature.slug})
        upload_url = tab + "&upload=1"
        login_url = reverse("accounts:login") + f"?next={quote(upload_url)}"
        password = "local-test-password"
        staff_author = create_admin(is_staff=True, password=password)
        guest = Client()
        self.assertContains(guest.get(tab), f'href="{login_url}">Добавить материал</a>')
        self.assertRedirects(guest.post(upload_url), login_url)

        login = self.client.get(login_url)
        admin_login_url = reverse("admin:login") + f"?next={quote(upload_url)}"
        self.assertContains(login, f'href="{admin_login_url}">Служебный вход для команды</a>')
        response = self.client.post(admin_login_url, {
            "username": staff_author.email, "password": password, "next": upload_url,
        }, follow=True)
        self.assertRedirects(response, upload_url)
        self.assertContains(response, '<details class="material-upload" open>')
        expected_fields = ["uploads", "content", "publish_now", "rights_confirmed"]
        if "ai_enabled" in response.context["upload_form"].fields:
            expected_fields.insert(0, "ai_enabled")
        self.assertEqual(list(response.context["upload_form"].fields), expected_fields)

        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            files = {"Список для чтения.PDF": b"%PDF-1.4\n", "Пособие.docx": b"Word document", "Задание.doc": b"Old Word"}
            response = self.client.post(upload_url, {
                "semester_discipline": other_slot.pk,
                "material_type": lecture.pk,
                "lesson_number": 10,
                "rights_confirmed": "on",
                "uploads": [SimpleUploadedFile(name, data) for name, data in files.items()],
            }, follow=True)
            self.assertRedirects(response, upload_url)
            self.assertContains(response, "Файлы отправлены на проверку.")

            versions = list(ArticleVersion.objects.pending().filter(article__author=staff_author))
            self.assertEqual(len(versions), len(files))
            public_tab = guest.get(tab)
            for version in versions:
                self.assertEqual(version.semester_discipline, slot)
                self.assertEqual(version.material_type, literature)
                self.assertEqual(version.content, "")
                self.assertIsNone(version.lesson_number)
                self.assertIsNotNone(version.submitted_at)
                self.assertNotContains(public_tab, version.title)

            moderator = Client()
            moderator.force_login(self.moderator)
            response = moderator.post(reverse("admin:content_articleversion_changelist"), {
                "action": "publish_selected", ACTION_CHECKBOX_NAME: [version.pk for version in versions],
            })
            self.assertEqual(response.status_code, 302)
            for version in versions:
                attachment = version.attachments.get()
                self.assertEqual(version.title, Path(attachment.original_name).stem)
                self.assertContains(guest.get(tab), version.title)
                self.assertNotContains(guest.get(other_tab), version.title)
                download = reverse("content:download", args=[version.article_id, attachment.pk])
                self.assertEqual(b"".join(self.client.get(download).streaming_content), files[attachment.original_name])

    def test_admin_can_publish_uploaded_files_immediately(self):
        semester, discipline, _, lecture = self.catalog
        tab = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug], query={"type": lecture.slug})
        upload_url = tab + "&upload=1"
        admin = create_admin(is_staff=True)
        self.client.force_login(admin)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(upload_url, {
                "rights_confirmed": "on",
                "publish_now": "on",
                "content": "Общее описание для файлов",
                "uploads": [SimpleUploadedFile("lecture.pdf", b"%PDF-1.4\n")],
            }, follow=True)
            self.assertRedirects(response, upload_url)
            self.assertContains(response, "Файлы опубликованы в каталоге.")

        version = ArticleVersion.objects.get(article__author=admin)
        self.assertEqual(version.status, ArticleVersion.Status.PUBLISHED)
        self.assertEqual(version.content, "Общее описание для файлов")

    def test_publish_now_is_hidden_from_non_admins(self):
        semester, discipline, _, lecture = self.catalog
        tab = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug], query={"type": lecture.slug})
        self.client.force_login(self.author)
        upload_form = self.client.get(tab).context["upload_form"]
        self.assertNotIn("publish_now", upload_form.fields)

        single_form = self.client.get(reverse("content:new_material")).context["form"]
        self.assertNotIn("publish_now", single_form.fields)

    def test_admin_can_publish_new_material_immediately(self):
        _, _, slot, material_type = self.catalog
        admin = create_admin()
        self.client.force_login(admin)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(reverse("content:new_material"), {
                "semester_discipline": slot.pk,
                "material_type": material_type.pk,
                "title": "Опубликовано сразу",
                "content": "Текст материала",
                "publish_now": "on",
            })
        self.assertEqual(response.status_code, 302)
        version = ArticleVersion.objects.get(article__author=admin)
        self.assertEqual(version.status, ArticleVersion.Status.PUBLISHED)

    def test_upload_rejects_invalid_files_and_rolls_back_the_batch_on_storage_failure(self):
        semester, discipline, _, lecture = self.catalog
        tab = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug], query={"type": lecture.slug})
        self.client.force_login(self.author)

        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(tab, {"rights_confirmed": "on"})
            self.assertContains(response, '<details class="material-upload" open>', status_code=400)
            self.assertIn("uploads", response.context["upload_form"].errors)

            response = self.client.post(tab, {"uploads": SimpleUploadedFile("lecture.pdf", b"lecture")})
            self.assertEqual(response.status_code, 400)
            self.assertIn("rights_confirmed", response.context["upload_form"].errors)

            response = self.client.post(tab, {
                "rights_confirmed": "on",
                "uploads": [SimpleUploadedFile("lecture.pdf", b"lecture"), SimpleUploadedFile("notes.txt", b"notes")],
            })
            self.assertContains(response, "Выберите файл PDF, DOC или DOCX.", status_code=400)
            self.assertFalse(Article.objects.exists())

            def fail_on_second_file(field_file, upload, stored):
                if stored:
                    raise MediaWriteError("Не удалось сохранить файл.")
                store_upload(field_file, upload, stored)

            with patch("apps.content.services.store_upload", side_effect=fail_on_second_file):
                response = self.client.post(tab, {
                    "rights_confirmed": "on",
                    "uploads": [SimpleUploadedFile("lecture.pdf", b"lecture"), SimpleUploadedFile("notes.docx", b"notes")],
                })
            self.assertContains(response, "Не удалось сохранить файл.", status_code=400)
            self.assertFalse(Article.objects.exists())
            self.assertFalse(any(path.is_file() for path in Path(media).rglob("*")))

    def test_lesson_tabs_sort_numerically_with_unnumbered_materials_last(self):
        semester, discipline, _, lecture = self.catalog
        seminar = MaterialType.objects.get(slug="seminary")
        detail = reverse("catalog:semester_discipline", args=[semester.number, discipline.slug])
        self.client.force_login(self.author)
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            for material_type in (lecture, seminar):
                with self.subTest(material_type=material_type.slug):
                    tab = detail + f"?type={material_type.slug}"
                    for number in (1, 10, 2, None):
                        name = f"{material_type.slug}-{number}"
                        response = self.client.post(tab, {
                            "rights_confirmed": "on",
                            "lesson_number": number if number is not None else "",
                            "uploads": SimpleUploadedFile(name + ".pdf", b"lesson"),
                        })
                        self.assertRedirects(response, tab + "&upload=1", fetch_redirect_response=False)
                        version = ArticleVersion.objects.pending().get(title=name)
                        self.moderate("admin:content_articleversion_changelist", version.pk, "publish_selected")
                    self.assertEqual(
                        [version.lesson_number for version in self.client.get(tab).context["page_obj"]],
                        [1, 2, 10, None],
                    )

    def test_author_draft_download_and_moderation_preserve_published_revision(self):
        _, _, slot, material_type = self.catalog
        self.client.force_login(self.author)
        guest = Client()
        other = Client()
        other.force_login(self.other)
        moderator = Client()
        moderator.force_login(self.moderator)
        payload = {
            "semester_discipline": slot.pk, "material_type": material_type.pk, "title": "Текст лекции",
            "lesson_number": 10, "content": "Тезисы",
        }
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(reverse("content:new_material"), {
                **payload,
                "uploads": [SimpleUploadedFile("конспект.txt", b"lecture"), SimpleUploadedFile("examples.txt", b"examples")],
            })
            version = ArticleVersion.objects.get(article__author=self.author)
            self.assertEqual(version.lesson_number, 10)
            article = version.article
            attachment = version.attachments.get(original_name="конспект.txt")
            self.assertEqual(version.attachments.count(), 2)
            revision = reverse("content:revision", args=[article.pk, version.pk])
            private = reverse("content:private_download", args=[article.pk, version.pk, attachment.pk])
            public = reverse("content:download", args=[article.pk, attachment.pk])
            self.assertRedirects(response, revision)
            self.assertEqual(other.get(revision).status_code, 404)
            self.assertEqual(other.get(private).status_code, 404)
            self.assertEqual(guest.get(public).status_code, 404)
            self.assertEqual(guest.get(attachment.file.url).status_code, 404)
            self.assertEqual(b"".join(self.client.get(private).streaming_content), b"lecture")

            review = reverse("content:review_submit", args=[article.pk, version.pk])
            self.assertEqual(self.client.post(review).status_code, 400)
            self.assertRedirects(self.client.post(review, {"rights_confirmed": "on"}), revision)
            admin_review = reverse("admin:content_articleversion_change", args=[version.pk])
            check = moderator.get(admin_review)
            self.assertContains(check, private)
            self.assertNotContains(check, 'name="_save"')
            self.assertEqual(b"".join(moderator.get(private).streaming_content), b"lecture")
            self.assertEqual(other.post(reverse("admin:content_articleversion_changelist"), {
                "action": "publish_selected", ACTION_CHECKBOX_NAME: [version.pk],
            }).status_code, 302)  # Non-staff is sent to the Admin login.
            version.refresh_from_db()
            self.assertEqual(version.status, ArticleVersion.Status.PENDING)
            self.moderate("admin:content_articleversion_changelist", version.pk, "publish_selected")
            self.assertTrue(self.author.notifications.filter(type=Notification.Type.ARTICLE_PUBLISHED).exists())

            detail = reverse("content:detail", args=[article.pk])
            self.assertContains(guest.get(detail), payload["title"])
            self.assertRedirects(guest.get(public), reverse("accounts:login") + "?next=" + public)
            self.assertEqual(b"".join(other.get(public).streaming_content), b"lecture")
            title = "Новая редакция лекции"
            edit_url = reverse("content:edit_version", args=[article.pk, version.pk])
            self.assertEqual(self.client.get(edit_url).context["form"]["lesson_number"].value(), 10)
            self.assertEqual(self.client.post(edit_url, {**payload, "title": title, "lesson_number": 2}).status_code, 302)
            second = article.versions.get(version_number=2)
            self.assertEqual(second.lesson_number, 2)
            version.refresh_from_db()
            self.assertEqual(version.lesson_number, 10)
            self.assertEqual(second.attachments.get(original_name="конспект.txt").file.name, attachment.file.name)
            self.assertNotContains(guest.get(detail), title)
            workspace = reverse("content:workspace", args=[article.pk])
            self.assertContains(self.client.get(workspace), title)

            self.moderate("admin:content_article_changelist", article.pk, "soft_delete_selected")
            self.assertEqual(guest.get(detail).status_code, 404)
            self.assertEqual(guest.get(public).status_code, 404)
            self.assertContains(self.client.get(workspace), title)
            self.assertEqual(self.client.post(workspace + "restore/").status_code, 404)

    def test_comment_report_and_feedback_notifications(self):
        article, _ = create_published_article(self.author, self.moderator, catalog=self.catalog)
        self.client.force_login(self.other)
        guest = Client()
        detail = reverse("content:detail", args=[article.pk])
        text = "Подскажите, где разобрать примеры?"
        response = self.client.post(reverse("content:comment_create", args=[article.pk]), {"content": text})
        self.assertRedirects(response, detail + "#comments")
        comment = Comment.objects.get(article=article)
        self.assertNotContains(guest.get(detail), text)
        self.moderate("admin:content_comment_changelist", comment.pk, "approve_selected")
        self.assertContains(guest.get(detail), text)

        report_url = reverse("moderation:report_comment", args=[article.pk, comment.pk])
        self.assertEqual(self.client.post(report_url, {"reason": Report.Reason.OTHER}).status_code, 302)
        report = Report.objects.get(reporter=self.other, comment=comment)
        feedback = reverse("moderation:feedback")
        self.assertRedirects(self.client.post(feedback, {"subject": "Вопрос", "message": "Когда обновится каталог?"}), feedback)
        message = FeedbackMessage.objects.get(user=self.other)

        moderator = Client()
        moderator.force_login(self.moderator)
        close = reverse("admin:moderation_report_change", args=[report.pk])
        self.assertEqual(moderator.post(close, {"status": Report.Status.REJECTED}).status_code, 302)
        answer = reverse("admin:moderation_feedbackmessage_change", args=[message.pk])
        response = moderator.post(answer, {"status": FeedbackMessage.Status.ANSWERED, "response": "Обновим завтра."})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(feedback), "Обновим завтра.")

        notifications = reverse("accounts:notifications")
        page = self.client.get(notifications)
        self.assertContains(page, "Жалоба обработана")
        self.assertContains(page, "Комментарий опубликован")
        notice = self.other.notifications.get(type=Notification.Type.FEEDBACK_ANSWERED)
        read = reverse("accounts:read_notification", args=[notice.pk])
        self.assertRedirects(self.client.post(read), notifications)
        notice.refresh_from_db()
        self.assertTrue(notice.is_read)
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(read).status_code, 404)
        self.assertNotContains(self.client.get(feedback), "Обновим завтра.")
