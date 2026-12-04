"""Тесты политики уведомлений при обработке жалоб и обращений.

Проверяется, что повторное сохранение уже обработанной записи не создаёт
дубликатов уведомлений, а реальное изменение состояния — создаёт.
"""

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.moderation.models import FeedbackMessage, Report
from apps.moderation.services import (
    FEEDBACK_ANSWER_UPDATED,
    FEEDBACK_FIRST_ANSWER,
    apply_feedback_answer,
    apply_report_status,
)
from apps.notifications.models import Notification
from apps.testing import create_article, create_student


class ReportStatusServiceTests(TestCase):
    def setUp(self):
        self.reporter = create_student("reporter@g.nsu.ru")
        self.author = create_student("author@g.nsu.ru")
        self.article, _ = create_article(self.author)
        self.report = Report.objects.create(
            reporter=self.reporter, article=self.article, reason=Report.Reason.SPAM
        )

    def test_first_close_sets_date_and_requests_notification(self):
        self.report.status = Report.Status.RESOLVED
        should_notify = apply_report_status(self.report, previous_status=Report.Status.NEW)
        self.assertTrue(should_notify)
        self.assertIsNotNone(self.report.resolved_at)

    def test_repeated_close_does_not_request_notification(self):
        self.report.status = Report.Status.RESOLVED
        apply_report_status(self.report, previous_status=Report.Status.NEW)
        should_notify = apply_report_status(
            self.report, previous_status=Report.Status.RESOLVED
        )
        self.assertFalse(should_notify)

    def test_reopening_clears_date(self):
        self.report.status = Report.Status.RESOLVED
        apply_report_status(self.report, previous_status=Report.Status.NEW)
        self.report.status = Report.Status.IN_REVIEW
        apply_report_status(self.report, previous_status=Report.Status.RESOLVED)
        self.assertIsNone(self.report.resolved_at)

    def test_reclosing_after_reopen_notifies_again(self):
        self.report.status = Report.Status.REJECTED
        apply_report_status(self.report, previous_status=Report.Status.IN_REVIEW)
        self.assertTrue(
            apply_report_status(self.report, previous_status=Report.Status.IN_REVIEW)
        )


class FeedbackAnswerServiceTests(TestCase):
    def setUp(self):
        self.user = create_student()
        self.message = FeedbackMessage.objects.create(
            user=self.user, subject="Вопрос", message="Текст"
        )

    def test_first_answer_requests_notification(self):
        self.message.status = FeedbackMessage.Status.ANSWERED
        self.message.response = "Ответ"
        event = apply_feedback_answer(
            self.message, previous_status=FeedbackMessage.Status.NEW, previous_response=""
        )
        self.assertEqual(event, FEEDBACK_FIRST_ANSWER)
        self.assertIsNotNone(self.message.answered_at)

    def test_unchanged_answer_requests_nothing(self):
        self.message.status = FeedbackMessage.Status.ANSWERED
        self.message.response = "Ответ"
        self.message.answered_at = timezone.now()
        event = apply_feedback_answer(
            self.message,
            previous_status=FeedbackMessage.Status.ANSWERED,
            previous_response="Ответ",
        )
        self.assertIsNone(event)

    def test_changed_answer_requests_update_notification(self):
        self.message.status = FeedbackMessage.Status.ANSWERED
        self.message.response = "Новый ответ"
        event = apply_feedback_answer(
            self.message,
            previous_status=FeedbackMessage.Status.ANSWERED,
            previous_response="Старый ответ",
        )
        self.assertEqual(event, FEEDBACK_ANSWER_UPDATED)

    def test_whitespace_only_response_requests_nothing(self):
        self.message.status = FeedbackMessage.Status.ANSWERED
        self.message.response = "   "
        event = apply_feedback_answer(
            self.message, previous_status=FeedbackMessage.Status.NEW, previous_response=""
        )
        self.assertIsNone(event)

    def test_non_answered_status_requests_nothing(self):
        self.message.status = FeedbackMessage.Status.IN_PROGRESS
        self.message.response = "Черновик"
        event = apply_feedback_answer(
            self.message, previous_status=FeedbackMessage.Status.NEW, previous_response=""
        )
        self.assertIsNone(event)


class ReportAdminNotificationTests(TestCase):
    """Повторное сохранение закрытой жалобы не дублирует уведомление."""

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.models import User

        cls.admin = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )
        cls.reporter = create_student("reporter@g.nsu.ru")
        cls.author = create_student("author@g.nsu.ru")
        cls.article, _ = create_article(cls.author)
        cls.report = Report.objects.create(
            reporter=cls.reporter, article=cls.article, reason=Report.Reason.SPAM
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def _payload(self, status: str) -> dict:
        return {
            "reporter": self.reporter.pk,
            "article": self.article.pk,
            "comment": "",
            "reason": Report.Reason.SPAM,
            "description": "Текст жалобы",
            "status": status,
            "assigned_to": "",
            "resolved_at_0": "",
            "resolved_at_1": "",
        }

    def _save(self, status: str):
        url = reverse("admin:moderation_report_change", args=[self.report.pk])
        return self.client.post(url, self._payload(status))

    def test_first_close_creates_single_notification(self):
        response = self._save(Report.Status.RESOLVED)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._notifications().count(), 1)

    def test_repeated_save_does_not_duplicate_notification(self):
        self._save(Report.Status.RESOLVED)
        self._save(Report.Status.RESOLVED)
        self._save(Report.Status.RESOLVED)
        self.assertEqual(self._notifications().count(), 1)

    def test_reopen_and_close_notifies_again(self):
        self._save(Report.Status.RESOLVED)
        self._save(Report.Status.IN_REVIEW)
        self.report.refresh_from_db()
        self.assertIsNone(self.report.resolved_at)
        self._save(Report.Status.REJECTED)
        self.assertEqual(self._notifications().count(), 2)

    def test_unclosed_report_creates_no_notification(self):
        self._save(Report.Status.IN_REVIEW)
        self.assertEqual(self._notifications().count(), 0)

    def _notifications(self):
        return Notification.objects.filter(
            user=self.reporter, type=Notification.Type.REPORT_PROCESSED
        )


class FeedbackAdminNotificationTests(TestCase):
    """Уведомление по обращению создаётся один раз и обновляется осознанно."""

    @classmethod
    def setUpTestData(cls):
        from apps.accounts.models import User

        cls.admin = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )
        cls.user = create_student("student@g.nsu.ru")
        cls.message = FeedbackMessage.objects.create(
            user=cls.user, subject="Вопрос", message="Текст"
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def _payload(self, status: str, response: str = "") -> dict:
        return {
            "user": self.user.pk,
            "subject": self.message.subject,
            "message": self.message.message,
            "status": status,
            "assigned_to": "",
            "response": response,
        }

    def _save(self, status: str, response: str = ""):
        url = reverse("admin:moderation_feedbackmessage_change", args=[self.message.pk])
        return self.client.post(url, self._payload(status, response))

    def _notifications(self):
        return Notification.objects.filter(
            user=self.user, type=Notification.Type.FEEDBACK_ANSWERED
        )

    def test_first_answer_creates_one_notification(self):
        self.assertEqual(self._save(FeedbackMessage.Status.ANSWERED, "Ответ").status_code, 302)
        self.assertEqual(self._notifications().count(), 1)

    def test_unchanged_answer_does_not_duplicate(self):
        self._save(FeedbackMessage.Status.ANSWERED, "Ответ")
        self._save(FeedbackMessage.Status.ANSWERED, "Ответ")
        self.assertEqual(self._notifications().count(), 1)

    def test_changed_answer_creates_update_notification(self):
        self._save(FeedbackMessage.Status.ANSWERED, "Ответ")
        self._save(FeedbackMessage.Status.ANSWERED, "Уточнённый ответ")
        notifications = self._notifications()
        self.assertEqual(notifications.count(), 2)
        self.assertIn("обновлён", notifications.order_by("-pk").first().title)

    def test_answer_without_response_text_creates_nothing(self):
        self._save(FeedbackMessage.Status.ANSWERED, "   ")
        self.assertEqual(self._notifications().count(), 0)

    def test_status_change_without_answer_creates_nothing(self):
        self._save(FeedbackMessage.Status.IN_PROGRESS, "Черновик")
        self.assertEqual(self._notifications().count(), 0)
