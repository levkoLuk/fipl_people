"""Сценарные тесты версионирования статей.

Проверяется основной сценарий ТЗ:

1. автор создаёт статью и отправляет первую редакцию на проверку;
2. модератор публикует первую редакцию;
3. автор создаёт вторую редакцию и отправляет её на проверку;
4. до одобрения посетители видят первую (опубликованную) редакцию;
5. после одобрения вторая становится ``published``, первая — ``archived``;
6. история редакций сохраняется полностью.
"""

from django.test import TestCase

from apps.content.models import ArticleVersion, Comment
from apps.content.services import (
    InvalidStatusTransition,
    approve_comment,
    create_draft_version,
    hide_comment,
    next_version_number,
    publish_version,
    reject_comment,
    reject_version,
    return_for_revision,
    submit_for_review,
)
from apps.moderation.models import ModerationEvent
from apps.notifications.models import AuditLog, Notification
from apps.testing import (
    create_article,
    create_catalog,
    create_moderator,
    create_pending_article,
    create_published_article,
    create_student,
)


class VersionWorkflowTests(TestCase):
    def setUp(self):
        self.author = create_student("author@g.nsu.ru")
        self.moderator = create_moderator("moder@g.nsu.ru")
        self.catalog = create_catalog()
        self.article, self.v1 = create_article(self.author, catalog=self.catalog)

    def _publish_new_version(self, version):
        submit_for_review(version)
        return publish_version(version, moderator=self.moderator)

    def test_full_scenario_publish_then_replace(self):
        # 1. Первая редакция уходит на проверку.
        self.v1 = submit_for_review(self.v1)
        self.assertEqual(self.v1.status, ArticleVersion.Status.PENDING)
        self.assertIsNotNone(self.v1.submitted_at)

        # 2. Модератор публикует первую редакцию.
        self.v1 = publish_version(self.v1, moderator=self.moderator, reason="Хороший конспект")
        self.assertEqual(self.v1.status, ArticleVersion.Status.PUBLISHED)
        self.assertIsNotNone(self.v1.published_at)
        self.assertEqual(self.v1.reviewed_by, self.moderator)
        self.assertEqual(self.article.published_version, self.v1)

        # 3. Автор создаёт вторую редакцию.
        self.v2 = create_draft_version(
            self.article,
            created_by=self.author,
            semester_discipline=self.catalog[2],
            material_type=self.catalog[3],
            title="Конспект лекций, исправленный",
            content="Обновлённое содержание.",
        )
        self.assertEqual(self.v2.version_number, 2)
        self.assertEqual(self.v2.status, ArticleVersion.Status.DRAFT)

        # 4. Вторая редакция на проверке — посетители видят первую.
        self.v2 = submit_for_review(self.v2)
        self.assertEqual(self.v2.status, ArticleVersion.Status.PENDING)
        self.assertEqual(self.article.published_version, self.v1)
        self.assertEqual(self.article.pending_version, self.v2)
        self.assertEqual(self.article.versions.published().count(), 1)

        # 5. Публикация второй редакции архивирует первую.
        self.v2 = publish_version(self.v2, moderator=self.moderator)
        self.v1.refresh_from_db()
        self.assertEqual(self.v1.status, ArticleVersion.Status.ARCHIVED)
        self.assertEqual(self.v2.status, ArticleVersion.Status.PUBLISHED)
        self.assertEqual(self.article.published_version, self.v2)

        # 6. История сохранена: обе редакции на месте, номера уникальны.
        self.assertEqual(self.article.versions.count(), 2)
        self.assertEqual(
            list(self.article.versions.values_list("version_number", "status")),
            [(1, ArticleVersion.Status.ARCHIVED), (2, ArticleVersion.Status.PUBLISHED)],
        )
        self.assertIsNone(self.article.pending_version)

    def test_archived_version_keeps_its_content(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        original_content = self.v1.content
        v2 = create_draft_version(
            self.article,
            created_by=self.author,
            semester_discipline=self.catalog[2],
            material_type=self.catalog[3],
            title="Новая редакция",
            content="Совсем другой текст.",
        )
        publish_version(submit_for_review(v2), moderator=self.moderator)

        self.v1.refresh_from_db()
        self.assertEqual(self.v1.status, ArticleVersion.Status.ARCHIVED)
        self.assertEqual(self.v1.content, original_content)
        self.assertEqual(self.v1.title, "Конспект лекций")
        self.assertIsNotNone(self.v1.published_at)

    def test_moderation_history_is_recorded(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        events = ModerationEvent.objects.filter(article_version=self.v1)
        self.assertEqual(events.count(), 1)
        event = events.get()
        self.assertEqual(event.action, ModerationEvent.Action.APPROVE)
        self.assertEqual(event.moderator, self.moderator)
        self.assertEqual(event.article_version, self.v1)
        self.assertIsNone(event.comment)

    def test_author_is_notified_about_publication(self):
        publish_version(submit_for_review(self.v1), moderator=self.moderator)
        notification = Notification.objects.get(
            user=self.author, type=Notification.Type.ARTICLE_PUBLISHED
        )
        self.assertFalse(notification.is_read)
        self.assertIsNone(notification.read_at)

    def test_audit_log_written_on_publication(self):
        publish_version(submit_for_review(self.v1), moderator=self.moderator)
        entry = AuditLog.objects.get(action=AuditLog.Action.MODERATION_ACTION)
        self.assertEqual(entry.actor, self.moderator)
        self.assertEqual(entry.object_type, "content.articleversion")
        self.assertEqual(entry.object_id, str(self.v1.pk))

    def test_publication_requires_pending_status(self):
        with self.assertRaises(InvalidStatusTransition):
            publish_version(self.v1, moderator=self.moderator)

    def test_submit_requires_draft_or_rejected(self):
        published = create_published_article(self.author, self.moderator, catalog=self.catalog)[1]
        with self.assertRaises(InvalidStatusTransition):
            submit_for_review(published)

    def test_reject_version(self):
        self.v1 = submit_for_review(self.v1)
        self.v1 = reject_version(self.v1, moderator=self.moderator, reason="Не хватает источников")
        self.assertEqual(self.v1.status, ArticleVersion.Status.REJECTED)
        self.assertEqual(self.v1.review_comment, "Не хватает источников")
        self.assertEqual(
            ModerationEvent.objects.get(article_version=self.v1).action,
            ModerationEvent.Action.REJECT,
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.author, type=Notification.Type.ARTICLE_REJECTED
            ).exists()
        )

    def test_reject_requires_reason(self):
        self.v1 = submit_for_review(self.v1)
        with self.assertRaises(InvalidStatusTransition):
            reject_version(self.v1, moderator=self.moderator, reason="")

    def test_rejected_version_can_be_resubmitted(self):
        self.v1 = submit_for_review(self.v1)
        reject_version(self.v1, moderator=self.moderator, reason="Доработать")
        self.v1 = submit_for_review(self.v1)
        self.assertEqual(self.v1.status, ArticleVersion.Status.PENDING)

    def test_return_for_revision_sets_draft(self):
        self.v1 = submit_for_review(self.v1)
        self.v1 = return_for_revision(
            self.v1, moderator=self.moderator, reason="Уточнить структуру"
        )
        self.assertEqual(self.v1.status, ArticleVersion.Status.DRAFT)
        self.assertEqual(
            ModerationEvent.objects.get(article_version=self.v1).action,
            ModerationEvent.Action.RETURN_FOR_REVISION,
        )

    def test_previous_published_version_survives_rejection_of_new(self):
        self.v1 = publish_version(submit_for_review(self.v1), moderator=self.moderator)
        v2 = create_draft_version(
            self.article,
            created_by=self.author,
            semester_discipline=self.catalog[2],
            material_type=self.catalog[3],
            title="Черновик новой редакции",
        )
        submit_for_review(v2)
        reject_version(v2, moderator=self.moderator, reason="Не подходит")

        self.v1.refresh_from_db()
        self.assertEqual(self.v1.status, ArticleVersion.Status.PUBLISHED)
        self.assertEqual(self.article.published_version, self.v1)

    def test_next_version_number_increments(self):
        self.assertEqual(next_version_number(self.article), 2)
        publish_version(submit_for_review(self.v1), moderator=self.moderator)
        self.assertEqual(next_version_number(self.article), 2)

    def test_no_version_is_lost_after_several_cycles(self):
        publish_version(submit_for_review(self.v1), moderator=self.moderator)
        for number in (2, 3):
            version = create_draft_version(
                self.article,
                created_by=self.author,
                semester_discipline=self.catalog[2],
                material_type=self.catalog[3],
                title=f"Редакция {number}",
            )
            publish_version(submit_for_review(version), moderator=self.moderator)

        self.assertEqual(self.article.versions.count(), 3)
        self.assertEqual(self.article.versions.published().count(), 1)
        self.assertEqual(
            self.article.versions.filter(status=ArticleVersion.Status.ARCHIVED).count(),
            2,
        )
        self.assertEqual(
            list(self.article.versions.values_list("version_number", flat=True)),
            [1, 2, 3],
        )


class CommentWorkflowTests(TestCase):
    def setUp(self):
        self.author = create_student("commenter@g.nsu.ru")
        self.moderator = create_moderator("moder@g.nsu.ru")
        self.article, _ = create_article(self.author)
        self.comment = Comment.objects.create(
            article=self.article, author=self.author, content="Полезный конспект"
        )

    def test_comment_is_hidden_until_approved(self):
        self.assertEqual(self.article.comments.published().count(), 0)
        approve_comment(self.comment, moderator=self.moderator)
        self.assertEqual(self.article.comments.published().count(), 1)

    def test_approve_records_event_and_notification(self):
        approve_comment(self.comment, moderator=self.moderator)
        event = ModerationEvent.objects.get(comment=self.comment)
        self.assertEqual(event.action, ModerationEvent.Action.APPROVE)
        self.assertIsNone(event.article_version)
        self.assertTrue(
            Notification.objects.filter(
                user=self.author, type=Notification.Type.COMMENT_PUBLISHED
            ).exists()
        )

    def test_reject_comment(self):
        reject_comment(self.comment, moderator=self.moderator, reason="Спам")
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.status, Comment.Status.REJECTED)
        self.assertEqual(
            ModerationEvent.objects.get(comment=self.comment).action,
            ModerationEvent.Action.REJECT,
        )

    def test_hide_published_comment(self):
        approve_comment(self.comment, moderator=self.moderator)
        hide_comment(self.comment, moderator=self.moderator, reason="Нарушение правил")
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.status, Comment.Status.HIDDEN)
        self.assertEqual(self.hide_events().count(), 1)

    def hide_events(self):
        return ModerationEvent.objects.filter(
            comment=self.comment, action=ModerationEvent.Action.HIDE
        )

    def test_hide_twice_is_rejected(self):
        hide_comment(self.comment, moderator=self.moderator)
        with self.assertRaises(InvalidStatusTransition):
            hide_comment(self.comment, moderator=self.moderator)

    def test_reject_requires_reason(self):
        with self.assertRaises(InvalidStatusTransition):
            reject_comment(self.comment, moderator=self.moderator, reason="")
