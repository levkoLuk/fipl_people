"""Тесты моделей статей, редакций, вложений и комментариев."""

import pathlib
import shutil
import tempfile

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.catalog.models import MaterialType, SemesterDiscipline
from apps.content.models import Article, ArticleVersion, Comment, FileAttachment
from apps.testing import (
    create_article,
    create_catalog,
    create_moderator,
    create_published_article,
    create_student,
)


class ArticleTests(TestCase):
    def setUp(self):
        self.author = create_student()

    def test_soft_delete_keeps_record(self):
        article, _ = create_article(self.author)
        article.soft_delete()
        self.assertTrue(Article.objects.filter(pk=article.pk).exists())
        self.assertFalse(Article.objects.visible().filter(pk=article.pk).exists())
        self.assertTrue(Article.objects.deleted().filter(pk=article.pk).exists())
        article.restore()
        self.assertTrue(Article.objects.visible().filter(pk=article.pk).exists())

    def test_author_cannot_be_deleted_with_articles(self):
        from django.db.models.deletion import ProtectedError

        create_article(self.author)
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.author.delete()

    def test_published_and_latest_version_helpers(self):
        moderator = create_moderator()
        article, published = create_published_article(self.author, moderator)
        self.assertEqual(article.published_version, published)
        self.assertIsNone(article.pending_version)
        self.assertEqual(article.latest_version, published)
        self.assertEqual(str(article), published.title)


class ArticleVersionConstraintTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.moderator = create_moderator()
        self.catalog = create_catalog()
        self.article, self.version = create_article(self.author, catalog=self.catalog)

    def _new_version(self, number: int, status: str = "draft") -> ArticleVersion:
        _, _, semester_discipline, material_type = self.catalog
        return ArticleVersion.objects.create(
            article=self.article,
            version_number=number,
            semester_discipline=semester_discipline,
            material_type=material_type,
            title=f"Редакция {number}",
            content="Текст",
            status=status,
            created_by=self.author,
        )

    def test_version_number_is_unique_per_article(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._new_version(1)

    def test_same_version_number_allowed_for_other_article(self):
        other_article, other_version = create_article(
            self.author, catalog=self.catalog, title="Другая статья"
        )
        self.assertEqual(other_version.version_number, 1)
        self.assertEqual(self.article.versions.filter(version_number=1).count(), 1)
        self.assertEqual(other_article.versions.filter(version_number=1).count(), 1)
        self.assertNotEqual(
            self.article.versions.get(version_number=1).pk, other_version.pk
        )

    def test_only_one_published_version_per_article(self):
        self.version.status = ArticleVersion.Status.PUBLISHED
        self.version.published_at = timezone.now()
        self.version.save()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                second = self._new_version(2, status="archived")
                ArticleVersion.objects.filter(pk=second.pk).update(
                    status=ArticleVersion.Status.PUBLISHED,
                    published_at=timezone.now(),
                )

    def test_published_and_pending_can_coexist(self):
        self.version.status = ArticleVersion.Status.PUBLISHED
        self.version.published_at = timezone.now()
        self.version.save()
        pending = self._new_version(2, status=ArticleVersion.Status.PENDING)
        self.assertEqual(self.article.versions.published().count(), 1)
        self.assertEqual(self.article.versions.pending().count(), 1)
        self.assertEqual(pending.status, ArticleVersion.Status.PENDING)

    def test_published_version_requires_date(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._new_version(2, status="published")

    def test_invalid_status_rejected_by_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._new_version(2, status="unknown")

    def test_version_number_must_be_positive(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._new_version(0)

    def test_status_choices(self):
        self.assertEqual(
            {choice for choice, _ in ArticleVersion.Status.choices},
            {"draft", "pending", "published", "rejected", "archived"},
        )

    def test_default_status_is_draft(self):
        self.assertEqual(self.version.status, ArticleVersion.Status.DRAFT)

    def test_versions_are_ordered_by_number(self):
        second = self._new_version(2)
        numbers = list(self.article.versions.values_list("version_number", flat=True))
        self.assertEqual(numbers, [1, 2])
        self.assertEqual(second.article, self.article)


class FileAttachmentTests(TestCase):
    """Файлы пишутся во временный каталог внутри проекта, не в MEDIA_ROOT."""

    @classmethod
    def setUpClass(cls):
        from django.conf import settings

        cls._media_root = pathlib.Path(settings.BASE_DIR) / ".tmp" / "test-media" / "attachments"
        shutil.rmtree(cls._media_root, ignore_errors=True)
        cls._media_root.mkdir(parents=True, exist_ok=True)
        cls._media_override = override_settings(MEDIA_ROOT=str(cls._media_root))
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media_root, ignore_errors=True)

    def setUp(self):
        self.author = create_student()
        self.article, self.version = create_article(self.author)

    def test_multiple_files_per_version(self):
        from django.core.files.base import ContentFile

        for index in range(3):
            attachment = FileAttachment(
                version=self.version,
                uploaded_by=self.author,
                original_name=f"lecture-{index}.pdf",
                file=ContentFile(b"data", name=f"lecture-{index}.pdf"),
            )
            attachment.save()
        self.assertEqual(self.version.attachments.count(), 3)

    def test_metadata_is_populated_on_save(self):
        from django.core.files.base import ContentFile

        attachment = FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name="",
            file=ContentFile(b"%PDF-1.4 test", name="conspekt.pdf"),
        )
        self.assertEqual(attachment.original_name, "conspekt.pdf")
        self.assertEqual(attachment.mime_type, "application/pdf")
        self.assertGreater(attachment.size_bytes, 0)

    def test_attachments_deleted_with_version(self):
        from django.core.files.base import ContentFile

        FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name="file.pdf",
            file=ContentFile(b"data", name="file.pdf"),
        )
        version_id = self.version.pk
        self.version.delete()
        self.assertFalse(FileAttachment.objects.filter(version_id=version_id).exists())


class CommentTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.article, _ = create_article(self.author)

    def test_default_status_is_pending(self):
        comment = Comment.objects.create(
            article=self.article, author=self.author, content="Первый комментарий"
        )
        self.assertEqual(comment.status, Comment.Status.PENDING)
        self.assertEqual(self.article.comments.published().count(), 0)

    def test_reply_to_comment(self):
        parent = Comment.objects.create(
            article=self.article, author=self.author, content="Вопрос"
        )
        reply = Comment.objects.create(
            article=self.article,
            author=self.author,
            parent=parent,
            content="Ответ",
        )
        self.assertEqual(parent.replies.count(), 1)
        self.assertEqual(reply.parent, parent)

    def test_self_parent_is_forbidden(self):
        comment = Comment.objects.create(
            article=self.article, author=self.author, content="Текст"
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Comment.objects.filter(pk=comment.pk).update(parent=comment)

    def test_reply_to_comment_from_other_article_is_invalid(self):
        other_article, _ = create_article(self.author, title="Другая статья")
        parent = Comment.objects.create(
            article=other_article, author=self.author, content="Вопрос"
        )
        comment = Comment(
            article=self.article, author=self.author, parent=parent, content="Ответ"
        )
        with self.assertRaises(ValidationError):
            comment.full_clean()

    def test_invalid_status_rejected_by_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Comment.objects.create(
                    article=self.article,
                    author=self.author,
                    content="Текст",
                    status="unknown",
                )

    def test_comments_deleted_with_article(self):
        Comment.objects.create(article=self.article, author=self.author, content="Текст")
        article_id = self.article.pk
        self.article.delete()
        self.assertFalse(Comment.objects.filter(article_id=article_id).exists())

    def test_author_of_comment_is_protected(self):
        from django.db.models.deletion import ProtectedError

        Comment.objects.create(article=self.article, author=self.author, content="Текст")
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.author.delete()
