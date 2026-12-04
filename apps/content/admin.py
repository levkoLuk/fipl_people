"""Настройка панели администратора для материалов и комментариев."""

from django.contrib import admin, messages
from django.db.models import Prefetch
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from apps.content.models import Article, ArticleVersion, Comment, FileAttachment
from apps.content.services import (
    InvalidStatusTransition,
    approve_comment,
    hide_comment,
    publish_version,
    reject_comment,
    reject_version,
    return_for_revision,
)
from apps.moderation.models import ModerationEvent


class PublishedStateFilter(admin.SimpleListFilter):
    """Фильтр статей по наличию действующей опубликованной редакции."""

    title = "публикация"
    parameter_name = "published_state"

    def lookups(self, request, model_admin):
        return (
            ("published", "Есть опубликованная редакция"),
            ("unpublished", "Нет опубликованной редакции"),
            ("pending", "Есть редакция на проверке"),
            ("deleted", "Помечены удалёнными"),
        )

    def queryset(self, request, queryset):
        value = self.value()
        if value == "published":
            return queryset.filter(versions__status=ArticleVersion.Status.PUBLISHED)
        if value == "unpublished":
            return queryset.exclude(versions__status=ArticleVersion.Status.PUBLISHED)
        if value == "pending":
            return queryset.filter(versions__status=ArticleVersion.Status.PENDING)
        if value == "deleted":
            return queryset.filter(deleted_at__isnull=False)
        return queryset


class ArticleVersionInline(admin.TabularInline):
    """История редакций прямо на странице статьи (только просмотр)."""

    model = ArticleVersion
    extra = 0
    can_delete = False
    show_change_link = True
    ordering = ("version_number",)
    fields = (
        "version_number",
        "status",
        "title",
        "semester_discipline",
        "material_type",
        "created_at",
        "submitted_at",
        "published_at",
    )
    readonly_fields = fields

    def has_add_permission(self, request, obj=None) -> bool:
        return False


class FileAttachmentInline(admin.TabularInline):
    """Файлы, прикреплённые к редакции."""

    model = FileAttachment
    extra = 0
    fields = ("original_name", "file", "mime_type", "size_bytes", "uploaded_by")
    readonly_fields = ("mime_type", "size_bytes")
    autocomplete_fields = ("uploaded_by",)


class ModerationHistoryInline(admin.TabularInline):
    """История модерации на странице редакции (только просмотр)."""

    model = ModerationEvent
    extra = 0
    can_delete = False
    fields = ("action", "moderator", "reason", "created_at")
    readonly_fields = fields
    verbose_name_plural = "история модерации"

    def has_add_permission(self, request, obj=None) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    """Статьи: мягкое удаление вместо физического."""

    list_display = (
        "id",
        "title_display",
        "author",
        "published_status",
        "versions_count",
        "created_at",
        "deleted_at",
    )
    list_filter = (PublishedStateFilter, "created_at")
    search_fields = (
        "versions__title",
        "versions__content",
        "author__email",
        "author__profile__display_name",
    )
    date_hierarchy = "created_at"
    list_select_related = ("author",)
    readonly_fields = ("created_at", "updated_at", "versions_overview")
    autocomplete_fields = ("author",)
    inlines = (ArticleVersionInline,)
    actions = ("soft_delete_selected", "restore_selected")
    fieldsets = (
        (None, {"fields": ("author", "created_at", "updated_at", "deleted_at")}),
        ("Редакции", {"fields": ("versions_overview",)}),
    )

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        versions = ArticleVersion.objects.order_by("-version_number")
        return (
            queryset.prefetch_related(
                Prefetch("versions", queryset=versions, to_attr="prefetched_versions")
            )
            .select_related("author")
            .distinct()
        )

    @admin.display(description="название", ordering="id")
    def title_display(self, obj: Article) -> str:
        version = self._published(obj) or self._latest(obj)
        return version.title if version else "—"

    @admin.display(description="действующая редакция")
    def published_status(self, obj: Article) -> str:
        version = self._published(obj)
        if version is None:
            return "не опубликована"
        return f"v{version.version_number} от {version.published_at:%d.%m.%Y}"

    @admin.display(description="редакций")
    def versions_count(self, obj: Article) -> int:
        return len(self._versions(obj))

    @admin.display(description="обзор редакций")
    def versions_overview(self, obj: Article) -> str:
        if not obj.pk:
            return "—"
        rows = [
            f"v{version.version_number} — {version.get_status_display()} — {version.title}"
            for version in self._versions(obj)
        ]
        if not rows:
            return "Редакций пока нет"
        return format_html_join("", "{}<br>", ((row,) for row in rows))

    def _versions(self, obj: Article):
        if hasattr(obj, "prefetched_versions"):
            return obj.prefetched_versions
        return list(obj.versions.all())

    def _published(self, obj: Article):
        for version in self._versions(obj):
            if version.status == ArticleVersion.Status.PUBLISHED:
                return version
        return None

    def _latest(self, obj: Article):
        versions = self._versions(obj)
        return versions[0] if versions else None

    def has_delete_permission(self, request, obj=None) -> bool:
        # Физическое удаление запрещено: история редакций должна сохраняться.
        return False

    @admin.action(description="Пометить как удалённые (мягкое удаление)")
    def soft_delete_selected(self, request, queryset) -> None:
        updated = 0
        for article in queryset:
            if not article.is_deleted:
                article.soft_delete()
                updated += 1
        self.message_user(
            request, f"Помечено удалёнными: {updated}.", level=messages.SUCCESS
        )

    @admin.action(description="Восстановить статьи")
    def restore_selected(self, request, queryset) -> None:
        updated = 0
        for article in queryset:
            if article.is_deleted:
                article.restore()
                updated += 1
        self.message_user(
            request, f"Восстановлено: {updated}.", level=messages.SUCCESS
        )


@admin.register(ArticleVersion)
class ArticleVersionAdmin(admin.ModelAdmin):
    """Просмотр и модерация редакций статей."""

    list_display = (
        "id",
        "article_link",
        "version_number",
        "title",
        "status",
        "semester_discipline",
        "material_type",
        "created_by",
        "submitted_at",
        "published_at",
    )
    list_filter = (
        "status",
        "semester_discipline__semester",
        "semester_discipline__discipline",
        "material_type",
        "created_at",
    )
    search_fields = (
        "title",
        "content",
        "article__author__email",
        "created_by__email",
    )
    date_hierarchy = "created_at"
    list_select_related = (
        "article",
        "semester_discipline",
        "semester_discipline__semester",
        "semester_discipline__discipline",
        "material_type",
        "created_by",
    )
    autocomplete_fields = (
        "article",
        "semester_discipline",
        "material_type",
        "created_by",
    )
    # Статус меняется только сервисными операциями: это гарантирует запись
    # истории модерации и уведомление автора.
    readonly_fields = (
        "status",
        "published_at",
        "reviewed_at",
        "reviewed_by",
        "created_at",
    )
    inlines = (FileAttachmentInline, ModerationHistoryInline)
    actions = ("publish_selected", "reject_selected", "return_selected")
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "article",
                    "version_number",
                    "status",
                    "title",
                    "semester_discipline",
                    "material_type",
                )
            },
        ),
        ("Содержание", {"fields": ("content",)}),
        (
            "Служебное",
            {
                "fields": (
                    "created_by",
                    "created_at",
                    "submitted_at",
                    "reviewed_by",
                    "reviewed_at",
                    "review_comment",
                    "published_at",
                )
            },
        ),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "article",
            "semester_discipline",
            "semester_discipline__semester",
            "semester_discipline__discipline",
            "material_type",
            "created_by",
        )

    @admin.display(description="статья", ordering="article_id")
    def article_link(self, obj: ArticleVersion) -> str:
        url = reverse("admin:content_article_change", args=[obj.article_id])
        return format_html('<a href="{}">Статья №{}</a>', url, obj.article_id)

    def _apply(self, request, queryset, handler, label: str) -> None:
        errors: list[str] = []
        done = 0
        for version in queryset:
            try:
                handler(version)
                done += 1
            except InvalidStatusTransition as exc:
                errors.append(
                    f"v{version.version_number} (статья №{version.article_id}): {exc}"
                )
        if done:
            self.message_user(request, f"{label}: {done}.", level=messages.SUCCESS)
        for error in errors:
            self.message_user(request, error, level=messages.ERROR)

    @admin.action(description="Опубликовать выбранные редакции")
    def publish_selected(self, request, queryset) -> None:
        self._apply(
            request,
            queryset,
            lambda version: publish_version(version, moderator=request.user),
            "Опубликовано",
        )

    @admin.action(description="Отклонить выбранные редакции")
    def reject_selected(self, request, queryset) -> None:
        self._apply(
            request,
            queryset,
            lambda version: reject_version(
                version,
                moderator=request.user,
                reason="Отклонено модератором через панель администратора.",
            ),
            "Отклонено",
        )

    @admin.action(description="Вернуть на исправление")
    def return_selected(self, request, queryset) -> None:
        self._apply(
            request,
            queryset,
            lambda version: return_for_revision(
                version,
                moderator=request.user,
                reason="Возвращено на исправление через панель администратора.",
            ),
            "Возвращено на исправление",
        )


@admin.register(FileAttachment)
class FileAttachmentAdmin(admin.ModelAdmin):
    list_display = (
        "original_name",
        "version",
        "mime_type",
        "size_display",
        "uploaded_by",
        "created_at",
    )
    list_filter = ("mime_type", "created_at")
    search_fields = ("original_name", "version__title")
    list_select_related = ("version", "uploaded_by")
    readonly_fields = ("mime_type", "size_bytes", "created_at")
    autocomplete_fields = ("version", "uploaded_by")

    @admin.display(description="размер")
    def size_display(self, obj: FileAttachment) -> str:
        size = float(obj.size_bytes or 0)
        for unit in ("Б", "КБ", "МБ", "ГБ"):
            if size < 1024:
                return f"{size:.0f} {unit}"
            size /= 1024
        return f"{size:.1f} ТБ"


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    """Комментарии: публикация и отклонение выполняются сервисами."""

    list_display = (
        "id",
        "article",
        "author",
        "short_content",
        "status",
        "parent",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = ("content", "author__email", "article__versions__title")
    date_hierarchy = "created_at"
    list_select_related = ("article", "author", "parent")
    readonly_fields = ("status", "created_at", "updated_at")
    autocomplete_fields = ("article", "author", "parent")
    inlines = (ModerationHistoryInline,)
    actions = ("approve_selected", "reject_selected", "hide_selected")

    def get_queryset(self, request):
        return super().get_queryset(request).distinct()

    @admin.display(description="текст")
    def short_content(self, obj: Comment) -> str:
        text = obj.content.strip().replace("\n", " ")
        return text if len(text) <= 80 else f"{text[:77]}…"

    def _apply(self, request, queryset, handler, label: str) -> None:
        errors: list[str] = []
        done = 0
        for comment in queryset:
            try:
                handler(comment)
                done += 1
            except InvalidStatusTransition as exc:
                errors.append(f"комментарий №{comment.pk}: {exc}")
        if done:
            self.message_user(request, f"{label}: {done}.", level=messages.SUCCESS)
        for error in errors:
            self.message_user(request, error, level=messages.ERROR)

    @admin.action(description="Опубликовать комментарии")
    def approve_selected(self, request, queryset) -> None:
        self._apply(
            request,
            queryset,
            lambda comment: approve_comment(comment, moderator=request.user),
            "Опубликовано",
        )

    @admin.action(description="Отклонить комментарии")
    def reject_selected(self, request, queryset) -> None:
        self._apply(
            request,
            queryset,
            lambda comment: reject_comment(
                comment,
                moderator=request.user,
                reason="Отклонено модератором через панель администратора.",
            ),
            "Отклонено",
        )

    @admin.action(description="Скрыть комментарии")
    def hide_selected(self, request, queryset) -> None:
        self._apply(
            request,
            queryset,
            lambda comment: hide_comment(comment, moderator=request.user),
            "Скрыто",
        )
