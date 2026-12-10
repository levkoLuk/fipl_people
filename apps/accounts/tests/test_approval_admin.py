"""Тесты очереди одобрения в Django Admin."""

from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import ROLE_USER, sync_roles
from apps.testing import create_admin, create_moderator, create_user


class AdminApprovalQueueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.moderator = create_moderator("moderator@g.nsu.ru", is_staff=True)
        cls.admin = create_admin("admin@g.nsu.ru", is_staff=True)

    def pending(self, email="pending@g.nsu.ru"):
        return create_user(email, approval_status=User.ApprovalStatus.PENDING)

    def run_action(self, action, target):
        return self.client.post(
            reverse("admin:accounts_user_changelist"),
            {"action": action, ACTION_CHECKBOX_NAME: [str(target.pk)]},
        )

    def test_moderator_can_view_users_and_run_actions(self):
        target = self.pending()
        self.client.force_login(self.moderator)
        self.assertTrue(self.moderator.has_perm("accounts.view_user"))
        self.assertTrue(self.moderator.has_perm("accounts.approve_user"))
        self.assertFalse(self.moderator.has_perm("accounts.change_user"))
        self.assertEqual(
            self.client.get(reverse("admin:accounts_user_changelist")).status_code,
            200,
        )
        response = self.run_action("approve_selected", target)
        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertEqual(target.approval_status, User.ApprovalStatus.APPROVED)
        self.assertEqual(target.role_names, {ROLE_USER})

    def test_moderator_cannot_edit_users_or_roles(self):
        target = self.pending()
        self.client.force_login(self.moderator)
        change_url = reverse("admin:accounts_user_change", args=[target.pk])
        response = self.client.get(change_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="_save"')
        response = self.client.post(
            change_url,
            {"email": target.email, "is_active": "on", "roles": []},
        )
        self.assertEqual(response.status_code, 403)
        target.refresh_from_db()
        self.assertEqual(target.approval_status, User.ApprovalStatus.PENDING)

    def test_moderator_can_reject_and_reset(self):
        target = self.pending()
        self.client.force_login(self.moderator)
        self.assertEqual(self.run_action("reject_selected", target).status_code, 302)
        target.refresh_from_db()
        self.assertEqual(target.approval_status, User.ApprovalStatus.REJECTED)
        self.assertEqual(self.run_action("reset_approval_selected", target).status_code, 302)
        target.refresh_from_db()
        self.assertEqual(target.approval_status, User.ApprovalStatus.PENDING)

    def test_admin_can_manage_users_and_approve(self):
        target = self.pending()
        self.client.force_login(self.admin)
        self.assertTrue(self.admin.has_perm("accounts.change_user"))
        self.assertEqual(self.run_action("approve_selected", target).status_code, 302)
        target.refresh_from_db()
        self.assertEqual(target.approval_status, User.ApprovalStatus.APPROVED)
