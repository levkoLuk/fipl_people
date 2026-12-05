"""Тесты транзакционного поведения версионирования статей.

Используется :class:`~django.test.TransactionTestCase`: проверяются реальные
фиксации транзакций и ограничения базы данных, включая частичные уникальные
индексы ``uniq_published_version_per_article`` и
``uniq_pending_version_per_article``.
"""

import unittest

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from apps.content.models import ArticleVersion
from apps.content.services import (
    InvalidStatusTransition,
    create_draft_version,
    publish_version,
    reject_version,
    return_for_revision,
    submit_for_review,
)
from apps.testing import (
    create_article,
    create_catalog,
    create_moderator,
    create_published_article,
    create_student,
)


class PendingVersionConstraintTests(TransactionTestCase):
    """Не более одной редакции на проверке у статьи."""

    def setUp(self):
        self.author = create_student()
        self.catalog = create_catalog()
        self.article, self.v1 = create_article(self.author, catalog=self.catalog)
        self.moderator = create_moderator()

    def _version(self, number: int) -> ArticleVersion:
        return create_draft_version(
            self.article,
            created_by=self.author,
            semester_discipline=self.catalog[2],
            material_type=self.catalog[3],
            title=f"Редакция {number}",
        )

    def test_two_pending_versions_are_forbidden_by_database(self):
        submit_for_review(self.v1)
        second = self._version(2)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ArticleVersion.objects.filter(pk=second.pk).update(
                    status=ArticleVersion.Status.PENDING
                )

    def test_submit_second_version_is_rejected_with_clear_error(self):
        submit_for_review(self.v1)
        second = self._version(2)
        with self.assertRaises(InvalidStatusTransition):
            submit_for_review(second)
        self.assertEqual(self.article.versions.pending().count(), 1)

    def test_published_and_pending_can_coexist(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        second = self._version(2)
        second = submit_for_review(second)
        self.assertEqual(self.article.versions.published().count(), 1)
        self.assertEqual(self.article.versions.pending().count(), 1)
        self.assertEqual(self.article.published_version, self.v1)
        self.assertEqual(self.article.pending_version, second)

    def test_two_published_versions_are_forbidden(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        second = self._version(2)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ArticleVersion.objects.filter(pk=second.pk).update(
                    status=ArticleVersion.Status.PUBLISHED,
                    published_at=self.v1.published_at,
                )

    def test_rejection_does_not_affect_published_version(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        second = submit_for_review(self._version(2))
        reject_version(second, moderator=self.moderator, reason="Не подходит")

        self.v1.refresh_from_db()
        self.assertEqual(self.v1.status, ArticleVersion.Status.PUBLISHED)
        self.assertEqual(self.article.published_version, self.v1)
        self.assertIsNone(self.article.pending_version)

    def test_publishing_new_version_archives_previous(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        second = submit_for_review(self._version(2))
        second = publish_version(second, moderator=self.moderator)

        self.v1.refresh_from_db()
        self.assertEqual(self.v1.status, ArticleVersion.Status.ARCHIVED)
        self.assertEqual(second.status, ArticleVersion.Status.PUBLISHED)
        self.assertEqual(self.article.versions.count(), 2)
        self.assertEqual(self.article.versions.published().count(), 1)

    def test_return_for_revision_frees_pending_slot(self):
        first = submit_for_review(self.v1)
        return_for_revision(first, moderator=self.moderator, reason="Доработать")
        second = self._version(2)
        second = submit_for_review(second)
        self.assertEqual(second.status, ArticleVersion.Status.PENDING)


class PublishTransactionTests(TransactionTestCase):
    """Публикация блокирует статью и перечитывает редакцию под блокировкой."""

    def setUp(self):
        self.author = create_student("author@g.nsu.ru")
        self.moderator = create_moderator("moder@g.nsu.ru")
        self.catalog = create_catalog()

    def test_stale_version_object_cannot_be_published(self):
        article, version = create_published_article(
            self.author, self.moderator, catalog=self.catalog
        )
        stale = ArticleVersion.objects.get(pk=version.pk)  # status=published
        with self.assertRaises(InvalidStatusTransition):
            publish_version(stale, moderator=self.moderator)

    def test_publish_rechecks_status_under_lock(self):
        article, version = create_article(self.author, catalog=self.catalog)
        pending = submit_for_review(version)
        stale = ArticleVersion.objects.get(pk=pending.pk)

        # Пока «мы держали» устаревший объект, редакцию отклонили.
        reject_version(pending, moderator=self.moderator, reason="Дубликат")
        with self.assertRaises(InvalidStatusTransition):
            publish_version(stale, moderator=self.moderator)

        stale.refresh_from_db()
        self.assertEqual(stale.status, ArticleVersion.Status.REJECTED)

    def test_generation_is_atomic_on_error(self):
        """Ошибка внутри публикации откатывает и архивирование, и события."""
        from apps.moderation.models import ModerationEvent
        from apps.notifications.models import Notification

        article, version = create_published_article(
            self.author, self.moderator, catalog=self.catalog
        )
        second = submit_for_review(
            create_draft_version(
                article,
                created_by=self.author,
                semester_discipline=self.catalog[2],
                material_type=self.catalog[3],
                title="Вторая редакция",
            )
        )
        events_before = ModerationEvent.objects.count()
        notifications_before = Notification.objects.count()

        # Искусственно вызываем ошибку внутри транзакции публикации.
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                publish_version(second, moderator=self.moderator)
                raise RuntimeError("сбой после публикации")

        version.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(version.status, ArticleVersion.Status.PUBLISHED)
        self.assertEqual(second.status, ArticleVersion.Status.PENDING)
        self.assertEqual(ModerationEvent.objects.count(), events_before)
        self.assertEqual(Notification.objects.count(), notifications_before)

    @unittest.skipUnless(
        connection.vendor == "postgresql",
        "SELECT ... FOR UPDATE выполняет только PostgreSQL; SQLite игнорирует блокировки",
    )
    def test_publish_locks_parent_article(self):
        article, version = create_article(self.author, catalog=self.catalog)
        pending = submit_for_review(version)

        with CaptureQueriesContext(connection) as captured:
            publish_version(pending, moderator=self.moderator)

        statements = [query["sql"] for query in captured.captured_queries]
        locked_articles = [
            sql
            for sql in statements
            if 'FROM "content_article"' in sql and "FOR UPDATE" in sql
        ]
        self.assertTrue(
            locked_articles,
            "публикация должна блокировать родительскую статью через SELECT ... FOR UPDATE",
        )
