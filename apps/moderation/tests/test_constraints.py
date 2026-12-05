"""Проверка ограничений базы данных, добавленных на втором этапе."""

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.moderation.models import FeedbackMessage, Report
from apps.testing import create_article, create_student


class StatusDomainConstraintTests(TestCase):
    """Домены статусов защищены CHECK-ограничениями, а не только choices."""

    @classmethod
    def setUpTestData(cls):
        cls.user = create_student("author@g.nsu.ru")
        cls.article, _ = create_article(cls.user)

    def test_report_status_domain_is_enforced(self):
        report = Report.objects.create(
            reporter=self.user, article=self.article, reason=Report.Reason.SPAM
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Report.objects.filter(pk=report.pk).update(status="archived")

    def test_feedback_status_domain_is_enforced(self):
        message = FeedbackMessage.objects.create(
            user=self.user, subject="Тема", message="Текст"
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                FeedbackMessage.objects.filter(pk=message.pk).update(status="done")

    def test_valid_statuses_are_accepted(self):
        report = Report.objects.create(
            reporter=self.user, article=self.article, reason=Report.Reason.SPAM
        )
        for status in Report.Status.values:
            with self.subTest(status=status):
                resolved_at = (
                    timezone.now()
                    if status in (Report.Status.RESOLVED, Report.Status.REJECTED)
                    else None
                )
                Report.objects.filter(pk=report.pk).update(
                    status=status, resolved_at=resolved_at
                )

        message = FeedbackMessage.objects.create(
            user=self.user, subject="Тема", message="Текст"
        )
        for status in FeedbackMessage.Status.values:
            with self.subTest(status=status):
                answered_at = (
                    timezone.now()
                    if status == FeedbackMessage.Status.ANSWERED
                    else None
                )
                FeedbackMessage.objects.filter(pk=message.pk).update(
                    status=status, answered_at=answered_at
                )

    def test_constraints_exist_in_database(self):
        ddl = self._ddl_text("moderation_report") + self._ddl_text(
            "moderation_feedbackmessage"
        )
        self.assertIn("report_status_valid", ddl)
        self.assertIn("feedback_status_valid", ddl)

    @staticmethod
    def _ddl_text(table: str) -> str:
        """DDL таблицы: работает и на PostgreSQL, и на SQLite."""
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT string_agg(conname, ' ') || ' ' ||
                           string_agg(pg_get_constraintdef(oid), ' ')
                    FROM pg_constraint
                    WHERE conrelid = %s::regclass AND contype = 'c'
                    """,
                    [table],
                )
                row = cursor.fetchone()
                return (row[0] if row and row[0] else "") or ""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = %s",
                [table],
            )
            row = cursor.fetchone()
            return (row[0] if row and row[0] else "") or ""


class ArticleVersionConstraintIntrospectionTests(TestCase):
    """Частичные уникальные индексы присутствуют в обеих поддерживаемых СУБД."""

    def test_model_declares_partial_unique_constraints(self):
        from apps.content.models import ArticleVersion

        names = {constraint.name for constraint in ArticleVersion._meta.constraints}
        self.assertIn("uniq_published_version_per_article", names)
        self.assertIn("uniq_pending_version_per_article", names)

    @staticmethod
    def _index_sql() -> list[str]:
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT indexdef FROM pg_indexes WHERE tablename = %s",
                    ["content_articleversion"],
                )
                return [row[0] for row in cursor.fetchall()]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = %s",
                ["content_articleversion"],
            )
            return [row[0] or "" for row in cursor.fetchall()]

    def test_published_partial_index_is_partial(self):
        definitions = " ".join(self._index_sql()).lower()
        self.assertIn("uniq_published_version_per_article", definitions)
        self.assertIn("published", definitions)

    def test_pending_partial_index_is_partial(self):
        definitions = " ".join(self._index_sql()).lower()
        self.assertIn("uniq_pending_version_per_article", definitions)
        self.assertIn("pending", definitions)
