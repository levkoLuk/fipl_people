"""Тесты страницы одобрения учётных записей для модераторов."""

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import ROLE_USER, sync_roles
from apps.testing import create_moderator, create_student, create_user


class ApprovalQueueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.moderator = create_moderator("moderator@g.nsu.ru")
        cls.student = create_student("student@g.nsu.ru")
        cls.pending = create_user(
            "pending@g.nsu.ru", approval_status=User.ApprovalStatus.PENDING
        )

    def test_moderator_sees_pending_queue(self):
        self.client.force_login(self.moderator)
        response = self.client.get(reverse("moderation:approvals"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.pending.email)

    def test_moderator_can_approve(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("moderation:approvals"),
            {"user_id": self.pending.pk, "action": "approve"},
        )
        self.assertRedirects(response, reverse("moderation:approvals"))
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.approval_status, User.ApprovalStatus.APPROVED)
        self.assertEqual(self.pending.role_names, {ROLE_USER})

    def test_moderator_can_reject_with_note_and_reset(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("moderation:approvals"),
            {
                "user_id": self.pending.pk,
                "action": "reject",
                "note": "Нет подтверждения",
            },
        )
        self.assertRedirects(response, reverse("moderation:approvals"))
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.approval_status, User.ApprovalStatus.REJECTED)
        self.assertEqual(self.pending.approval_note, "Нет подтверждения")

        self.client.post(
            reverse("moderation:approvals"),
            {"user_id": self.pending.pk, "action": "reset"},
        )
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.approval_status, User.ApprovalStatus.PENDING)
        self.assertEqual(self.pending.approval_note, "")

    def test_rejection_without_note_is_refused(self):
        self.client.force_login(self.moderator)
        response = self.client.post(
            reverse("moderation:approvals"),
            {"user_id": self.pending.pk, "action": "reject", "note": "  "},
            follow=True,
        )
        self.assertContains(response, "Укажите причину отклонения.")
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.approval_status, User.ApprovalStatus.PENDING)

    def test_regular_user_is_forbidden(self):
        self.client.force_login(self.student)
        self.assertEqual(
            self.client.get(reverse("moderation:approvals")).status_code, 403
        )

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse("moderation:approvals"))
        self.assertRedirects(
            response,
            reverse("accounts:login") + "?next=" + reverse("moderation:approvals"),
            fetch_redirect_response=False,
        )
