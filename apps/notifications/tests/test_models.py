"""Тесты уведомлений и журнала действий."""

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.notifications.models import AuditLog, Notification
from apps.notifications.services import record_audit
from apps.testing import create_moderator, create_student


class NotificationTests(TestCase):
    def setUp(self):
        self.user = create_student()

    def test_default_is_unread(self):
        notification = Notification.objects.create(
            user=self.user,
            type=Notification.Type.SYSTEM,
            title="Добро пожаловать",
            message="Текст",
        )
        self.assertFalse(notification.is_read)
        self.assertIsNone(notification.read_at)

    def test_read_requires_date(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Notification.objects.create(
                    user=self.user,
                    type=Notification.Type.SYSTEM,
                    title="Заголовок",
                    is_read=True,
                )

    def test_unread_cannot_have_date(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Notification.objects.create(
                    user=self.user,
                    type=Notification.Type.SYSTEM,
                    title="Заголовок",
                    is_read=False,
                    read_at=timezone.now(),
                )

    def test_mark_read(self):
        notification = Notification.objects.create(
            user=self.user, type=Notification.Type.ARTICLE_PUBLISHED, title="Опубликовано"
        )
        notification.mark_read()
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertIsNotNone(notification.read_at)

    def test_mark_read_is_idempotent(self):
        notification = Notification.objects.create(
            user=self.user, type=Notification.Type.SYSTEM, title="Заголовок"
        )
        notification.mark_read()
        first_read_at = notification.read_at
        notification.mark_read()
        self.assertEqual(notification.read_at, first_read_at)

    def test_notifications_deleted_with_user(self):
        Notification.objects.create(
            user=self.user, type=Notification.Type.SYSTEM, title="Заголовок"
        )
        self.user.delete()
        self.assertEqual(Notification.objects.count(), 0)

    def test_link_is_optional(self):
        notification = Notification.objects.create(
            user=self.user, type=Notification.Type.SYSTEM, title="Заголовок"
        )
        self.assertEqual(notification.link, "")


class AuditLogTests(TestCase):
    def setUp(self):
        self.moderator = create_moderator()

    def test_record_audit_with_object(self):
        user = create_student("target@g.nsu.ru")
        entry = record_audit(
            actor=self.moderator,
            action=AuditLog.Action.ROLE_CHANGED,
            obj=user,
            details={"roles": ["USER"]},
        )
        self.assertEqual(entry.object_type, "accounts.user")
        self.assertEqual(entry.object_id, str(user.pk))
        self.assertEqual(entry.details, {"roles": ["USER"]})
        self.assertEqual(entry.actor, self.moderator)

    def test_record_audit_without_actor(self):
        entry = record_audit(
            actor=None,
            action=AuditLog.Action.SETTINGS_CHANGED,
            object_type="config.settings",
            object_id="",
            details={"key": "value"},
        )
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.object_type, "config.settings")

    def test_anonymous_actor_becomes_null(self):
        class Anonymous:
            pk = None

        entry = record_audit(actor=Anonymous(), action=AuditLog.Action.OTHER)
        self.assertIsNone(entry.actor)

    def test_audit_survives_actor_deletion(self):
        user = create_student("deleted@g.nsu.ru")
        record_audit(actor=user, action=AuditLog.Action.USER_BLOCKED, obj=user)
        user.delete()
        entry = AuditLog.objects.get()
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.action, AuditLog.Action.USER_BLOCKED)

    def test_target_label(self):
        entry = record_audit(
            actor=self.moderator,
            action=AuditLog.Action.CATALOG_CHANGED,
            object_type="catalog.discipline",
            object_id=15,
        )
        self.assertEqual(entry.target_label, "catalog.discipline#15")

    def test_details_default_is_dict(self):
        entry = AuditLog.objects.create(action=AuditLog.Action.OTHER)
        self.assertEqual(entry.details, {})
