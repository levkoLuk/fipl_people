"""Сервисные операции модерации и обратной связи.

Здесь сосредоточена логика переходов состояний жалоб и обращений, включая
**политику уведомлений**: уведомление создаётся только при фактическом
изменении состояния, поэтому повторное сохранение уже обработанной записи не
порождает дубликатов.

Политика уведомлений:

Жалобы
    уведомление заявителю отправляется при переходе в закрытый статус
    (``resolved`` / ``rejected``). Повторное сохранение закрытой жалобы
    уведомлений не создаёт. Если жалобу вернули в работу и снова закрыли —
    это новое решение, и уведомление отправляется снова.

Обращения администрации
    уведомление отправляется при первом переходе в ``answered`` с непустым
    ответом. Если ответ впоследствии изменён, отправляется отдельное
    уведомление «ответ обновлён»; сохранение без изменений уведомлений не
    создаёт.
"""

from django.utils import timezone

from apps.moderation.models import FeedbackMessage, Report

#: Статусы жалобы, означающие, что решение принято.
CLOSED_REPORT_STATUSES = frozenset(
    {Report.Status.RESOLVED, Report.Status.REJECTED}
)

#: События, о которых нужно уведомить автора обращения.
FEEDBACK_FIRST_ANSWER = "first_answer"
FEEDBACK_ANSWER_UPDATED = "answer_updated"


def apply_report_status(report: Report, *, previous_status: str | None) -> bool:
    """Нормализует ``resolved_at`` и сообщает, закрылась ли жалоба сейчас.

    Функция вызывается до сохранения: она приводит дату решения в
    соответствие со статусом (этого требует CHECK-ограничение
    ``report_closed_needs_resolved_at`` / ``report_open_has_no_resolved_at``).

    :returns: ``True``, если жалоба только что перешла в закрытый статус и
        заявителя нужно уведомить.
    """
    closing = report.status in CLOSED_REPORT_STATUSES
    if closing:
        if report.resolved_at is None:
            report.resolved_at = timezone.now()
    else:
        report.resolved_at = None
    return closing and previous_status not in CLOSED_REPORT_STATUSES


def apply_feedback_answer(
    message: FeedbackMessage,
    *,
    previous_status: str | None,
    previous_response: str,
) -> str | None:
    """Нормализует ``answered_at`` и определяет событие уведомления.

    :returns: одно из значений :data:`FEEDBACK_FIRST_ANSWER`,
        :data:`FEEDBACK_ANSWER_UPDATED` или ``None``, если уведомлять не нужно.
    """
    if message.status == FeedbackMessage.Status.ANSWERED and message.answered_at is None:
        message.answered_at = timezone.now()

    if message.status != FeedbackMessage.Status.ANSWERED:
        return None

    response = (message.response or "").strip()
    if not response:
        return None

    if previous_status != FeedbackMessage.Status.ANSWERED:
        return FEEDBACK_FIRST_ANSWER
    if response != (previous_response or "").strip():
        return FEEDBACK_ANSWER_UPDATED
    return None
