"""Тесты ролевой модели на штатных группах и разрешениях Django."""

from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase

from apps.accounts.roles import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_PERMISSIONS,
    ROLE_USER,
    resolve_permissions,
    sync_roles,
)
from apps.testing import create_admin, create_moderator, create_student


class RoleSyncTests(TestCase):
    def test_creates_three_groups(self):
        sync_roles()
        self.assertEqual(
            set(Group.objects.filter(name__in=[ROLE_USER, ROLE_MODERATOR, ROLE_ADMIN]).values_list("name", flat=True)),
            {ROLE_USER, ROLE_MODERATOR, ROLE_ADMIN},
        )

    def test_assigns_expected_permissions(self):
        sync_roles()
        user_group = Group.objects.get(name=ROLE_USER)
        expected = {
            f"{permission.content_type.app_label}.{permission.codename}"
            for permission in resolve_permissions(ROLE_PERMISSIONS[ROLE_USER])
        }
        actual = {
            f"{permission.content_type.app_label}.{permission.codename}"
            for permission in user_group.permissions.all()
        }
        self.assertEqual(actual, expected)
        self.assertIn("content.add_article", actual)
        self.assertIn("moderation.add_report", actual)
        self.assertNotIn("catalog.add_discipline", actual)

    def test_role_inheritance(self):
        sync_roles()
        user_permissions = set(Group.objects.get(name=ROLE_USER).permissions.values_list("pk", flat=True))
        moderator_permissions = set(
            Group.objects.get(name=ROLE_MODERATOR).permissions.values_list("pk", flat=True)
        )
        admin_permissions = set(
            Group.objects.get(name=ROLE_ADMIN).permissions.values_list("pk", flat=True)
        )
        self.assertTrue(user_permissions < moderator_permissions)
        self.assertTrue(moderator_permissions < admin_permissions)
        moderator_codenames = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in resolve_permissions(ROLE_PERMISSIONS[ROLE_MODERATOR])
        }
        self.assertIn("content.change_articleversion", moderator_codenames)

    def test_sync_is_idempotent(self):
        sync_roles()
        counts = {
            name: Group.objects.get(name=name).permissions.count()
            for name in (ROLE_USER, ROLE_MODERATOR, ROLE_ADMIN)
        }
        sync_roles()
        sync_roles()
        self.assertEqual(Group.objects.count(), 3)
        self.assertEqual(
            {
                name: Group.objects.get(name=name).permissions.count()
                for name in (ROLE_USER, ROLE_MODERATOR, ROLE_ADMIN)
            },
            counts,
        )

    def test_sync_does_not_assign_roles_to_users(self):
        user = create_student()
        sync_roles()
        user.refresh_from_db()
        # Группа USER появилась при создании пользователя, но sync_roles
        # не повышает права и не назначает новые роли.
        self.assertEqual(user.role_names, {ROLE_USER})
        self.assertFalse(user.has_role(ROLE_ADMIN, ROLE_MODERATOR))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_admin_group_is_not_superuser(self):
        admin = create_admin()
        self.assertTrue(admin.has_role(ROLE_ADMIN))
        self.assertFalse(admin.is_superuser)
        self.assertFalse(admin.is_staff)

    def test_dry_run_changes_nothing(self):
        sync_roles(dry_run=True)
        self.assertFalse(Group.objects.filter(name=ROLE_USER).exists())

    def test_prune_removes_extra_permissions(self):
        sync_roles()
        group = Group.objects.get(name=ROLE_USER)
        extra = resolve_permissions({"catalog": ("add_discipline",)})[0]
        group.permissions.add(extra)
        self.assertTrue(group.permissions.filter(pk=extra.pk).exists())
        sync_roles()
        self.assertFalse(Group.objects.get(name=ROLE_USER).permissions.filter(pk=extra.pk).exists())

    def test_no_prune_keeps_extra_permissions(self):
        sync_roles()
        group = Group.objects.get(name=ROLE_USER)
        extra = resolve_permissions({"catalog": ("add_discipline",)})[0]
        group.permissions.add(extra)
        sync_roles(prune=False)
        self.assertTrue(Group.objects.get(name=ROLE_USER).permissions.filter(pk=extra.pk).exists())

    def test_management_command(self):
        out = StringIO()
        call_command("init_roles", stdout=out)
        output = out.getvalue()
        self.assertIn("USER", output)
        self.assertIn("ADMIN", output)
        self.assertTrue(Group.objects.filter(name=ROLE_ADMIN).exists())


class PermissionCoverageTests(TestCase):
    def test_moderator_can_moderate_content(self):
        permissions = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in resolve_permissions(ROLE_PERMISSIONS[ROLE_MODERATOR])
        }
        self.assertIn("content.change_articleversion", permissions)
        self.assertIn("content.change_comment", permissions)
        self.assertIn("moderation.change_report", permissions)
        self.assertIn("moderation.view_moderationevent", permissions)

    def test_admin_manages_catalog_and_users(self):
        permissions = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in resolve_permissions(ROLE_PERMISSIONS[ROLE_ADMIN])
        }
        for codename in (
            "catalog.add_discipline",
            "catalog.change_semester",
            "catalog.delete_materialtype",
            "accounts.change_user",
            "auth.view_group",
            "notifications.view_auditlog",
        ):
            self.assertIn(codename, permissions)

    def test_admin_cannot_manage_group_permissions(self):
        """Управление группами — прерогатива суперпользователя Django."""
        permissions = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in resolve_permissions(ROLE_PERMISSIONS[ROLE_ADMIN])
        }
        for codename in (
            "auth.add_group",
            "auth.change_group",
            "auth.delete_group",
        ):
            self.assertNotIn(codename, permissions)
        self.assertIn("auth.view_group", permissions)

    def test_no_role_has_group_management_permissions(self):
        for role_name, mapping in ROLE_PERMISSIONS.items():
            with self.subTest(role=role_name):
                permissions = {
                    f"{p.content_type.app_label}.{p.codename}"
                    for p in resolve_permissions(mapping)
                }
                self.assertFalse(
                    permissions
                    & {"auth.add_group", "auth.change_group", "auth.delete_group"}
                )

    def test_moderator_can_approve_users_but_not_edit_them(self):
        permissions = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in resolve_permissions(ROLE_PERMISSIONS[ROLE_MODERATOR])
        }
        self.assertIn("accounts.view_user", permissions)
        self.assertIn("accounts.approve_user", permissions)
        self.assertNotIn("accounts.change_user", permissions)

    def test_user_cannot_manage_catalog(self):
        permissions = {
            f"{p.content_type.app_label}.{p.codename}"
            for p in resolve_permissions(ROLE_PERMISSIONS[ROLE_USER])
        }
        self.assertNotIn("catalog.add_discipline", permissions)
        self.assertNotIn("accounts.change_user", permissions)
        self.assertNotIn("notifications.view_auditlog", permissions)

    def test_moderator_has_no_catalog_rights(self):
        moderator = create_moderator()
        sync_roles()
        moderator.groups.add(Group.objects.get(name=ROLE_MODERATOR))
        self.assertFalse(moderator.has_perm("catalog.add_discipline"))
        self.assertTrue(moderator.has_perm("content.change_articleversion"))
