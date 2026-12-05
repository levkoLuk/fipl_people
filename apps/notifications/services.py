"""Сервисный слой приложения notifications (журналирование)."""

from typing import Any

from apps.notifications.models import AuditLog


def record_audit(
    *,
    actor,
    action: str,
    obj: Any | None = None,
    object_type: str = "",
    object_id: str | int | None = None,
    details: dict | None = None,
) -> AuditLog:
    """Создаёт запись журнала действий.

    Если передан ``obj``, тип и идентификатор объекта выводятся из модели.
    Функция не возбуждает исключений при отсутствии прав — запись журнала
    является побочным эффектом уже разрешённого действия.
    """
    if obj is not None:
        object_type = obj._meta.label_lower
        object_id = obj.pk
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None,
        action=action,
        object_type=object_type or "",
        object_id="" if object_id is None else str(object_id),
        details=details or {},
    )
