from tempfile import TemporaryDirectory

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.roles import sync_roles
from apps.content.models import ArticleVersion, Comment
from apps.moderation.models import FeedbackMessage, Report
from apps.notifications.models import Notification
from apps.testing import create_catalog, create_moderator, create_pending_article, create_published_article, create_student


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

    def test_author_draft_download_and_moderation_preserve_published_revision(self):
        _, _, slot, material_type = self.catalog
        self.client.force_login(self.author)
        guest = Client()
        other = Client()
        other.force_login(self.other)
        moderator = Client()
        moderator.force_login(self.moderator)
        payload = {"semester_discipline": slot.pk, "material_type": material_type.pk, "title": "Текст лекции", "content": "Тезисы"}
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(reverse("content:new_material"), {
                **payload,
                "uploads": [SimpleUploadedFile("конспект.txt", b"lecture"), SimpleUploadedFile("examples.txt", b"examples")],
            })
            version = ArticleVersion.objects.get(article__author=self.author)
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
            self.assertEqual(self.client.post(edit_url, {**payload, "title": title}).status_code, 302)
            second = article.versions.get(version_number=2)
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
