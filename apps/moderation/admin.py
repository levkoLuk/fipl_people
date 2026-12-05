"""Настройка панели администратора для модерации и обратной связи.

История модерации доступна только для просмотра: записи журнала неизменяемы
и не удаляются через административную панель.

Уведомления создаются только при фактическом изменении состояния жалобы или
обращения (см. :mod:`apps.moderation.services`), поэтому повторное сохранение
уже обработанной записи не порождает дубликатов.
"""

from django.contrib import admin
from django.urls import reverse

from apps.moderation.models import FeedbackMessage, ModerationEvent, Report
from apps.moderation.services import (
    FEEDBACK_ANSWER_UPDATED,
    apply_feedback_answer,
    apply_report_status,
)
from apps.notifications.models import AuditLog, Notification
from apps.notifications.services import record_audit


@admin.register(ModerationEvent)
class ModerationEventAdmin(admin.ModelAdmin):
    """История модерации — режим просмотра."""

    list_display = (
        "id",
        "created_at",
        "moderator",
        "action",
        "target_label",
        "target_display",
        "reason_short",
    )
    list_filter = ("action", "created_at", "moderator")
    search_fields = (
        "reason",
        "moderator__email",
        "article_version__title",
        "comment__content",
    )
    date_hierarchy = "created_at"
    list_select_related = (
        "moderator",
        "article_version",
        "article_version__article",
        "comment",
    )
    readonly_fields = (
        "moderator",
        "article_version",
        "comment",
        "action",
        "reason",
        "created_at",
    )

    @admin.display(description="объект")
    def target_display(self, obj: ModerationEvent) -> str:
        if obj.article_version_id:
            return f"«{obj.article_version.title}» (v{obj.article_version.version_number})"
        if obj.comment_id:
            text = obj.comment.content.strip().replace("\n", " ")
            return text[:60] + ("…" if len(text) > 60 else "")
        return "—"

    @admin.display(description="причина")
    def reason_short(self, obj: ModerationEvent) -> str:
        text = (obj.reason or "").strip().replace("\n", " ")
        return text[:60] + ("…" if len(text) > 60 else "")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """Жалобы: обработка, назначение исполнителя, закрытие."""

    list_display = (
        "id",
        "created_at",
        "reporter",
        "target_display",
        "reason",
        "status",
        "assigned_to",
        "resolved_at",
    )
    list_filter = ("status", "reason", "created_at", "assigned_to")
    search_fields = ("description", "reporter__email", "article__versions__title", "comment__content")
    date_hierarchy = "created_at"
    list_select_related = ("reporter", "article", "comment", "assigned_to")
    autocomplete_fields = ("reporter", "article", "comment", "assigned_to")
    # Дата решения вычисляется сервисом из статуса, а не вводится вручную.
    readonly_fields = ("created_at", "resolved_at")
    fieldsets = (
        (None, {"fields": ("reporter", "article", "comment", "reason", "description")}),
        ("Обработка", {"fields": ("status", "assigned_to", "resolved_at", "created_at")}),
    )

    @admin.display(description="объект жалобы")
    def target_display(self, obj: Report) -> str:
        if obj.article_id:
            return f"статья №{obj.article_id}"
        if obj.comment_id:
            return f"комментарий №{obj.comment_id}"
        return "—"

    def get_queryset(self, request):
        return super().get_queryset(request).distinct()

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and not request.user.is_superuser:
            fields += ("reporter", "article", "comment", "reason", "description")
        if not request.user.has_perm("accounts.view_user"):
            fields += ("assigned_to",)
        return fields

    def has_add_permission(self, request):
        return request.user.is_superuser and super().has_add_permission(request)

    def save_model(self, request, obj, form, change) -> None:
        """Нормализует дату решения и уведомляет заявителя один раз."""
        previous = (
            Report.objects.select_for_update().filter(pk=obj.pk).values_list("status", flat=True).first()
            if change
            else None
        )
        should_notify = apply_report_status(obj, previous_status=previous)
        super().save_model(request, obj, form, change)

        if not should_notify or not obj.reporter_id:
            return

        Notification.objects.create(
            user=obj.reporter,
            type=Notification.Type.REPORT_PROCESSED,
            title="Жалоба обработана",
            message=f"Ваша жалоба №{obj.pk} рассмотрена: {obj.get_status_display()}.",
            link="",
        )
        record_audit(
            actor=request.user,
            action=AuditLog.Action.MODERATION_ACTION,
            obj=obj,
            details={"action": "report_closed", "status": obj.status},
        )


@admin.register(FeedbackMessage)
class FeedbackMessageAdmin(admin.ModelAdmin):
    """Обращения к администрации: ответ и закрытие."""

    list_display = (
        "id",
        "created_at",
        "user",
        "subject",
        "status",
        "assigned_to",
        "answered_at",
    )
    list_filter = ("status", "created_at", "assigned_to")
    search_fields = ("subject", "message", "response", "user__email")
    date_hierarchy = "created_at"
    list_select_related = ("user", "assigned_to")
    autocomplete_fields = ("user", "assigned_to")
    # Дата ответа вычисляется сервисом из статуса.
    readonly_fields = ("created_at", "answered_at")
    fieldsets = (
        (None, {"fields": ("user", "subject", "message")}),
        (
            "Обработка",
            {
                "fields": (
                    "status",
                    "assigned_to",
                    "response",
                    "answered_at",
                    "created_at",
                )
            },
        ),
    )

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj is not None and not request.user.is_superuser:
            fields += ("user", "subject", "message")
        if not request.user.has_perm("accounts.view_user"):
            fields += ("assigned_to",)
        return fields

    def has_add_permission(self, request):
        return request.user.is_superuser and super().has_add_permission(request)

    def save_model(self, request, obj, form, change) -> None:
        """Проставляет дату ответа и уведомляет пользователя по политике.

        Уведомление отправляется при первом ответе и при фактическом изменении
        текста ответа; повторное сохранение без изменений ничего не создаёт.
        """
        previous_status = None
        previous_response = ""
        if change:
            previous = (
                FeedbackMessage.objects.select_for_update().filter(pk=obj.pk)
                .values("status", "response")
                .first()
            )
            if previous:
                previous_status = previous["status"]
                previous_response = previous["response"] or ""

        event = apply_feedback_answer(
            obj,
            previous_status=previous_status,
            previous_response=previous_response,
        )
        super().save_model(request, obj, form, change)

        if event is None:
            return

        if event == FEEDBACK_ANSWER_UPDATED:
            title = "Ответ администрации обновлён"
            message = f"Ответ по обращению «{obj.subject}» был изменён."
        else:
            title = "Ответ администрации"
            message = f"По обращению «{obj.subject}» получен ответ."

        Notification.objects.create(
            user=obj.user,
            type=Notification.Type.FEEDBACK_ANSWERED,
            title=title,
            message=message,
            link=reverse("moderation:feedback"),
        )
