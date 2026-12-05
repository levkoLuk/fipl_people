"""Дымовые тесты административной панели.

Проверяется, что конфигурация админки работоспособна: списки, фильтры, поиск,
страницы изменения и режим «только просмотр» для журналов.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
from apps.content.models import Article, ArticleVersion, Comment, FileAttachment
from apps.moderation.models import FeedbackMessage, ModerationEvent, Report
from apps.notifications.models import AuditLog, Notification
from apps.testing import (
    create_article,
    create_catalog,
    create_moderator,
    create_published_article,
    create_student,
)

User = get_user_model()


class AdminSmokeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )
        cls.author = create_student("author@g.nsu.ru")
        cls.moderator = create_moderator("moder@g.nsu.ru")
        cls.catalog = create_catalog()
        cls.article, cls.version = create_published_article(
            cls.author, cls.moderator, catalog=cls.catalog
        )
        cls.comment = Comment.objects.create(
            article=cls.article, author=cls.author, content="Комментарий", status="published"
        )
        cls.report = Report.objects.create(
            reporter=cls.author,
            article=cls.article,
            reason=Report.Reason.SPAM,
            status=Report.Status.RESOLVED,
            resolved_at=timezone.now(),
        )
        cls.feedback = FeedbackMessage.objects.create(
            user=cls.author, subject="Вопрос", message="Текст"
        )
        cls.moderation_event = ModerationEvent.objects.create(
            moderator=cls.moderator,
            article_version=cls.version,
            action=ModerationEvent.Action.APPROVE,
        )
        cls.notification = Notification.objects.create(
            user=cls.author, type=Notification.Type.SYSTEM, title="Заголовок"
        )
        cls.audit_log = AuditLog.objects.create(
            actor=cls.admin, action=AuditLog.Action.ROLE_CHANGED
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def test_admin_index(self):
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 200)

    def test_all_changelists_render(self):
        models = (
            (User, "accounts"),
            (Semester, "catalog"),
            (Discipline, "catalog"),
            (SemesterDiscipline, "catalog"),
            (MaterialType, "catalog"),
            (Article, "content"),
            (ArticleVersion, "content"),
            (FileAttachment, "content"),
            (Comment, "content"),
            (ModerationEvent, "moderation"),
            (Report, "moderation"),
            (FeedbackMessage, "moderation"),
            (Notification, "notifications"),
            (AuditLog, "notifications"),
        )
        for model, app_label in models:
            url = reverse(f"admin:{app_label}_{model._meta.model_name}_changelist")
            with self.subTest(model=model.__name__):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_changelist_search_and_filters(self):
        url = reverse("admin:content_articleversion_changelist")
        response = self.client.get(url, {"q": "Конспект", "status": "published"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Конспект")

    def test_article_change_page_shows_versions(self):
        response = self.client.get(
            reverse("admin:content_article_change", args=[self.article.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Конспект лекций")

    def test_article_version_change_page(self):
        response = self.client.get(
            reverse("admin:content_articleversion_change", args=[self.version.pk])
        )
        self.assertEqual(response.status_code, 200)
        # В inline отображается история модерации этой редакции.
        self.assertContains(response, "Одобрение")
        self.assertContains(response, "moder@g.nsu.ru")

    def test_comment_change_page(self):
        response = self.client.get(
            reverse("admin:content_comment_change", args=[self.comment.pk])
        )
        self.assertEqual(response.status_code, 200)

    def test_audit_log_is_viewable(self):
        url = reverse("admin:notifications_auditlog_changelist")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        change_url = reverse(
            "admin:notifications_auditlog_change", args=[self.audit_log.pk]
        )
        self.assertEqual(self.client.get(change_url).status_code, 200)

    def test_audit_log_cannot_be_added(self):
        response = self.client.get(reverse("admin:notifications_auditlog_add"))
        self.assertEqual(response.status_code, 403)

    def test_audit_log_cannot_be_deleted(self):
        url = reverse("admin:notifications_auditlog_delete", args=[self.audit_log.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(AuditLog.objects.filter(pk=self.audit_log.pk).exists())

    def test_moderation_event_cannot_be_added(self):
        response = self.client.get(reverse("admin:moderation_moderationevent_add"))
        self.assertEqual(response.status_code, 403)

    def test_article_cannot_be_deleted(self):
        url = reverse("admin:content_article_delete", args=[self.article.pk])
        response = self.client.post(url, {"post": "yes"})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Article.objects.filter(pk=self.article.pk).exists())

    def test_soft_delete_action(self):
        article, _ = create_article(self.author, catalog=self.catalog, title="Черновик")
        url = reverse("admin:content_article_changelist")
        self.client.post(
            url,
            {
                "action": "soft_delete_selected",
                "_selected_action": [str(article.pk)],
            },
            follow=True,
        )
        article.refresh_from_db()
        self.assertIsNotNone(article.deleted_at)
