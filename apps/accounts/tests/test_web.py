from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import rsa
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from jose import jwt
from jose.utils import long_to_base64
from PIL import Image

from apps.accounts.google import LOGIN_SESSION_KEY
from apps.accounts.models import ExternalAccount, User
from apps.accounts.roles import ROLE_USER, sync_roles
from apps.accounts.services import approve_user
from apps.testing import create_admin, create_catalog, create_student, create_user

@override_settings(GOOGLE_OAUTH_CLIENT_ID="test-client", GOOGLE_OAUTH_CLIENT_SECRET="test-secret")
class GoogleLoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        public_key, cls.private_key = rsa.newkeys(2048)
        cls.keys = {"keys": [{
            "kty": "RSA",
            "kid": "test-key",
            "use": "sig",
            "n": long_to_base64(public_key.n).decode("ascii"),
            "e": long_to_base64(public_key.e).decode("ascii"),
        }]}

    def start(self, next_url=""):
        response = self.client.post(reverse("accounts:google_start"), {"next": next_url})
        self.assertEqual(response.status_code, 302)
        authorize_url = urlsplit(response.url)
        self.assertEqual(authorize_url.hostname, "accounts.google.com")
        query = parse_qs(authorize_url.query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["hd"], ["g.nsu.ru"])
        return self.client.session[LOGIN_SESSION_KEY]

    def callback(self, flow, **claim_overrides):
        now = timezone.now()
        claims = {
            "sub": "test-google-user",
            "email": "student@g.nsu.ru",
            "email_verified": True,
            "hd": "g.nsu.ru",
            "aud": "test-client",
            "iss": "https://accounts.google.com",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "nonce": flow["nonce"],
        }
        claims.update(claim_overrides)
        token = jwt.encode(claims, self.private_key.save_pkcs1(), algorithm="RS256", headers={"kid": "test-key"})
        with patch("apps.accounts.google.OAuth2Session.fetch_token", return_value={"id_token": token}) as exchange:
            with patch("apps.accounts.google.requests.get") as get_keys:
                get_keys.return_value.json.return_value = self.keys
                response = self.client.get(reverse("accounts:google_callback"), {"state": flow["state"], "code": "test-code"})
        self.assertEqual(exchange.call_args.kwargs["code_verifier"], flow["verifier"])
        return response

    def test_domain_account_is_created_and_linked_once(self):
        landing = reverse("accounts:profile_edit")
        self.assertRedirects(
            self.callback(self.start(landing)),
            reverse("accounts:pending"),
            fetch_redirect_response=False,
        )
        user = User.objects.get(email="student@g.nsu.ru")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(user.approval_status, User.ApprovalStatus.PENDING)
        self.assertEqual(user.role_names, set())
        self.assertTrue(user.external_accounts.get().email_verified)
        self.assertRedirects(
            self.client.get(reverse("accounts:dashboard")),
            reverse("accounts:pending"),
            fetch_redirect_response=False,
        )
        approve_user(user)
        user.refresh_from_db()
        self.assertEqual(user.role_names, {ROLE_USER})
        self.client.post(reverse("accounts:logout"))
        self.assertRedirects(
            self.callback(self.start(landing)), landing, fetch_redirect_response=False,
        )
        self.client.post(reverse("accounts:logout"))
        self.assertRedirects(
            self.callback(self.start("https://example.invalid/")), reverse("accounts:dashboard"), fetch_redirect_response=False,
        )
        self.assertEqual(ExternalAccount.objects.filter(user=user).count(), 1)

    def test_google_login_returns_to_the_material_form_for_the_selected_tab(self):
        semester, discipline, _, material_type = create_catalog(semester_number=5, discipline_name="Базы данных")
        landing = reverse(
            "catalog:semester_discipline", args=[semester.number, discipline.slug],
            query={"type": material_type.slug, "upload": "1"},
        )
        login = self.client.get(reverse("accounts:login"), {"next": landing})
        self.assertContains(login, f'name="next" value="{escape(landing)}"')
        self.assertRedirects(
            self.callback(self.start(landing)),
            reverse("accounts:pending"),
            fetch_redirect_response=False,
        )
        approve_user(User.objects.get(email="student@g.nsu.ru"))
        self.client.post(reverse("accounts:logout"))
        self.assertRedirects(self.callback(self.start(landing)), landing)
        self.assertContains(self.client.get(landing), '<details class="material-upload" open>')

    def test_unverified_or_outside_domain_identity_is_rejected(self):
        for claims in ({"email_verified": False}, {"email": "outside@example.org"}, {"hd": ""}, {"nonce": "wrong"}, {"aud": "another-client"}):
            with self.subTest(claims=claims):
                self.assertRedirects(self.callback(self.start(), **claims), reverse("accounts:login"))
                self.assertFalse(ExternalAccount.objects.exists())
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_bad_state_is_rejected_before_contacting_google(self):
        self.start()
        with patch("apps.accounts.google.OAuth2Session.fetch_token") as exchange:
            response = self.client.get(reverse("accounts:google_callback"), {"state": "wrong", "code": "test-code"})
        self.assertRedirects(response, reverse("accounts:login"))
        exchange.assert_not_called()

    def test_linked_address_cannot_be_reassigned_to_another_google_identity(self):
        user = create_student()
        ExternalAccount.objects.create(user=user, provider_uid="original-google-user", email_verified=True)
        self.assertRedirects(self.callback(self.start()), reverse("accounts:login"))
        self.assertEqual(user.external_accounts.get().provider_uid, "original-google-user")

    def test_blocked_account_cannot_sign_in_with_its_linked_identity(self):
        user = create_student(is_active=False)
        ExternalAccount.objects.create(user=user, provider_uid="test-google-user", email_verified=True)
        response = self.callback(self.start())
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertContains(self.client.get(response.url), "Учётная запись заблокирована.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_rejected_account_can_sign_in_and_sees_rejected_page(self):
        user = create_user(
            "student@g.nsu.ru", approval_status=User.ApprovalStatus.REJECTED
        )
        ExternalAccount.objects.create(
            user=user, provider_uid="test-google-user", email_verified=True
        )
        self.assertRedirects(
            self.callback(self.start()),
            reverse("accounts:approval_rejected"),
            fetch_redirect_response=False,
        )
        self.assertContains(self.client.get(reverse("accounts:approval_rejected")), "Заявка отклонена")

    def test_admin_can_prepare_a_domain_account_for_its_first_google_login(self):
        admin = create_admin(is_staff=True)
        self.client.force_login(admin)
        add = reverse("admin:accounts_user_add")
        self.assertContains(self.client.get(add), 'name="email"')
        self.assertEqual(self.client.post(add, {"email": "student@g.nsu.ru"}).status_code, 302)
        member = User.objects.get(email="student@g.nsu.ru")
        self.assertFalse(member.is_staff)
        self.assertFalse(member.has_usable_password())
        self.client.post(reverse("accounts:logout"))
        self.assertRedirects(self.callback(self.start()), reverse("accounts:dashboard"))
        self.assertEqual(member.external_accounts.get().provider_uid, "test-google-user")


class ProfileWebTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.member = create_student()

    def test_profile_editor_and_guest_directory_respect_visibility(self):
        self.client.force_login(self.member)
        url = reverse("accounts:profile_edit")
        self.assertContains(self.client.get(url), 'type="file"')
        image = BytesIO()
        Image.new("RGB", (4, 4)).save(image, format="PNG")
        data = {
            "display_name": "Алёна Лингвист",
            "bio": "Работаю с корпусами.",
            "is_public": "on",
            "links-TOTAL_FORMS": "1",
            "links-INITIAL_FORMS": "0",
            "links-0-title": "Личная ссылка",
            "links-0-url": "https://example.org/private/",
        }
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            data["avatar"] = SimpleUploadedFile("profile.png", image.getvalue(), content_type="image/png")
            response = self.client.post(url, data)
            self.assertRedirects(response, reverse("accounts:dashboard"))
            self.assertContains(self.client.get(url), "Удалить аватар")
            self.client.logout()
            person_url = reverse("accounts:profile", args=[self.member.profile.pk])
            avatar_url = reverse("accounts:avatar", args=[self.member.profile.pk])
            self.assertContains(self.client.get(reverse("accounts:people"), {"q": "АЛЁНА"}), "Алёна Лингвист")
            page = self.client.get(person_url)
            self.assertContains(page, "Работаю с корпусами")
            self.assertNotContains(page, self.member.email)
            self.assertNotContains(page, "example.org/private/")
            response = self.client.get(avatar_url)
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertEqual(b"".join(response.streaming_content), image.getvalue())

            profile = self.member.profile
            profile.is_public = False
            profile.save(update_fields=["is_public"])
            self.assertEqual(self.client.get(person_url).status_code, 404)
            self.assertEqual(self.client.get(avatar_url).status_code, 404)

    def test_pending_and_rejected_profiles_are_not_public(self):
        for email, status in (
            ("pending-profile@g.nsu.ru", User.ApprovalStatus.PENDING),
            ("rejected-profile@g.nsu.ru", User.ApprovalStatus.REJECTED),
        ):
            with self.subTest(status=status):
                user = create_user(email, approval_status=status)
                user.profile.display_name = f"Скрытый {status}"
                user.profile.save(update_fields=["display_name"])
                page = self.client.get(reverse("accounts:people"), {"q": "СКРЫТЫЙ"})
                self.assertNotContains(page, user.profile.display_name)
                self.assertEqual(
                    self.client.get(
                        reverse("accounts:profile", args=[user.profile.pk])
                    ).status_code,
                    404,
                )
