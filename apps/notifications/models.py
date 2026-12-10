"""Модели уведомлений и журнала действий.

Состав:
    * :class:`Notification` — уведомление пользователя о результате модерации,
      ответе администрации и т. п.;
    * :class:`AuditLog` — журнал значимых действий персонала.

Записи журнала доступны в панели администратора только для просмотра.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    """Уведомление пользователя.

    Создаётся при публикации или отклонении материала, при проверке
    комментария и при ответе администрации на обращение.
    """

    class Type(models.TextChoices):
        ARTICLE_PUBLISHED = "article_published", "Статья опубликована"
        ARTICLE_REJECTED = "article_rejected", "Статья отклонена"
        ARTICLE_RETURNED = "article_returned", "Статья возвращена на исправление"
        COMMENT_PUBLISHED = "comment_published", "Комментарий опубликован"
        COMMENT_REJECTED = "comment_rejected", "Комментарий отклонён"
        REPORT_PROCESSED = "report_processed", "Жалоба обработана"
        FEEDBACK_ANSWERED = "feedback_answered", "Ответ администрации"
        SYSTEM = "system", "Системное уведомление"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name="получатель",
    )
    type = models.CharField("тип", max_length=32, choices=Type.choices)
    title = models.CharField("заголовок", max_length=255)
    message = models.TextField("текст", blank=True)
    link = models.CharField(
        "ссылка",
        max_length=500,
        blank=True,
        help_text="Относительный или абсолютный адрес страницы материала.",
    )
    is_read = models.BooleanField("прочитано", default=False)
    created_at = models.DateTimeField("создано", auto_now_add=True)
    read_at = models.DateTimeField("прочитано в", null=True, blank=True)

    class Meta:
        verbose_name = "уведомление"
        verbose_name_plural = "уведомления"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=(
                    ~models.Q(is_read=True) | models.Q(read_at__isnull=False)
                ),
                name="notification_read_needs_date",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_read=True) | models.Q(read_at__isnull=True)
                ),
                name="notification_unread_has_no_date",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user", "is_read", "-created_at"],
                name="notification_user_read_idx",
            ),
            models.Index(fields=["type", "-created_at"], name="notification_type_idx"),
        ]

    def __str__(self) -> str:
        return self.title

    def mark_read(self) -> None:
        """Помечает уведомление прочитанным, проставляя дату."""
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at"])


class AuditLog(models.Model):
    """Журнал значимых действий администраторов и модераторов.

    Фиксируются изменение ролей, блокировка пользователей, управление
    каталогом, модерация и изменение настроек. Записи не редактируются
    и не удаляются через панель администратора.
    """

    class Action(models.TextChoices):
        ROLE_CHANGED = "role_changed", "Изменение ролей"
        USER_BLOCKED = "user_blocked", "Блокировка пользователя"
        USER_UNBLOCKED = "user_unblocked", "Разблокировка пользователя"
        USER_APPROVED = "user_approved", "Одобрение учётной записи"
        USER_REJECTED = "user_rejected", "Отклонение учётной записи"
        USER_APPROVAL_RESET = "user_approval_reset", "Возврат на одобрение"
        CATALOG_CHANGED = "catalog_changed", "Изменение каталога"
        MODERATION_ACTION = "moderation_action", "Действие модерации"
        SETTINGS_CHANGED = "settings_changed", "Изменение настроек"
        OTHER = "other", "Прочее"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_log",
        verbose_name="автор действия",
        help_text="Пусто, если действие выполнено системой.",
    )
    action = models.CharField("действие", max_length=32, choices=Action.choices)
    object_type = models.CharField(
        "тип объекта",
        max_length=100,
        blank=True,
        help_text="Метка модели, например content.articleversion.",
    )
    object_id = models.CharField("идентификатор объекта", max_length=64, blank=True)
    details = models.JSONField("подробности", default=dict, blank=True)
    created_at = models.DateTimeField("создано", auto_now_add=True)

    class Meta:
        verbose_name = "запись журнала"
        verbose_name_plural = "журнал действий"
        ordering = ("-created_at",)
        indexes = [
            models.Index(
                fields=["object_type", "object_id"], name="audit_object_idx"
            ),
            models.Index(fields=["actor", "-created_at"], name="audit_actor_idx"),
            models.Index(fields=["action", "-created_at"], name="audit_action_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.get_action_display()} ({self.created_at:%d.%m.%Y %H:%M})"

    @property
    def target_label(self) -> str:
        """Отображение объекта вида «content.articleversion#12»."""
        if not self.object_type:
            return "—"
        if not self.object_id:
            return self.object_type
        return f"{self.object_type}#{self.object_id}"
