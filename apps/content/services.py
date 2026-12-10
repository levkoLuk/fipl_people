"""Сервисные операции над материалами и комментариями.

Модуль намеренно узкий: он обеспечивает инварианты базы данных, которые
нельзя выразить только ограничениями (переходы статусов, архивирование
предыдущей опубликованной редакции, запись истории модерации и уведомлений).
Эти операции используют личный кабинет автора и панель модерации.

Все операции, меняющие статус редакции, выполняются в транзакции и начинаются
с блокировки **родительской статьи** (``SELECT ... FOR UPDATE``). Это
сериализует конкурентные действия модераторов и автора по одной статье:
блокировка отдельной редакции не защищала бы от гонки двух публикаций разных
редакций одной статьи.
"""

from contextlib import contextmanager
from pathlib import Path

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.urls import reverse
from django.utils import timezone

from apps.content.models import Article, ArticleVersion, Comment, FileAttachment
from apps.moderation.models import ModerationEvent
from apps.notifications.models import AuditLog, Notification
from apps.notifications.services import record_audit
from config.media import delete_media, store_upload

logger = logging.getLogger(__name__)


class InvalidStatusTransition(Exception):
    """Недопустимый переход статуса редакции или комментария."""


class InvalidCommentParent(Exception):
    """Родительский комментарий не может быть использован для ответа."""


# ---------------------------------------------------------------------------
# Блокировки
# ---------------------------------------------------------------------------


def _lock_article(article_id: int) -> Article:
    """Блокирует строку статьи на время текущей транзакции."""
    return Article.objects.select_for_update().get(pk=article_id)


@transaction.atomic
def _lock_article_and_version(version: ArticleVersion) -> tuple[Article, ArticleVersion]:
    """Блокирует статью, затем повторно читает актуальную редакцию.

    Порядок блокировок всегда один и тот же (статья → редакция), что исключает
    взаимные блокировки между операциями модерации.
    """
    article = _lock_article(version.article_id)
    locked_version = ArticleVersion.objects.select_for_update().get(
        pk=version.pk, article_id=article.pk
    )
    return article, locked_version


# ---------------------------------------------------------------------------
# Создание редакций
# ---------------------------------------------------------------------------


@transaction.atomic
def next_version_number(article: Article) -> int:
    """Возвращает следующий номер редакции статьи.

    Строка статьи блокируется (``SELECT ... FOR UPDATE``) на время
    транзакции, чтобы параллельные запросы не получили одинаковый номер.
    """
    _lock_article(article.pk)
    last = article.versions.aggregate(last=Max("version_number"))["last"]
    return (last or 0) + 1


@transaction.atomic
def create_draft_version(
    article: Article,
    *,
    created_by,
    semester_discipline,
    material_type,
    title: str,
    content: str = "",
    lesson_number: int | None = None,
) -> ArticleVersion:
    """Создаёт новую редакцию статьи в статусе ``draft``."""
    return ArticleVersion.objects.create(
        article=article,
        version_number=next_version_number(article),
        semester_discipline=semester_discipline,
        material_type=material_type,
        title=title,
        lesson_number=lesson_number,
        content=content,
        status=ArticleVersion.Status.DRAFT,
        created_by=created_by,
    )


@contextmanager
def atomic_attachment_uploads():
    """Откатывает загрузку файлов вместе с изменениями в БД при ошибке."""
    stored = []
    try:
        with transaction.atomic():
            yield stored
    except Exception:
        for storage, name in stored:
            delete_media(storage, name)
        raise


def save_attachments(version, author, uploads, stored):
    for upload in uploads:
        attachment = FileAttachment(
            version=version, uploaded_by=author, original_name=upload.name, size_bytes=upload.size,
        )
        store_upload(attachment.file, upload, stored)
        attachment.save()


def submit_uploaded_materials(
    author,
    semester_discipline,
    material_type,
    uploads,
    *,
    lesson_number=None,
    content="",
    publish_now=False,
):
    """Отправляет каждый загруженный файл отдельным материалом на проверку.

    Если ``publish_now`` включён, материал публикуется сразу после отправки.
    """
    with atomic_attachment_uploads() as stored:
        for upload in uploads:
            article = Article.objects.create(author=author)
            version = create_draft_version(
                article,
                created_by=author,
                semester_discipline=semester_discipline,
                material_type=material_type,
                title=Path(upload.name).stem.strip() or upload.name,
                lesson_number=lesson_number,
                content=content,
            )
            save_attachments(version, author, (upload,), stored)
            submit_for_review(version)
            if publish_now:
                publish_version(version, moderator=author, reason="Публикация при загрузке")


# ---------------------------------------------------------------------------
# Переходы статусов
# ---------------------------------------------------------------------------


@transaction.atomic
def submit_for_review(version: ArticleVersion) -> ArticleVersion:
    """Отправляет черновик или доработанную редакцию на проверку.

    Ранее опубликованная редакция остаётся действующей: посетители видят её
    до одобрения новой. Одновременно на проверке может находиться только одна
    редакция статьи — это проверяется здесь и гарантируется частичным
    уникальным индексом ``uniq_pending_version_per_article``.
    """
    article, locked = _lock_article_and_version(version)
    if article.is_deleted:
        raise InvalidStatusTransition("Удалённый материал нельзя отправить на проверку.")
    if locked.status not in (
        ArticleVersion.Status.DRAFT,
        ArticleVersion.Status.REJECTED,
    ):
        raise InvalidStatusTransition(
            f"Отправить на проверку можно только черновик или отклонённую "
            f"редакцию, текущий статус — {locked.status}."
        )
    if article.versions.filter(status=ArticleVersion.Status.PENDING).exists():
        raise InvalidStatusTransition(
            "У статьи уже есть редакция на проверке: дождитесь решения модератора."
        )
    locked.status = ArticleVersion.Status.PENDING
    locked.submitted_at = timezone.now()
    locked.save(update_fields=["status", "submitted_at"])
    return locked


def _register_rag_callbacks(version: ArticleVersion, archived_ids: list[int]) -> None:
    """Планирует индексацию после коммита; сеть не вызывается в транзакции.

    Обработчики ловят все исключения: сбой RAG не должен ломать публикацию.
    """
    from apps.content import rag

    if not rag.rag_available():
        return

    version_id = version.pk
    archived = list(archived_ids)

    def index_published() -> None:
        try:
            if not rag.rag_available():
                return
            fresh = ArticleVersion.objects.filter(pk=version_id).first()
            if fresh is None:
                return
            rag.index_version(
                fresh,
                budget_seconds=int(getattr(settings, "RAG_PUBLISH_BUDGET_SECONDS", 45)),
                max_pages=int(getattr(settings, "RAG_PUBLISH_MAX_PAGES", 20)),
                max_file_bytes=int(
                    getattr(settings, "RAG_PUBLISH_MAX_FILE_BYTES", 50 * 1024 * 1024)
                ),
            )
        except Exception:  # pragma: no cover - защита от любых сбоев публикации
            logger.warning(
                "RAG: индексация при публикации не удалась (version=%s)", version_id
            )

    def prune_archived() -> None:
        try:
            rag.delete_version_chunks(archived)
        except Exception:  # pragma: no cover - защита от любых сбоев публикации
            logger.warning("RAG: не удалось удалить фрагменты архивных редакций")

    transaction.on_commit(index_published)
    if archived:
        transaction.on_commit(prune_archived)


@transaction.atomic
def publish_version(
    version: ArticleVersion,
    *,
    moderator,
    reason: str = "",
) -> ArticleVersion:
    """Публикует редакцию, переводя предыдущую опубликованную в архив.

    Гарантии:

    1. операция целиком выполняется в транзакции;
    2. сначала блокируется **родительская статья**, затем редакция читается
       повторно — статус проверяется уже под блокировкой, поэтому две
       параллельные публикации одной статьи не могут обе пройти проверку;
    3. предыдущая опубликованная редакция архивируется **до** публикации
       новой, иначе частичный уникальный индекс
       ``uniq_published_version_per_article`` не дал бы сохранить вторую
       запись со статусом ``published``;
    4. дата публикации проставляется сервером;
    5. событие модерации, уведомление автора и запись журнала создаются в той
       же транзакции — при ошибке откатывается всё;
    6. строки редакций не удаляются, история сохраняется.
    """
    if not getattr(moderator, "pk", None):
        raise InvalidStatusTransition("Публикация требует указания модератора.")

    article, version = _lock_article_and_version(version)
    if article.is_deleted:
        raise InvalidStatusTransition("Удалённый материал нельзя опубликовать.")

    if version.status != ArticleVersion.Status.PENDING:
        raise InvalidStatusTransition(
            f"Опубликовать можно только редакцию на проверке, текущий статус — "
            f"{version.status}."
        )

    now = timezone.now()

    # 3. Архивируем действующую редакцию до публикации новой.
    archived_ids = list(
        ArticleVersion.objects.filter(
            article_id=article.pk,
            status=ArticleVersion.Status.PUBLISHED,
        )
        .exclude(pk=version.pk)
        .values_list("pk", flat=True)
    )
    archived_count = (
        ArticleVersion.objects.filter(pk__in=archived_ids).update(
            status=ArticleVersion.Status.ARCHIVED
        )
        if archived_ids
        else 0
    )
    if archived_count > 1:  # pragma: no cover - защита от рассогласования данных
        raise InvalidStatusTransition(
            "У статьи обнаружено несколько опубликованных редакций."
        )

    version.status = ArticleVersion.Status.PUBLISHED
    version.published_at = now
    version.reviewed_by = moderator
    version.reviewed_at = now
    if reason:
        version.review_comment = reason
    version.save(
        update_fields=[
            "status",
            "published_at",
            "reviewed_by",
            "reviewed_at",
            "review_comment",
        ]
    )
    Article.objects.filter(pk=article.pk).update(updated_at=now)

    ModerationEvent.objects.create(
        moderator=moderator,
        article_version=version,
        action=ModerationEvent.Action.APPROVE,
        reason=reason,
    )
    Notification.objects.create(
        user=version.created_by,
        type=Notification.Type.ARTICLE_PUBLISHED,
        title="Материал опубликован",
        message=f"Редакция «{version.title}» прошла проверку и опубликована.",
        link=reverse("content:detail", args=[version.article_id]),
    )
    record_audit(
        actor=moderator,
        action=AuditLog.Action.MODERATION_ACTION,
        obj=version,
        details={"action": "publish", "article_id": version.article_id},
    )
    _register_rag_callbacks(version, archived_ids)
    return version


@transaction.atomic
def reject_version(
    version: ArticleVersion,
    *,
    moderator,
    reason: str,
) -> ArticleVersion:
    """Отклоняет редакцию, ожидающую проверки."""
    _, version = _lock_article_and_version(version)
    if version.status != ArticleVersion.Status.PENDING:
        raise InvalidStatusTransition(
            f"Отклонить можно только редакцию на проверке, текущий статус — "
            f"{version.status}."
        )
    if not reason:
        raise InvalidStatusTransition("Отклонение требует указания причины.")

    now = timezone.now()
    version.status = ArticleVersion.Status.REJECTED
    version.reviewed_by = moderator
    version.reviewed_at = now
    version.review_comment = reason
    version.save(
        update_fields=["status", "reviewed_by", "reviewed_at", "review_comment"]
    )

    ModerationEvent.objects.create(
        moderator=moderator,
        article_version=version,
        action=ModerationEvent.Action.REJECT,
        reason=reason,
    )
    Notification.objects.create(
        user=version.created_by,
        type=Notification.Type.ARTICLE_REJECTED,
        title="Материал отклонён",
        message=f"Редакция «{version.title}» отклонена. Причина: {reason}",
        link=reverse("content:revision", args=[version.article_id, version.pk]),
    )
    record_audit(
        actor=moderator,
        action=AuditLog.Action.MODERATION_ACTION,
        obj=version,
        details={"action": "reject", "reason": reason},
    )
    return version


@transaction.atomic
def return_for_revision(
    version: ArticleVersion,
    *,
    moderator,
    reason: str,
) -> ArticleVersion:
    """Возвращает редакцию автору на исправление.

    Редакция переходит обратно в ``draft``: автор дорабатывает её и
    отправляет на проверку повторно.
    """
    _, version = _lock_article_and_version(version)
    if version.status != ArticleVersion.Status.PENDING:
        raise InvalidStatusTransition(
            f"Вернуть на исправление можно только редакцию на проверке, "
            f"текущий статус — {version.status}."
        )
    if not reason:
        raise InvalidStatusTransition("Возврат на исправление требует причины.")

    now = timezone.now()
    version.status = ArticleVersion.Status.DRAFT
    version.reviewed_by = moderator
    version.reviewed_at = now
    version.review_comment = reason
    version.save(
        update_fields=["status", "reviewed_by", "reviewed_at", "review_comment"]
    )

    ModerationEvent.objects.create(
        moderator=moderator,
        article_version=version,
        action=ModerationEvent.Action.RETURN_FOR_REVISION,
        reason=reason,
    )
    Notification.objects.create(
        user=version.created_by,
        type=Notification.Type.ARTICLE_RETURNED,
        title="Материал возвращён на исправление",
        message=f"Редакция «{version.title}» возвращена на доработку. Причина: {reason}",
        link=reverse("content:revision", args=[version.article_id, version.pk]),
    )
    record_audit(
        actor=moderator,
        action=AuditLog.Action.MODERATION_ACTION,
        obj=version,
        details={"action": "return_for_revision", "reason": reason},
    )
    return version


# ---------------------------------------------------------------------------
# Создание комментариев
# ---------------------------------------------------------------------------


@transaction.atomic
def create_comment(
    article: Article,
    *,
    author,
    content: str,
    parent: Comment | None = None,
    status: str | None = None,
) -> Comment:
    """Создаёт комментарий или ответ с проверкой инвариантов.

    Проверки не полагаются на ``Model.clean()``, который обычный ``save()``
    не вызывает:

    * текст не может быть пустым;
    * родительский комментарий должен относиться к той же статье;
    * отвечать можно только на опубликованный комментарий;
    * новый комментарий по умолчанию уходит на модерацию (``pending``).

    После проверок вызывается ``full_clean()`` — это дополнительно включает
    валидаторы полей модели.
    """
    text = (content or "").strip()
    if not text:
        raise ValidationError("Текст комментария не может быть пустым.")

    if parent is not None:
        if parent.pk is None:
            raise InvalidCommentParent("Родительский комментарий ещё не сохранён.")
        if parent.article_id != article.pk:
            raise InvalidCommentParent(
                "Ответ должен относиться к той же статье, что и комментарий-родитель."
            )
        if not parent.is_public:
            raise InvalidCommentParent(
                "Отвечать можно только на опубликованный комментарий."
            )

    comment = Comment(
        article=article,
        author=author,
        parent=parent,
        content=text,
        status=status or Comment.Status.PENDING,
    )
    comment.full_clean()
    comment.save()
    return comment


# ---------------------------------------------------------------------------
# Модерация комментариев
# ---------------------------------------------------------------------------


@transaction.atomic
def approve_comment(
    comment: Comment, *, moderator, reason: str = ""
) -> Comment:
    """Публикует комментарий после проверки."""
    comment = Comment.objects.select_for_update().get(pk=comment.pk)
    if comment.status not in (Comment.Status.PENDING, Comment.Status.HIDDEN):
        raise InvalidStatusTransition(
            f"Опубликовать можно только комментарий на проверке или скрытый, "
            f"текущий статус — {comment.status}."
        )
    comment.status = Comment.Status.PUBLISHED
    comment.save(update_fields=["status", "updated_at"])

    ModerationEvent.objects.create(
        moderator=moderator,
        comment=comment,
        action=ModerationEvent.Action.APPROVE,
        reason=reason,
    )
    Notification.objects.create(
        user=comment.author,
        type=Notification.Type.COMMENT_PUBLISHED,
        title="Комментарий опубликован",
        message="Ваш комментарий прошёл проверку.",
        link=reverse("content:detail", args=[comment.article_id], fragment=f"comment-{comment.pk}"),
    )
    record_audit(
        actor=moderator,
        action=AuditLog.Action.MODERATION_ACTION,
        obj=comment,
        details={"action": "approve"},
    )
    return comment


@transaction.atomic
def reject_comment(
    comment: Comment, *, moderator, reason: str
) -> Comment:
    """Отклоняет комментарий."""
    comment = Comment.objects.select_for_update().get(pk=comment.pk)
    if comment.status not in (Comment.Status.PENDING, Comment.Status.HIDDEN):
        raise InvalidStatusTransition(
            f"Отклонить можно только комментарий на проверке или скрытый, "
            f"текущий статус — {comment.status}."
        )
    if not reason:
        raise InvalidStatusTransition("Отклонение комментария требует причины.")
    comment.status = Comment.Status.REJECTED
    comment.save(update_fields=["status", "updated_at"])

    ModerationEvent.objects.create(
        moderator=moderator,
        comment=comment,
        action=ModerationEvent.Action.REJECT,
        reason=reason,
    )
    Notification.objects.create(
        user=comment.author,
        type=Notification.Type.COMMENT_REJECTED,
        title="Комментарий отклонён",
        message=f"Ваш комментарий отклонён. Причина: {reason}",
        link=reverse("content:detail", args=[comment.article_id], fragment="comments"),
    )
    record_audit(
        actor=moderator,
        action=AuditLog.Action.MODERATION_ACTION,
        obj=comment,
        details={"action": "reject", "reason": reason},
    )
    return comment


@transaction.atomic
def hide_comment(
    comment: Comment, *, moderator, reason: str = ""
) -> Comment:
    """Скрывает ранее опубликованный комментарий."""
    comment = Comment.objects.select_for_update().get(pk=comment.pk)
    if comment.status == Comment.Status.HIDDEN:
        raise InvalidStatusTransition("Комментарий уже скрыт.")
    comment.status = Comment.Status.HIDDEN
    comment.save(update_fields=["status", "updated_at"])

    ModerationEvent.objects.create(
        moderator=moderator,
        comment=comment,
        action=ModerationEvent.Action.HIDE,
        reason=reason,
    )
    record_audit(
        actor=moderator,
        action=AuditLog.Action.MODERATION_ACTION,
        obj=comment,
        details={"action": "hide", "reason": reason},
    )
    return comment
