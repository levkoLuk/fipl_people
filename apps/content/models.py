"""Модели учебных материалов и комментариев.

Состав:
    * :class:`Article` — самостоятельный учебный материал;
    * :class:`ArticleVersion` — редакция статьи (история изменений);
    * :class:`FileAttachment` — файл, прикреплённый к редакции;
    * :class:`Comment` — комментарий к статье.

Ключевой инвариант версионирования: у статьи может быть не более одной
редакции в статусе ``published`` (частичный уникальный индекс
``uniq_published_version_per_article``) и не более одной редакции в статусе
``pending`` (``uniq_pending_version_per_article``). Частичные уникальные
индексы поддерживаются PostgreSQL и SQLite.
"""

import json
import mimetypes
import pathlib
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import get_valid_filename

from apps.content.validators import validate_attachment_size


class ArticleQuerySet(models.QuerySet):
    """Набор запросов для статей."""

    def visible(self) -> "ArticleQuerySet":
        """Статьи, не помеченные как удалённые."""
        return self.filter(deleted_at__isnull=True)

    def deleted(self) -> "ArticleQuerySet":
        """Статьи в корзине (мягкое удаление)."""
        return self.filter(deleted_at__isnull=False)

    def with_author(self) -> "ArticleQuerySet":
        return self.select_related("author", "author__profile")


class Article(models.Model):
    """Учебный материал как сущность, независимая от числа редакций.

    Физическое удаление не предусмотрено: используется мягкое удаление
    через ``deleted_at``, чтобы сохранить историю редакций и комментариев.
    """

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="articles",
        verbose_name="автор",
        help_text="Удаление пользователя не удаляет его материалы.",
    )
    created_at = models.DateTimeField("создана", auto_now_add=True)
    updated_at = models.DateTimeField("обновлена", auto_now=True)
    deleted_at = models.DateTimeField(
        "удалена",
        null=True,
        blank=True,
        help_text="Мягкое удаление: запись остаётся в БД.",
    )

    objects = ArticleQuerySet.as_manager()

    class Meta:
        verbose_name = "статья"
        verbose_name_plural = "статьи"
        ordering = ("-created_at",)
        indexes = [
            models.Index(
                fields=["author", "deleted_at"],
                name="article_author_deleted_idx",
            ),
            models.Index(fields=["-created_at"], name="article_created_idx"),
        ]

    def __str__(self) -> str:
        version = self.published_version or self.latest_version
        return version.title if version else f"Статья №{self.pk}"

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    @property
    def published_version(self) -> "ArticleVersion | None":
        """Действующая опубликованная редакция (единственная)."""
        return self.versions.filter(status=ArticleVersion.Status.PUBLISHED).first()

    @property
    def latest_version(self) -> "ArticleVersion | None":
        """Редакция с наибольшим номером."""
        return self.versions.order_by("-version_number").first()

    @property
    def pending_version(self) -> "ArticleVersion | None":
        """Редакция, ожидающая проверки модератором."""
        return self.versions.filter(status=ArticleVersion.Status.PENDING).first()

    def soft_delete(self) -> None:
        """Помечает статью удалённой, не удаляя связанные записи."""
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at", "updated_at"])

    def restore(self) -> None:
        """Снимает отметку об удалении."""
        self.deleted_at = None
        self.save(update_fields=["deleted_at", "updated_at"])


class ArticleVersionQuerySet(models.QuerySet):
    """Набор запросов для редакций статей."""

    def published(self) -> "ArticleVersionQuerySet":
        return self.filter(status=ArticleVersion.Status.PUBLISHED)

    def public(self) -> "ArticleVersionQuerySet":
        """Редакции, доступные посетителям по всем публичным маршрутам."""
        return self.published().filter(
            article__deleted_at__isnull=True,
            semester_discipline__semester__is_active=True,
            semester_discipline__discipline__is_active=True,
        )

    def pending(self) -> "ArticleVersionQuerySet":
        return self.filter(status=ArticleVersion.Status.PENDING)

    def for_catalog(self) -> "ArticleVersionQuerySet":
        """Опубликованные редакции с подгруженными связями каталога."""
        return self.published().select_related(
            "article",
            "article__author",
            "semester_discipline",
            "semester_discipline__semester",
            "semester_discipline__discipline",
            "material_type",
        )


class ArticleVersion(models.Model):
    """Редакция статьи.

    Каждая редакция хранится отдельно; цепочка номеров версий не прерывается.
    Статусы:

    ``draft``        — черновик, доступен только автору;
    ``pending``      — отправлена на проверку модератору;
    ``published``    — действующая редакция, видна посетителям;
    ``rejected``     — отклонена модератором;
    ``archived``     — ранее опубликованная редакция, заменённая новой.

    Одновременно у статьи может быть одна ``published`` и одна ``pending``
    редакция: частичные уникальные индексы ограничивают каждую из них.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        PENDING = "pending", "Ожидает проверки"
        PUBLISHED = "published", "Опубликована"
        REJECTED = "rejected", "Отклонена"
        ARCHIVED = "archived", "Архивная редакция"

    article = models.ForeignKey(
        "content.Article",
        on_delete=models.CASCADE,
        related_name="versions",
        verbose_name="статья",
    )
    version_number = models.PositiveIntegerField(
        "номер редакции",
        help_text="Начинается с 1 и не повторяется в рамках статьи.",
    )
    semester_discipline = models.ForeignKey(
        "catalog.SemesterDiscipline",
        on_delete=models.PROTECT,
        related_name="versions",
        verbose_name="семестр и дисциплина",
        help_text="Удаление элемента каталога блокируется, пока на него есть ссылки.",
    )
    material_type = models.ForeignKey(
        "catalog.MaterialType",
        on_delete=models.PROTECT,
        related_name="versions",
        verbose_name="тип материала",
    )
    title = models.CharField("название", max_length=300)
    lesson_number = models.PositiveIntegerField(
        "номер занятия",
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Необязательно. Определяет порядок лекций и семинаров в каталоге.",
    )
    content = models.TextField("содержание", blank=True)
    status = models.CharField(
        "статус",
        max_length=16,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_versions",
        verbose_name="автор редакции",
    )
    created_at = models.DateTimeField("создана", auto_now_add=True)
    submitted_at = models.DateTimeField("отправлена на проверку", null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_versions",
        verbose_name="проверил",
    )
    reviewed_at = models.DateTimeField("проверена", null=True, blank=True)
    review_comment = models.TextField(
        "комментарий модератора",
        blank=True,
        help_text="Причина отклонения или возврата на исправление.",
    )
    published_at = models.DateTimeField("опубликована", null=True, blank=True)

    objects = ArticleVersionQuerySet.as_manager()

    class Meta:
        verbose_name = "редакция статьи"
        verbose_name_plural = "редакции статей"
        ordering = ("article_id", "version_number")
        constraints = [
            models.UniqueConstraint(
                fields=["article", "version_number"],
                name="uniq_article_version_number",
            ),
            # Не более одной опубликованной редакции у статьи: частичный
            # уникальный индекс (PostgreSQL, SQLite).
            models.UniqueConstraint(
                fields=["article"],
                condition=models.Q(status="published"),
                name="uniq_published_version_per_article",
            ),
            # Не более одной редакции на проверке: автор не может отправить
            # вторую версию, пока модератор не рассмотрел первую.
            models.UniqueConstraint(
                fields=["article"],
                condition=models.Q(status="pending"),
                name="uniq_pending_version_per_article",
            ),
            models.CheckConstraint(
                condition=models.Q(version_number__gte=1),
                name="article_version_number_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(lesson_number__gte=1) | models.Q(lesson_number__isnull=True),
                name="article_version_lesson_number_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "draft",
                        "pending",
                        "published",
                        "rejected",
                        "archived",
                    ]
                ),
                name="article_version_status_valid",
            ),
            # Опубликованная редакция обязана иметь дату публикации.
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="published") | models.Q(published_at__isnull=False)
                ),
                name="article_version_published_needs_date",
            ),
        ]
        indexes = [
            models.Index(
                fields=["article", "status"], name="artver_article_status_idx"
            ),
            models.Index(
                fields=["status", "-created_at"], name="artver_status_created_idx"
            ),
            models.Index(
                fields=["semester_discipline", "status"],
                name="artver_semdisc_status_idx",
            ),
            models.Index(
                fields=["material_type", "status"], name="artver_mtype_status_idx"
            ),
            models.Index(fields=["-published_at"], name="artver_published_at_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.title} (v{self.version_number}, {self.get_status_display()})"

    @property
    def is_public(self) -> bool:
        """Видна ли редакция посетителям без входа."""
        return self.status == self.Status.PUBLISHED

    def ensure_published_date(self) -> None:
        """Проставляет дату публикации, если она отсутствует."""
        if self.status == self.Status.PUBLISHED and self.published_at is None:
            self.published_at = timezone.now()


def material_upload_path(instance: "FileAttachment", filename: str) -> str:
    """Каталог файла: media/materials/<version_id>/<uuid>_<имя>."""
    safe_name = get_valid_filename(pathlib.Path(filename).name)
    return f"materials/{instance.version_id}/{uuid.uuid4().hex}_{safe_name}"


class FileAttachment(models.Model):
    """Файл, прикреплённый к редакции статьи.

    Содержимое файла хранится в файловом хранилище (``MEDIA_ROOT`` или
    объектное хранилище); в БД остаются метаданные и путь.
    """

    version = models.ForeignKey(
        "content.ArticleVersion",
        on_delete=models.CASCADE,
        related_name="attachments",
        verbose_name="редакция",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_attachments",
        verbose_name="загрузил",
    )
    original_name = models.CharField("исходное имя файла", max_length=255)
    file = models.FileField(
        "файл",
        upload_to=material_upload_path,
        max_length=500,
        validators=[validate_attachment_size],
        help_text=(
            "Файл хранится вне БД; размер ограничен настройкой "
            "MAX_ATTACHMENT_SIZE_BYTES."
        ),
    )
    mime_type = models.CharField("MIME-тип", max_length=255, blank=True)
    size_bytes = models.PositiveBigIntegerField("размер, байт", default=0)
    created_at = models.DateTimeField("загружен", auto_now_add=True)

    class Meta:
        verbose_name = "вложенный файл"
        verbose_name_plural = "вложенные файлы"
        ordering = ("version_id", "created_at")
        indexes = [
            models.Index(
                fields=["version", "created_at"], name="attach_version_created_idx"
            ),
            models.Index(fields=["uploaded_by"], name="attach_uploaded_by_idx"),
        ]

    def __str__(self) -> str:
        return self.original_name

    def populate_metadata(self) -> None:
        """Заполняет имя, MIME-тип и размер по фактическому файлу."""
        if not self.file:
            return
        if not self.original_name:
            self.original_name = pathlib.Path(self.file.name).name[:255]
        guessed, _ = mimetypes.guess_type(self.original_name)
        if guessed and not self.mime_type:
            self.mime_type = guessed[:255]
        if not self.size_bytes:
            try:
                self.size_bytes = self.file.size
            except (OSError, ValueError):  # файл ещё не сохранён в хранилище
                self.size_bytes = 0

    def save(self, *args, **kwargs):
        self.populate_metadata()
        return super().save(*args, **kwargs)


class CommentQuerySet(models.QuerySet):
    """Набор запросов для комментариев."""

    def published(self) -> "CommentQuerySet":
        return self.filter(status=Comment.Status.PUBLISHED)

    def for_article(self, article) -> "CommentQuerySet":
        return self.select_related("author", "author__profile").filter(article=article)


class Comment(models.Model):
    """Комментарий к статье.

    Новые комментарии создаются в статусе ``pending`` и становятся видны
    только после проверки модератором. Ответы на комментарии реализованы
    через самоссылающийся внешний ключ ``parent``.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает проверки"
        PUBLISHED = "published", "Опубликован"
        REJECTED = "rejected", "Отклонён"
        HIDDEN = "hidden", "Скрыт"

    article = models.ForeignKey(
        "content.Article",
        on_delete=models.CASCADE,
        related_name="comments",
        verbose_name="статья",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="comments",
        verbose_name="автор",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="replies",
        verbose_name="ответ на комментарий",
    )
    content = models.TextField("текст")
    status = models.CharField(
        "статус",
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField("создан", auto_now_add=True)
    updated_at = models.DateTimeField("изменён", auto_now=True)

    objects = CommentQuerySet.as_manager()

    class Meta:
        verbose_name = "комментарий"
        verbose_name_plural = "комментарии"
        ordering = ("created_at",)
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(parent=models.F("id")),
                name="comment_no_self_parent",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["pending", "published", "rejected", "hidden"]
                ),
                name="comment_status_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["article", "status", "created_at"],
                name="comment_article_status_idx",
            ),
            models.Index(fields=["parent"], name="comment_parent_idx"),
            models.Index(
                fields=["status", "-created_at"], name="comment_status_created_idx"
            ),
            models.Index(fields=["author", "status"], name="comment_author_status_idx"),
        ]

    def __str__(self) -> str:
        return f"Комментарий №{self.pk} к статье №{self.article_id}"

    def clean(self) -> None:
        super().clean()
        if self.parent_id and self.parent_id == self.pk:
            raise ValidationError(
                {"parent": "Комментарий не может быть ответом сам себе."}
            )
        if self.parent_id and self.article_id:
            # Межстрочную согласованность статьи нельзя выразить
            # CHECK-ограничением, поэтому проверка выполняется на уровне модели.
            parent_article_id = (
                Comment.objects.filter(pk=self.parent_id)
                .values_list("article_id", flat=True)
                .first()
            )
            if parent_article_id is not None and parent_article_id != self.article_id:
                raise ValidationError(
                    {"parent": "Ответ должен относиться к той же статье."}
                )

    @property
    def is_public(self) -> bool:
        return self.status == self.Status.PUBLISHED


class Vector1536Field(models.Field):
    """Поле вектора фиксированной размерности для pgvector.

    На PostgreSQL колонка имеет тип ``vector(1536)`` и участвует в HNSW-индексе.
    На SQLite (демо и локальные тесты) поле хранится как JSON-текст: поиск по
    векторам там не выполняется, ветка RAG отключена.
    """

    description = "вектор признаков (pgvector vector(1536))"
    dimensions = 1536

    def db_type(self, connection):
        if connection.vendor == "postgresql":
            return "vector(1536)"
        return "text"

    def get_internal_type(self) -> str:
        return "TextField"

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        if isinstance(value, (list, tuple)):
            return [float(item) for item in value]
        return self.to_python(value)

    def to_python(self, value):
        if value is None or isinstance(value, (list, tuple)):
            return value
        text = str(value).strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = [part for part in text.strip("[]").split(",") if part.strip()]
        return [float(item) for item in parsed]

    def get_prep_value(self, value):
        if value is None:
            return None
        if isinstance(value, str):
            return value
        return json.dumps(
            [float(item) for item in value], separators=(",", ":")
        )

    def get_placeholder(self, value, compiler, connection):
        # На PostgreSQL текстовый параметр приводится к типу vector явно,
        # иначе сервер может отклонить вставку «text в vector».
        if connection.vendor == "postgresql":
            return "%s::vector"
        return "%s"

    def value_to_string(self, obj) -> str:
        return self.get_prep_value(self.value_from_object(obj))


class ContentChunk(models.Model):
    """Фрагмент опубликованной редакции с эмбеддингом.

    Чанки создаются только для публичных редакций. Запросы поиска обязаны
    присоединять ``ArticleVersion.public()``: строки архивных, отклонённых и
    удалённых редакций не должны попадать в выдачу, даже если они остались в
    таблице до очистки.
    """

    class SourceKind(models.TextChoices):
        ARTICLE = "article", "Текст статьи"
        ATTACHMENT_TEXT = "attachment_text", "Текст файла"
        PDF_PAGE = "pdf_page", "Страница PDF"
        IMAGE = "image", "Изображение"

    version = models.ForeignKey(
        "content.ArticleVersion",
        on_delete=models.CASCADE,
        related_name="rag_chunks",
        verbose_name="редакция",
    )
    attachment = models.ForeignKey(
        "content.FileAttachment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="rag_chunks",
        verbose_name="вложение",
    )
    source_kind = models.CharField(
        "источник",
        max_length=32,
        choices=SourceKind.choices,
    )
    chunk_index = models.PositiveIntegerField("порядковый номер фрагмента", default=0)
    page_number = models.PositiveIntegerField("страница", null=True, blank=True)
    text = models.TextField("текст для сниппета", blank=True)
    embedding = Vector1536Field("вектор")
    embedding_model = models.CharField("модель эмбеддинга", max_length=100)
    dimensions = models.PositiveIntegerField("размерность", default=1536)
    content_hash = models.CharField("хеш содержимого", max_length=64)
    created_at = models.DateTimeField("создан", auto_now_add=True)

    class Meta:
        verbose_name = "фрагмент материала"
        verbose_name_plural = "фрагменты материалов"
        ordering = ("version_id", "source_kind", "attachment_id", "page_number", "chunk_index")
        constraints = [
            models.UniqueConstraint(
                fields=(
                    "version",
                    "source_kind",
                    "attachment",
                    "page_number",
                    "chunk_index",
                ),
                name="uniq_chunk_version_source",
            ),
        ]
        indexes = [
            models.Index(
                fields=["version", "source_kind"],
                name="chunk_version_source_idx",
            ),
            models.Index(fields=["content_hash"], name="chunk_content_hash_idx"),
        ]

    def __str__(self) -> str:
        return f"Фрагмент {self.source_kind} редакции №{self.version_id}"


class VersionIndexState(models.Model):
    """Состояние индексации одной редакции.

    Используется ограниченной синхронной индексацией при публикации и командой
    ``index_materials`` для дозаполнения и повторных попыток.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает индексации"
        INDEXING = "indexing", "Индексируется"
        PARTIAL = "partial", "Индексация не завершена"
        INDEXED = "indexed", "Проиндексирована"
        FAILED = "failed", "Ошибка индексации"
        SKIPPED = "skipped", "Пропущена"

    version = models.OneToOneField(
        "content.ArticleVersion",
        on_delete=models.CASCADE,
        related_name="index_state",
        verbose_name="редакция",
    )
    status = models.CharField(
        "статус",
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    error = models.TextField("ошибка", blank=True)
    attempts = models.PositiveIntegerField("попыток", default=0)
    chunks_total = models.PositiveIntegerField("всего фрагментов", default=0)
    chunks_done = models.PositiveIntegerField("обработано фрагментов", default=0)
    indexed_at = models.DateTimeField("проиндексирована", null=True, blank=True)
    updated_at = models.DateTimeField("обновлена", auto_now=True)

    class Meta:
        verbose_name = "состояние индексации"
        verbose_name_plural = "состояния индексации"
        ordering = ("-updated_at",)

    def __str__(self) -> str:
        return f"Индексация редакции №{self.version_id}: {self.get_status_display()}"
