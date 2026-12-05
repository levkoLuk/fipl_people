"""Настройка панели администратора для уведомлений и журнала действий.

Журнал действий (``AuditLog``) доступен только для чтения: записи нельзя
добавить, изменить или удалить через административную панель.
"""

from django.contrib import admin

from apps.notifications.models import AuditLog, Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "created_at",
        "user",
        "type",
        "title",
        "is_read",
        "read_at",
    )
    list_filter = ("type", "is_read", "created_at")
    search_fields = ("title", "message", "user__email")
    date_hierarchy = "created_at"
    list_select_related = ("user",)
    autocomplete_fields = ("user",)
    readonly_fields = ("created_at", "read_at")
    fieldsets = (
        (None, {"fields": ("user", "type", "title", "message", "link")}),
        ("Прочтение", {"fields": ("is_read", "read_at", "created_at")}),
    )
    actions = ("mark_as_read",)

    @admin.action(description="Пометить прочитанными")
    def mark_as_read(self, request, queryset) -> None:
        for notification in queryset.filter(is_read=False):
            notification.mark_read()
        self.message_user(request, "Уведомления помечены прочитанными.")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Журнал действий — режим просмотра без редактирования и удаления."""

    list_display = (
        "id",
        "created_at",
        "actor",
        "action",
        "target_label",
        "details_short",
    )
    list_filter = ("action", "created_at", "actor")
    search_fields = ("object_type", "object_id", "actor__email", "details")
    date_hierarchy = "created_at"
    list_select_related = ("actor",)
    readonly_fields = (
        "actor",
        "action",
        "object_type",
        "object_id",
        "details",
        "created_at",
    )
    fieldsets = (
        (None, {"fields": ("created_at", "actor", "action")}),
        ("Объект", {"fields": ("object_type", "object_id")}),
        ("Подробности", {"fields": ("details",)}),
    )

    @admin.display(description="подробности")
    def details_short(self, obj: AuditLog) -> str:
        text = str(obj.details or {})
        return text[:80] + ("…" if len(text) > 80 else "")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
