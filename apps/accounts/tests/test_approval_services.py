"""Тесты сервисов одобрения учётных записей."""

from django.contrib.auth.models import Group
from django.test import TestCase

from apps.accounts.models import User
from apps.accounts.roles import ROLE_USER, RoleSyncError, sync_roles
from apps.accounts.services import (
    approve_user,
    ensure_member_role,
    reject_user,
    reset_approval,
)
from apps.notifications.models import AuditLog, Notification
from apps.testing import create_moderator, create_user


class ApprovalServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.actor = create_moderator("moderator@g.nsu.ru")

    def pending(self, email="pending@g.nsu.ru"):
        return create_user(email, approval_status=User.ApprovalStatus.PENDING)

    def test_approve_grants_role_notification_and_audit(self):
        user = self.pending()
        approve_user(user, actor=self.actor, note="Проверено")
        user.refresh_from_db()
        self.assertEqual(user.approval_status, User.ApprovalStatus.APPROVED)
        self.assertEqual(user.role_names, {ROLE_USER})
        self.assertEqual(user.approval_note, "Проверено")
        self.assertEqual(user.approval_reviewed_by, self.actor)
        self.assertIsNotNone(user.approval_reviewed_at)
        self.assertTrue(
            user.notifications.filter(
                type=Notification.Type.SYSTEM, title="Доступ одобрен"
            ).exists()
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action=AuditLog.Action.USER_APPROVED, object_id=str(user.pk)
            ).exists()
        )

    def test_approve_is_idempotent(self):
        user = self.pending()
        approve_user(user, actor=self.actor)
        approve_user(user, actor=self.actor)
        self.assertEqual(
            user.notifications.filter(title="Доступ одобрен").count(), 1
        )
        self.assertEqual(
            AuditLog.objects.filter(
                action=AuditLog.Action.USER_APPROVED, object_id=str(user.pk)
            ).count(),
            1,
        )

    def test_reject_keeps_account_active_and_stores_note(self):
        user = self.pending()
        reject_user(user, actor=self.actor, note="Не подтверждён студент")
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(user.approval_status, User.ApprovalStatus.REJECTED)
        self.assertEqual(user.approval_note, "Не подтверждён студент")
        self.assertEqual(user.approval_reviewed_by, self.actor)
        self.assertTrue(
            AuditLog.objects.filter(
                action=AuditLog.Action.USER_REJECTED, object_id=str(user.pk)
            ).exists()
        )

    def test_reset_returns_to_pending_and_clears_review(self):
        user = self.pending()
        approve_user(user, actor=self.actor, note="Одобрено")
        reset_approval(user, actor=self.actor)
        user.refresh_from_db()
        self.assertEqual(user.approval_status, User.ApprovalStatus.PENDING)
        self.assertEqual(user.approval_note, "")
        self.assertIsNone(user.approval_reviewed_by)
        self.assertIsNone(user.approval_reviewed_at)
        self.assertTrue(
            AuditLog.objects.filter(
                action=AuditLog.Action.USER_APPROVAL_RESET,
                object_id=str(user.pk),
            ).exists()
        )

    def test_ensure_member_role_requires_initialized_group(self):
        user = self.pending()
        Group.objects.filter(name=ROLE_USER).delete()
        with self.assertRaises(RoleSyncError):
            ensure_member_role(user)
