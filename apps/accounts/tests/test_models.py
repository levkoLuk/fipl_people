"""Тесты моделей пользователей, внешних аккаунтов и профилей."""

from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.accounts.models import ExternalAccount, Profile, ProfileLink, User
from apps.testing import create_moderator, create_student


class UserModelTests(TestCase):
    def test_email_is_unique(self):
        User.objects.create_user(email="dup@g.nsu.ru")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(email="dup@g.nsu.ru")

    def test_username_field_is_replaced_by_email(self):
        self.assertEqual(User.USERNAME_FIELD, "email")
        self.assertNotIn("username", {field.name for field in User._meta.get_fields()})

    def test_user_without_password_has_unusable_password(self):
        user = User.objects.create_user(email="nopass@g.nsu.ru")
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.password.startswith("!"))

    def test_password_is_hashed_when_provided(self):
        user = User.objects.create_user(email="staff@g.nsu.ru", password="secret-pass-123")
        self.assertTrue(user.has_usable_password())
        self.assertNotEqual(user.password, "secret-pass-123")

    def test_default_flags(self):
        user = User.objects.create_user(email="flags@g.nsu.ru")
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_approval_defaults_to_approved_and_grants_access(self):
        user = User.objects.create_user(email="approval@g.nsu.ru")
        self.assertEqual(user.approval_status, User.ApprovalStatus.APPROVED)
        self.assertTrue(user.is_approved)
        self.assertTrue(user.has_community_access)

    def test_pending_and_rejected_have_no_community_access(self):
        for status in (User.ApprovalStatus.PENDING, User.ApprovalStatus.REJECTED):
            with self.subTest(status=status):
                user = User.objects.create_user(
                    email=f"{status}@g.nsu.ru", approval_status=status
                )
                self.assertFalse(user.is_approved)
                self.assertFalse(user.has_community_access)

    def test_staff_bypasses_approval_status(self):
        user = User.objects.create_user(
            email="staff-pending@g.nsu.ru",
            approval_status=User.ApprovalStatus.PENDING,
            is_staff=True,
        )
        self.assertFalse(user.is_approved)
        self.assertTrue(user.has_community_access)

    def test_block_and_unblock(self):
        user = create_student()
        user.block()
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        user.unblock()
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_role_helpers(self):
        user = create_moderator()
        self.assertTrue(user.has_role("MODERATOR"))
        self.assertFalse(user.has_role("ADMIN"))
        self.assertEqual(user.role_names, {"MODERATOR"})

    def test_superuser_requires_password(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(email="root@g.nsu.ru")

    def test_superuser_can_be_created(self):
        user = User.objects.create_superuser(email="root@g.nsu.ru", password="root-pass-123")
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)


class ProfileTests(TestCase):
    def test_profile_created_automatically(self):
        user = User.objects.create_user(email="auto@g.nsu.ru")
        self.assertTrue(Profile.objects.filter(user=user).exists())

    def test_profile_creation_is_idempotent(self):
        user = User.objects.create_user(email="idem@g.nsu.ru")
        user.save()  # повторное сохранение не создаёт второй профиль
        self.assertEqual(Profile.objects.filter(user=user).count(), 1)

    def test_duplicate_profile_is_forbidden(self):
        user = User.objects.create_user(email="dup-profile@g.nsu.ru")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Profile.objects.create(user=user)

    def test_profile_defaults(self):
        user = User.objects.create_user(email="defaults@g.nsu.ru")
        profile = user.profile
        self.assertTrue(profile.is_public)
        self.assertEqual(profile.display_name, "")
        self.assertIsNotNone(profile.created_at)
        self.assertIsNotNone(profile.updated_at)

    def test_profile_str_falls_back_to_email(self):
        user = User.objects.create_user(email="str@g.nsu.ru")
        self.assertEqual(str(user.profile), "str@g.nsu.ru")
        user.profile.display_name = "Анна"
        self.assertEqual(str(user.profile), "Анна")


class ProfileLinkTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="links@g.nsu.ru")
        self.profile = self.user.profile

    def test_public_links_only(self):
        ProfileLink.objects.create(profile=self.profile, title="GitHub", url="https://github.com/a")
        ProfileLink.objects.create(
            profile=self.profile, title="Личное", url="https://example.com", is_public=False
        )
        self.assertEqual(self.profile.links.count(), 2)
        self.assertEqual(self.profile.public_links.count(), 1)

    def test_links_deleted_with_profile(self):
        ProfileLink.objects.create(profile=self.profile, title="Сайт", url="https://example.com")
        profile_id = self.profile.pk
        self.user.delete()
        self.assertFalse(ProfileLink.objects.filter(profile_id=profile_id).exists())


class ExternalAccountTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="google@g.nsu.ru")

    def test_provider_uid_is_unique_per_provider(self):
        ExternalAccount.objects.create(
            user=self.user, provider="google", provider_uid="uid-1", email_verified=True
        )
        other = User.objects.create_user(email="other@g.nsu.ru")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ExternalAccount.objects.create(
                    user=other, provider="google", provider_uid="uid-1"
                )

    def test_same_uid_allowed_for_different_providers(self):
        ExternalAccount.objects.create(user=self.user, provider="google", provider_uid="uid-2")
        ExternalAccount.objects.create(user=self.user, provider="github", provider_uid="uid-2")
        self.assertEqual(self.user.external_accounts.count(), 2)

    def test_no_oauth_secrets_are_stored(self):
        forbidden = {
            "access_token",
            "refresh_token",
            "id_token",
            "token",
            "client_secret",
            "password",
        }
        field_names = {field.name for field in ExternalAccount._meta.get_fields()}
        self.assertFalse(forbidden & field_names)

    def test_accounts_deleted_with_user(self):
        ExternalAccount.objects.create(user=self.user, provider="google", provider_uid="uid-3")
        self.user.delete()
        self.assertFalse(ExternalAccount.objects.filter(provider_uid="uid-3").exists())
