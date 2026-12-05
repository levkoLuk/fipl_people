"""Модели модерации и обратной связи.

Состав:
    * :class:`ModerationEvent` — история решений модераторов;
    * :class:`Report` — жалоба на статью или комментарий;
    * :class:`FeedbackMessage` — обращение к администрации.

Обе журнальные сущности (событие модерации и жалоба) связаны ровно с одним
объектом: это гарантируется CHECK-ограничением, а не только кодом.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

#: Статусы жалобы, означающие, что решение принято.
CLOSED_REPORT_STATUSES = frozenset({"resolved", "rejected"})


class ModerationEvent(models.Model):
    """Запись истории модерации.

    Относится либо к редакции статьи, либо к комментарию — но не к обоим
    объектам одновременно и не к пустому объекту (CHECK-ограничение
    ``moderation_event_exactly_one_target``).

    Записи неизменяемы: в панели администратора доступен только просмотр.
    """

    class Action(models.TextChoices):
        APPROVE = "approve", "Одобрение"
        REJECT = "reject", "Отклонение"
        HIDE = "hide", "Скрытие"
        RETURN_FOR_REVISION = "return_for_revision", "Возврат на исправление"

    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="moderation_events",
        verbose_name="модератор",
    )
    article_version = models.ForeignKey(
        "content.ArticleVersion",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="moderation_events",
        verbose_name="редакция статьи",
    )
    comment = models.ForeignKey(
        "content.Comment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="moderation_events",
        verbose_name="комментарий",
    )
    action = models.CharField("действие", max_length=32, choices=Action.choices)
    reason = models.TextField("причина", blank=True)
    created_at = models.DateTimeField("создано", auto_now_add=True)

    class Meta:
        verbose_name = "событие модерации"
        verbose_name_plural = "история модерации"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(article_version__isnull=False)
                    & models.Q(comment__isnull=True)
                )
                | (
                    models.Q(article_version__isnull=True)
                    & models.Q(comment__isnull=False)
                ),
                name="moderation_event_exactly_one_target",
            ),
        ]
        indexes = [
            models.Index(
                fields=["article_version", "-created_at"],
                name="modevent_version_created_idx",
            ),
            models.Index(
                fields=["comment", "-created_at"], name="modevent_comment_created_idx"
            ),
            models.Index(
                fields=["moderator", "-created_at"], name="modevent_moderator_idx"
            ),
            models.Index(fields=["action", "-created_at"], name="modevent_action_idx"),
        ]

    def __str__(self) -> str:
        target = (
            f"редакция №{self.article_version_id}"
            if self.article_version_id
            else f"комментарий №{self.comment_id}"
        )
        return f"{self.get_action_display()} — {target}"

    @property
    def target_label(self) -> str:
        """Человекочитаемое описание объекта модерации."""
        return "редакция статьи" if self.article_version_id else "комментарий"


class Report(models.Model):
    """Жалоба на статью или комментарий.

    Жалоба относится ровно к одной сущности (CHECK-ограничение
    ``report_exactly_one_target``). Закрытые жалобы обязаны иметь дату
    решения, открытые — не могут её иметь.
    """

    class Reason(models.TextChoices):
        SPAM = "spam", "Спам или реклама"
        COPYRIGHT = "copyright", "Нарушение авторских прав"
        INAPPROPRIATE = "inappropriate", "Недопустимое содержание"
        WRONG_CATEGORY = "wrong_category", "Неверная дисциплина или тип"
        OTHER = "other", "Другое"

    class Status(models.TextChoices):
        NEW = "new", "Новая"
        IN_REVIEW = "in_review", "В обработке"
        RESOLVED = "resolved", "Удовлетворена"
        REJECTED = "rejected", "Отклонена"

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reports",
        verbose_name="заявитель",
    )
    article = models.ForeignKey(
        "content.Article",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reports",
        verbose_name="статья",
    )
    comment = models.ForeignKey(
        "content.Comment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reports",
        verbose_name="комментарий",
    )
    reason = models.CharField(
        "причина",
        max_length=32,
        choices=Reason.choices,
        default=Reason.OTHER,
    )
    description = models.TextField("подробности", blank=True)
    status = models.CharField(
        "статус",
        max_length=16,
        choices=Status.choices,
        default=Status.NEW,
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_reports",
        verbose_name="назначена",
    )
    created_at = models.DateTimeField("создана", auto_now_add=True)
    resolved_at = models.DateTimeField("закрыта", null=True, blank=True)

    class Meta:
        verbose_name = "жалоба"
        verbose_name_plural = "жалобы"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(article__isnull=False) & models.Q(comment__isnull=True)
                )
                | (
                    models.Q(article__isnull=True) & models.Q(comment__isnull=False)
                ),
                name="report_exactly_one_target",
            ),
            # Домен статуса защищается БД, а не только Python-перечислением.
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["new", "in_review", "resolved", "rejected"]
                ),
                name="report_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status__in=["resolved", "rejected"])
                    | models.Q(resolved_at__isnull=False)
                ),
                name="report_closed_needs_resolved_at",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status__in=["new", "in_review"])
                    | models.Q(resolved_at__isnull=True)
                ),
                name="report_open_has_no_resolved_at",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="report_status_idx"),
            models.Index(fields=["article"], name="report_article_idx"),
            models.Index(fields=["comment"], name="report_comment_idx"),
            models.Index(fields=["assigned_to", "status"], name="report_assigned_idx"),
        ]

    def __str__(self) -> str:
        target = f"статья №{self.article_id}" if self.article_id else f"комментарий №{self.comment_id}"
        return f"Жалоба №{self.pk or '—'} на {target}"

    def clean(self) -> None:
        """Приводит дату решения в соответствие со статусом.

        Без этой нормализации форма административной панели не смогла бы
        сохранить жалобу: Django проверяет CHECK-ограничения при валидации
        формы, то есть до того, как сервис проставит ``resolved_at``.
        """
        super().clean()
        if self.status in CLOSED_REPORT_STATUSES:
            if self.resolved_at is None:
                self.resolved_at = timezone.now()
        else:
            self.resolved_at = None


class FeedbackMessage(models.Model):
    """Обращение пользователя к администрации через форму обратной связи."""

    class Status(models.TextChoices):
        NEW = "new", "Новое"
        IN_PROGRESS = "in_progress", "В обработке"
        ANSWERED = "answered", "Отвечено"
        CLOSED = "closed", "Закрыто"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="feedback_messages",
        verbose_name="пользователь",
    )
    subject = models.CharField("тема", max_length=255)
    message = models.TextField("сообщение")
    status = models.CharField(
        "статус",
        max_length=16,
        choices=Status.choices,
        default=Status.NEW,
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_feedback_messages",
        verbose_name="назначено",
    )
    response = models.TextField("ответ", blank=True)
    created_at = models.DateTimeField("создано", auto_now_add=True)
    answered_at = models.DateTimeField("отвечено", null=True, blank=True)

    class Meta:
        verbose_name = "обращение"
        verbose_name_plural = "обращения"
        ordering = ("-created_at",)
        constraints = [
            # Домен статуса защищается БД, а не только Python-перечислением.
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["new", "in_progress", "answered", "closed"]
                ),
                name="feedback_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="answered") | models.Q(answered_at__isnull=False)
                ),
                name="feedback_answered_needs_date",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"], name="feedback_status_idx"),
            models.Index(fields=["user", "status"], name="feedback_user_status_idx"),
            models.Index(fields=["assigned_to", "status"], name="feedback_assigned_idx"),
        ]

    def __str__(self) -> str:
        return f"Обращение №{self.pk or '—'}: {self.subject}"

    def clean(self) -> None:
        """Проставляет дату ответа, иначе CHECK-ограничение не даст сохранить.

        Вызывается при валидации форм (в том числе в административной панели).
        """
        super().clean()
        if self.status == self.Status.ANSWERED and self.answered_at is None:
            self.answered_at = timezone.now()
