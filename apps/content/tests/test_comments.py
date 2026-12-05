"""Тесты сервисного создания комментариев и ответов."""

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.content.models import Comment
from apps.content.services import InvalidCommentParent, create_comment
from apps.testing import create_article, create_student


class CreateCommentTests(TestCase):
    def setUp(self):
        self.author = create_student("author@g.nsu.ru")
        self.reader = create_student("reader@g.nsu.ru")
        self.article, _ = create_article(self.author)
        self.other_article, _ = create_article(self.author, title="Другая статья")

    def test_creates_comment_pending_by_default(self):
        comment = create_comment(self.article, author=self.reader, content="  Текст  ")
        self.assertEqual(comment.status, Comment.Status.PENDING)
        self.assertEqual(comment.content, "Текст")
        self.assertEqual(
            self.article.comments.filter(status=Comment.Status.PENDING).count(), 1
        )

    def test_empty_content_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_comment(self.article, author=self.reader, content="   ")

    def test_reply_to_published_comment(self):
        parent = create_comment(
            self.article,
            author=self.author,
            content="Вопрос",
            status=Comment.Status.PUBLISHED,
        )
        reply = create_comment(
            self.article, author=self.reader, content="Ответ", parent=parent
        )
        self.assertEqual(reply.parent, parent)
        self.assertEqual(parent.replies.count(), 1)

    def test_reply_to_comment_of_another_article_is_rejected(self):
        parent = create_comment(
            self.other_article,
            author=self.author,
            content="Вопрос",
            status=Comment.Status.PUBLISHED,
        )
        with self.assertRaises(InvalidCommentParent):
            create_comment(
                self.article, author=self.reader, content="Ответ", parent=parent
            )
        self.assertEqual(self.article.comments.count(), 0)

    def test_reply_to_unpublished_comment_is_rejected(self):
        parent = create_comment(self.article, author=self.author, content="Черновик")
        self.assertEqual(parent.status, Comment.Status.PENDING)
        with self.assertRaises(InvalidCommentParent):
            create_comment(
                self.article, author=self.reader, content="Ответ", parent=parent
            )

    def test_invalid_status_is_rejected_by_full_clean(self):
        with self.assertRaises(ValidationError):
            create_comment(
                self.article,
                author=self.reader,
                content="Текст",
                status="unknown",
            )

    def test_model_clean_rejects_cross_article_parent(self):
        """Проверка модели остаётся вторым рубежом (например, в админке)."""
        parent = Comment.objects.create(
            article=self.other_article, author=self.author, content="Вопрос"
        )
        comment = Comment(
            article=self.article, author=self.reader, parent=parent, content="Ответ"
        )
        with self.assertRaises(ValidationError):
            comment.full_clean()

    def test_direct_save_still_bypasses_clean(self):
        """Документируем ограничение ORM: без сервиса проверка не выполняется."""
        parent = Comment.objects.create(
            article=self.other_article, author=self.author, content="Вопрос"
        )
        # Прямое создание не вызывает clean() — поэтому в прикладном слое
        # используется сервис create_comment().
        comment = Comment.objects.create(
            article=self.article, author=self.reader, parent=parent, content="Ответ"
        )
        self.assertEqual(comment.parent_id, parent.pk)
