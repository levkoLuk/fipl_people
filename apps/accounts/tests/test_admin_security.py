"""Тесты разграничения полномочий в административной панели.

Проверяется, что скрытие полей в интерфейсе подкреплено серверными
проверками: подмена HTTP-запроса не позволяет повысить привилегии.
"""

from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import ROLE_ADMIN, ROLE_MODERATOR, ROLE_USER, sync_roles
from apps.notifications.models import AuditLog
from apps.testing import create_admin, create_student


class AdminPrivilegeEscalationTests(TestCase):
    """Обычный ADMIN не может стать суперпользователем и менять группы."""

    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.root = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )
        cls.admin = create_admin("admin@g.nsu.ru")
        cls.admin.set_password("admin-pass-123")
        cls.admin.is_staff = True
        cls.admin.save(update_fields=["password", "is_staff"])
        cls.student = create_student("student@g.nsu.ru")

    def setUp(self):
        self.client.force_login(self.admin)

    def _change_url(self, user: User) -> str:
        return reverse("admin:accounts_user_change", args=[user.pk])

    @staticmethod
    def _role_pks(*names: str) -> list[int]:
        return list(Group.objects.filter(name__in=names).values_list("pk", flat=True))

    def _change_payload(self, user: User, **overrides) -> dict:
        payload = {
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "is_active": "on" if user.is_active else "",
            "roles": [],
        }
        payload.update(overrides)
        return payload

    # --- is_superuser / is_staff -------------------------------------

    def test_admin_cannot_self_assign_superuser_via_form(self):
        response = self.client.post(
            self._change_url(self.admin),
            self._change_payload(self.admin, is_superuser="on", is_staff="on"),
        )
        self.assertEqual(response.status_code, 302)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_superuser)

    def test_superuser_only_fields_are_not_rendered_for_admin(self):
        response = self.client.get(self._change_url(self.student))
        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        for field_name in ("is_superuser", "is_staff", "groups", "user_permissions"):
            self.assertNotIn(field_name, form.fields)
        self.assertIn("roles", form.fields)

    def test_admin_can_promote_to_admin_role(self):
        response = self.client.post(
            self._change_url(self.student),
            self._change_payload(self.student, roles=self._role_pks(ROLE_ADMIN)),
        )
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.role_names, {ROLE_ADMIN})

    def test_admin_can_demote_to_user_role(self):
        self.client.post(
            self._change_url(self.student),
            self._change_payload(self.student, roles=self._role_pks(ROLE_USER)),
        )
        self.student.refresh_from_db()
        self.assertEqual(self.student.role_names, {ROLE_USER})

    def test_admin_cannot_change_non_system_groups(self):
        custom_group = Group.objects.create(name="CUSTOM")
        self.student.groups.add(custom_group)
        self.client.post(
            self._change_url(self.student),
            self._change_payload(self.student, roles=self._role_pks(ROLE_MODERATOR)),
        )
        self.student.refresh_from_db()
        # Нештатная группа сохранена, штатная роль изменена.
        self.assertEqual(self.student.role_names, {ROLE_MODERATOR, "CUSTOM"})

    # --- суперпользователи как объекты -------------------------------

    def test_admin_cannot_edit_superuser(self):
        response = self.client.get(self._change_url(self.root))
        # Страница открывается только для просмотра: кнопки сохранения нет.
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="_save"')

    def test_admin_cannot_change_superuser_status_via_post(self):
        response = self.client.post(
            self._change_url(self.root),
            self._change_payload(self.root, is_active=""),
        )
        self.assertEqual(response.status_code, 403)
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active)

    def test_admin_cannot_delete_superuser(self):
        url = reverse("admin:accounts_user_delete", args=[self.root.pk])
        response = self.client.post(url, {"post": "yes"})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.root.pk).exists())

    def test_admin_cannot_reset_other_user_password(self):
        url = reverse("admin:auth_user_password_change", args=[self.student.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 403)

    def test_admin_can_change_own_password(self):
        url = reverse("admin:auth_user_password_change", args=[self.admin.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_superuser_can_reset_user_password(self):
        self.client.force_login(self.root)
        url = reverse("admin:auth_user_password_change", args=[self.student.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    # --- группы и разрешения -----------------------------------------

    def test_admin_cannot_change_group_permissions(self):
        group = Group.objects.get(name=ROLE_USER)
        before = set(group.permissions.values_list("pk", flat=True))
        url = reverse("admin:auth_group_change", args=[group.pk])
        # Страница открывается только для чтения…
        self.assertEqual(self.client.get(url).status_code, 200)
        # …а сохранение изменений запрещено.
        all_permissions = list(Permission.objects.values_list("pk", flat=True))
        response = self.client.post(
            url, {"name": group.name, "permissions": all_permissions}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            set(Group.objects.get(pk=group.pk).permissions.values_list("pk", flat=True)),
            before,
        )

    def test_admin_cannot_add_group(self):
        response = self.client.get(reverse("admin:auth_group_add"))
        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_delete_group(self):
        group = Group.objects.get(name=ROLE_MODERATOR)
        url = reverse("admin:auth_group_delete", args=[group.pk])
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(Group.objects.filter(pk=group.pk).exists())

    def test_admin_can_view_groups(self):
        response = self.client.get(reverse("admin:auth_group_changelist"))
        self.assertEqual(response.status_code, 200)

    def test_admin_has_no_group_management_permission(self):
        self.assertFalse(self.admin.has_perm("auth.change_group"))
        self.assertFalse(self.admin.has_perm("auth.add_group"))
        self.assertTrue(self.admin.has_perm("auth.view_group"))

    # --- внешние аккаунты --------------------------------------------

    def test_admin_cannot_link_external_accounts(self):
        response = self.client.get(reverse("admin:accounts_externalaccount_add"))
        self.assertEqual(response.status_code, 403)

    # --- суперпользователь сохраняет полный доступ --------------------

    def test_superuser_full_access(self):
        self.client.force_login(self.root)
        self.assertEqual(self.client.get(self._change_url(self.root)).status_code, 200)
        self.assertEqual(
            self.client.get(reverse("admin:auth_group_add")).status_code, 200
        )
        form = self.client.get(self._change_url(self.student)).context[
            "adminform"
        ].form
        self.assertIn("is_superuser", form.fields)
        self.assertIn("groups", form.fields)

    def test_superuser_can_assign_superuser(self):
        self.client.force_login(self.root)
        payload = self._change_payload(self.student, is_superuser="on", is_staff="on")
        payload["groups"] = []
        payload["user_permissions"] = []
        response = self.client.post(self._change_url(self.student), payload)
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_superuser)

    def test_superuser_can_change_group_permissions(self):
        self.client.force_login(self.root)
        group = Group.objects.get(name=ROLE_USER)
        url = reverse("admin:auth_group_change", args=[group.pk])
        self.assertEqual(self.client.get(url).status_code, 200)


class AdminAuditTests(TestCase):
    """Изменения ролей и блокировка фиксируются в журнале действий."""

    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.root = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )
        cls.admin = create_admin("admin@g.nsu.ru")
        cls.student = create_student("student@g.nsu.ru")

    def setUp(self):
        self.client.force_login(self.root)

    def test_role_assignment_is_audited(self):
        from apps.notifications.models import AuditLog

        url = reverse("admin:accounts_user_change", args=[self.student.pk])
        payload = {
            "email": self.student.email,
            "first_name": "",
            "last_name": "",
            "is_active": "on",
            "is_staff": "",
            "is_superuser": "",
            "groups": [Group.objects.get(name=ROLE_MODERATOR).pk],
            "user_permissions": [],
            "last_login_0": "",
            "last_login_1": "",
            "date_joined_0": "",
            "date_joined_1": "",
        }
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            AuditLog.objects.filter(
                action=AuditLog.Action.ROLE_CHANGED, object_id=str(self.student.pk)
            ).exists()
        )

    def test_blocking_is_audited(self):
        from apps.notifications.models import AuditLog

        url = reverse("admin:accounts_user_change", args=[self.student.pk])
        payload = {
            "email": self.student.email,
            "first_name": "",
            "last_name": "",
            "is_active": "",  # снятый флаг = блокировка
            "is_staff": "",
            "is_superuser": "",
            "groups": [],
            "user_permissions": [],
        }
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertFalse(self.student.is_active)
        self.assertTrue(
            AuditLog.objects.filter(action=AuditLog.Action.USER_BLOCKED).exists()
        )


class UserApprovalAdminTests(TestCase):
    """Администратор может одобрять новых пользователей из списка."""

    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.admin = create_admin("approver@g.nsu.ru")
        cls.admin.is_staff = True
        cls.admin.save(update_fields=["is_staff"])
        cls.pending = User.objects.create_user(
            email="pending@g.nsu.ru",
            is_approved=False,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def test_admin_can_approve_user_from_changelist(self):
        response = self.client.post(
            reverse("admin:accounts_user_changelist"),
            {
                "action": "approve_selected",
                "_selected_action": [str(self.pending.pk)],
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.pending.refresh_from_db()
        self.assertTrue(self.pending.is_approved)
        self.assertTrue(
            AuditLog.objects.filter(
                action=AuditLog.Action.USER_APPROVED,
                object_id=str(self.pending.pk),
            ).exists()
        )

    def test_admin_sees_approval_field(self):
        response = self.client.get(
            reverse("admin:accounts_user_change", args=[self.pending.pk])
        )

        self.assertEqual(response.status_code, 200)
        form = response.context["adminform"].form
        self.assertIn("is_approved", form.fields)


class PermissionModelTests(TestCase):
    """Служебные разрешения не выданы ролям напрямую."""

    def test_admin_role_not_granted_permission_model_write(self):
        sync_roles()
        admin = create_admin("admin2@g.nsu.ru")
        admin.groups.add(Group.objects.get(name=ROLE_ADMIN))
        self.assertTrue(admin.has_perm("auth.view_permission"))
        self.assertFalse(admin.has_perm("auth.add_permission"))
        self.assertFalse(admin.has_perm("auth.change_permission"))
        self.assertFalse(admin.has_perm("auth.delete_permission"))

    def test_permissions_exist_for_group_model(self):
        self.assertTrue(
            Permission.objects.filter(
                content_type__app_label="auth", codename="change_group"
            ).exists()
        )
