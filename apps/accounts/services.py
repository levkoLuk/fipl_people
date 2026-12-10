"""Сервисный слой одобрения учётных записей.

Все переходы статуса одобрения выполняются здесь, чтобы действия Django Admin
и страница модерации использовали одну и ту же логику уведомлений и журнала.
"""

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.roles import ROLE_NAMES, ROLE_USER, RoleSyncError
from apps.notifications.models import AuditLog, Notification
from apps.notifications.services import record_audit


def ensure_member_role(user: User) -> None:
    """Добавляет роль ``USER``, если у пользователя нет ни одной штатной роли.

    Роль ``USER`` обязательна для работы кабинета. Если группа не создана,
    оператор должен выполнить ``python manage.py init_roles``.
    """
    if user.has_role(*ROLE_NAMES):
        return
    from django.contrib.auth.models import Group

    group = Group.objects.filter(name=ROLE_USER).first()
    if group is None:
        raise RoleSyncError(
            "Группа USER не найдена. Выполните: python manage.py init_roles"
        )
    user.groups.add(group)


def approve_user(user: User, *, actor=None, note: str = "") -> User:
    """Одобряет учётную запись и открывает доступ к сообществу.

    Операция идемпотентна: повторное одобрение уже одобренной записи ничего
    не меняет и не создаёт повторных уведомлений.
    """
    with transaction.atomic():
        target = User.objects.select_for_update().get(pk=user.pk)
        if target.approval_status == User.ApprovalStatus.APPROVED:
            return target
        previous = target.approval_status
        target.approval_status = User.ApprovalStatus.APPROVED
        target.approval_note = note
        target.approval_reviewed_by = actor if getattr(actor, "pk", None) else None
        target.approval_reviewed_at = timezone.now()
        target.save(
            update_fields=[
                "approval_status",
                "approval_note",
                "approval_reviewed_by",
                "approval_reviewed_at",
            ]
        )
        ensure_member_role(target)
        Notification.objects.create(
            user=target,
            type=Notification.Type.SYSTEM,
            title="Доступ одобрен",
            message=(
                "Ваша учётная запись одобрена. Теперь доступны материалы, "
                "скачивание и участие в сообществе."
            ),
            link=reverse("accounts:dashboard"),
        )
        record_audit(
            actor=actor,
            action=AuditLog.Action.USER_APPROVED,
            obj=target,
            details={"from": previous, "to": User.ApprovalStatus.APPROVED, "note": note},
        )
    return target


def reject_user(user: User, *, actor=None, note: str) -> User:
    """Переводит учётную запись в состояние ``rejected``.

    Учётная запись не блокируется и не удаляется: пользователь может войти,
    увидеть причину решения, а модератор позже вернуть её на одобрение.
    """
    with transaction.atomic():
        target = User.objects.select_for_update().get(pk=user.pk)
        previous = target.approval_status
        target.approval_status = User.ApprovalStatus.REJECTED
        target.approval_note = note
        target.approval_reviewed_by = actor if getattr(actor, "pk", None) else None
        target.approval_reviewed_at = timezone.now()
        target.save(
            update_fields=[
                "approval_status",
                "approval_note",
                "approval_reviewed_by",
                "approval_reviewed_at",
            ]
        )
        record_audit(
            actor=actor,
            action=AuditLog.Action.USER_REJECTED,
            obj=target,
            details={"from": previous, "to": User.ApprovalStatus.REJECTED, "note": note},
        )
    return target


def reset_approval(user: User, *, actor=None, note: str = "") -> User:
    """Возвращает учётную запись в очередь на одобрение."""
    with transaction.atomic():
        target = User.objects.select_for_update().get(pk=user.pk)
        previous = target.approval_status
        target.approval_status = User.ApprovalStatus.PENDING
        target.approval_note = ""
        target.approval_reviewed_by = None
        target.approval_reviewed_at = None
        target.save(
            update_fields=[
                "approval_status",
                "approval_note",
                "approval_reviewed_by",
                "approval_reviewed_at",
            ]
        )
        record_audit(
            actor=actor,
            action=AuditLog.Action.USER_APPROVAL_RESET,
            obj=target,
            details={"from": previous, "to": User.ApprovalStatus.PENDING, "note": note},
        )
    return target
