"""Тесты моделей модерации, жалоб и обращений."""

from django.contrib import admin
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.content.models import Comment
from apps.moderation.models import FeedbackMessage, ModerationEvent, Report
from apps.notifications.models import AuditLog
from apps.testing import create_article, create_moderator, create_student


class ModerationEventConstraintTests(TestCase):
    def setUp(self):
        self.moderator = create_moderator()
        self.author = create_student()
        self.article, self.version = create_article(self.author)
        self.comment = Comment.objects.create(
            article=self.article, author=self.author, content="Текст"
        )

    def test_event_can_reference_version(self):
        event = ModerationEvent.objects.create(
            moderator=self.moderator,
            article_version=self.version,
            action=ModerationEvent.Action.APPROVE,
        )
        self.assertEqual(event.article_version, self.version)
        self.assertIsNone(event.comment)

    def test_event_can_reference_comment(self):
        event = ModerationEvent.objects.create(
            moderator=self.moderator,
            comment=self.comment,
            action=ModerationEvent.Action.HIDE,
            reason="Спам",
        )
        self.assertEqual(event.comment, self.comment)
        self.assertIsNone(event.article_version)

    def test_event_cannot_reference_both_objects(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ModerationEvent.objects.create(
                    moderator=self.moderator,
                    article_version=self.version,
                    comment=self.comment,
                    action=ModerationEvent.Action.APPROVE,
                )

    def test_event_cannot_reference_nothing(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ModerationEvent.objects.create(
                    moderator=self.moderator,
                    action=ModerationEvent.Action.APPROVE,
                )

    def test_version_with_events_cannot_be_deleted(self):
        from django.db.models.deletion import ProtectedError

        ModerationEvent.objects.create(
            moderator=self.moderator,
            article_version=self.version,
            action=ModerationEvent.Action.APPROVE,
        )
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.version.delete()

    def test_audit_log_not_deleted_with_moderator(self):
        ModerationEvent.objects.create(
            moderator=self.moderator,
            article_version=self.version,
            action=ModerationEvent.Action.APPROVE,
        )
        from django.db.models.deletion import ProtectedError

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.moderator.delete()


class ReportConstraintTests(TestCase):
    def setUp(self):
        self.reporter = create_student("reporter@g.nsu.ru")
        self.author = create_student("author@g.nsu.ru")
        self.article, _ = create_article(self.author)
        self.comment = Comment.objects.create(
            article=self.article, author=self.author, content="Текст"
        )

    def test_report_about_article(self):
        report = Report.objects.create(
            reporter=self.reporter,
            article=self.article,
            reason=Report.Reason.WRONG_CATEGORY,
            description="Не тот семестр",
        )
        self.assertEqual(report.status, Report.Status.NEW)
        self.assertIsNone(report.resolved_at)

    def test_report_about_comment(self):
        report = Report.objects.create(
            reporter=self.reporter, comment=self.comment, reason=Report.Reason.SPAM
        )
        self.assertIsNone(report.article)

    def test_report_cannot_reference_both_objects(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Report.objects.create(
                    reporter=self.reporter,
                    article=self.article,
                    comment=self.comment,
                    reason=Report.Reason.SPAM,
                )

    def test_report_cannot_reference_nothing(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Report.objects.create(reporter=self.reporter, reason=Report.Reason.OTHER)

    def test_closed_report_requires_date(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Report.objects.create(
                    reporter=self.reporter,
                    article=self.article,
                    reason=Report.Reason.SPAM,
                    status=Report.Status.RESOLVED,
                )

    def test_open_report_cannot_have_date(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Report.objects.create(
                    reporter=self.reporter,
                    article=self.article,
                    reason=Report.Reason.SPAM,
                    status=Report.Status.NEW,
                    resolved_at=timezone.now(),
                )

    def test_resolved_report_with_date(self):
        report = Report.objects.create(
            reporter=self.reporter,
            article=self.article,
            reason=Report.Reason.SPAM,
            status=Report.Status.RESOLVED,
            resolved_at=timezone.now(),
            assigned_to=create_moderator(),
        )
        self.assertIsNotNone(report.resolved_at)

    def test_reporter_is_protected(self):
        from django.db.models.deletion import ProtectedError

        Report.objects.create(
            reporter=self.reporter, article=self.article, reason=Report.Reason.SPAM
        )
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.reporter.delete()

    def test_report_is_deleted_with_target_article(self):
        Report.objects.create(
            reporter=self.reporter, article=self.article, reason=Report.Reason.SPAM
        )
        self.article.delete()
        self.assertEqual(Report.objects.count(), 0)


class FeedbackMessageTests(TestCase):
    def setUp(self):
        self.user = create_student()

    def test_default_status(self):
        message = FeedbackMessage.objects.create(
            user=self.user, subject="Вопрос", message="Как добавить материал?"
        )
        self.assertEqual(message.status, FeedbackMessage.Status.NEW)
        self.assertIsNone(message.answered_at)

    def test_answered_requires_date(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                FeedbackMessage.objects.create(
                    user=self.user,
                    subject="Вопрос",
                    message="Текст",
                    status=FeedbackMessage.Status.ANSWERED,
                )

    def test_answered_with_date(self):
        message = FeedbackMessage.objects.create(
            user=self.user,
            subject="Вопрос",
            message="Текст",
            status=FeedbackMessage.Status.ANSWERED,
            response="Ответ",
            answered_at=timezone.now(),
        )
        self.assertIsNotNone(message.answered_at)

    def test_user_is_protected(self):
        from django.db.models.deletion import ProtectedError

        FeedbackMessage.objects.create(user=self.user, subject="Тема", message="Текст")
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.user.delete()


class AdminReadOnlyTests(TestCase):
    """Журнальные модели нельзя изменить или удалить через админку."""

    def _admin_class(self, model):
        return admin.site._registry[model]

    def test_moderation_event_is_read_only(self):
        model_admin = self._admin_class(ModerationEvent)
        self.assertFalse(model_admin.has_add_permission(request=None))
        self.assertFalse(model_admin.has_change_permission(request=None))
        self.assertFalse(model_admin.has_delete_permission(request=None))

    def test_audit_log_is_read_only(self):
        model_admin = self._admin_class(AuditLog)
        self.assertFalse(model_admin.has_add_permission(request=None))
        self.assertFalse(model_admin.has_change_permission(request=None))
        self.assertFalse(model_admin.has_delete_permission(request=None))

    def test_article_hard_delete_disabled(self):
        from apps.content.models import Article

        self.assertFalse(self._admin_class(Article).has_delete_permission(request=None))

    def test_all_models_registered(self):
        from apps.accounts.models import ExternalAccount, Profile, ProfileLink, User
        from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
        from apps.content.models import ArticleVersion, FileAttachment

        for model in (
            User,
            Profile,
            ProfileLink,
            ExternalAccount,
            Semester,
            Discipline,
            SemesterDiscipline,
            MaterialType,
            ArticleVersion,
            FileAttachment,
            Report,
            FeedbackMessage,
            ModerationEvent,
            AuditLog,
        ):
            with self.subTest(model=model.__name__):
                self.assertIn(model, admin.site._registry)
