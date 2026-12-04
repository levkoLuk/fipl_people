"""Тесты входа через Google OpenID Connect."""

from unittest import mock

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpResponseRedirect
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.checks import google_oauth_checks
from apps.accounts.models import ExternalAccount, User
from apps.accounts.oauth_service import GoogleAuthError, resolve_google_user


def google_claims(**overrides):
    """Возвращает минимальный набор проверенных claims Google."""
    claims = {
        "sub": "google-sub-1",
        "email": "Student@G.NSU.RU",
        "email_verified": True,
        "name": "Студент",
    }
    claims.update(overrides)
    return claims


def fake_oauth_client():
    """Создаёт подменный клиент Authlib без сетевых вызовов."""
    client = mock.Mock()
    client.google.authorize_redirect.return_value = HttpResponseRedirect("/google")
    client.google.authorize_access_token.return_value = {
        "userinfo": google_claims()
    }
    return client


class ResolveGoogleUserTests(TestCase):
    def test_first_login_creates_pending_user_and_external_account(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims())

        user = User.objects.get(email="student@g.nsu.ru")
        self.assertFalse(user.is_approved)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(hasattr(user, "profile"))

        external = ExternalAccount.objects.get(
            provider=ExternalAccount.Provider.GOOGLE,
            provider_uid="google-sub-1",
        )
        self.assertEqual(external.user, user)
        self.assertTrue(external.email_verified)

    def test_repeated_login_reuses_existing_account(self):
        existing = User.objects.create_user(email="student@g.nsu.ru")
        first = resolve_google_user(google_claims())
        second = resolve_google_user(google_claims())

        self.assertEqual(first.pk, existing.pk)
        self.assertEqual(second.pk, existing.pk)
        self.assertEqual(ExternalAccount.objects.count(), 1)
        self.assertEqual(User.objects.count(), 1)

    def test_pending_user_can_login_after_approval(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims())

        user = User.objects.get(email="student@g.nsu.ru")
        user.approve()

        resolved = resolve_google_user(google_claims())
        self.assertEqual(resolved.pk, user.pk)

    def test_existing_user_is_linked_by_email(self):
        existing = User.objects.create_user(email="student@g.nsu.ru")

        resolved = resolve_google_user(google_claims())

        self.assertEqual(resolved.pk, existing.pk)
        self.assertEqual(ExternalAccount.objects.get().user, existing)

    def test_second_google_identity_for_same_user_is_rejected(self):
        user = User.objects.create_user(email="student@g.nsu.ru")
        ExternalAccount.objects.create(
            user=user,
            provider=ExternalAccount.Provider.GOOGLE,
            provider_uid="old-sub",
            email_verified=True,
        )

        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(sub="new-sub"))

        self.assertEqual(ExternalAccount.objects.filter(user=user).count(), 1)

    def test_second_external_account_for_same_provider_is_rejected_by_database(self):
        user = User.objects.create_user(email="student@g.nsu.ru")
        ExternalAccount.objects.create(
            user=user,
            provider=ExternalAccount.Provider.GOOGLE,
            provider_uid="one",
            email_verified=True,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ExternalAccount.objects.create(
                    user=user,
                    provider=ExternalAccount.Provider.GOOGLE,
                    provider_uid="two",
                    email_verified=True,
                )

    def test_email_is_normalized(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(email="  Student@G.NSU.RU "))

        self.assertEqual(User.objects.get().email, "student@g.nsu.ru")

    def test_email_verified_string_is_accepted(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(
                google_claims(email_verified="true")
            )

        self.assertEqual(User.objects.get().email, "student@g.nsu.ru")

    def test_unverified_email_is_rejected(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(email_verified=False))

    def test_foreign_domain_is_rejected(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(email="student@example.com"))

    def test_domain_suffix_is_not_enough(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(email="student@evilg.nsu.ru"))

    def test_missing_email_is_rejected(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(email=""))

    def test_missing_subject_is_rejected(self):
        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims(sub=""))

    def test_inactive_user_is_rejected(self):
        existing = User.objects.create_user(
            email="student@g.nsu.ru",
            is_active=False,
        )

        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims())

        self.assertFalse(
            ExternalAccount.objects.filter(user=existing).exists()
        )

    def test_staff_user_is_rejected_by_default(self):
        User.objects.create_user(email="student@g.nsu.ru", is_staff=True)

        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims())

        self.assertFalse(ExternalAccount.objects.exists())

    @override_settings(GOOGLE_OAUTH_ALLOW_STAFF=True)
    def test_staff_user_can_login_when_explicitly_allowed(self):
        staff = User.objects.create_user(email="student@g.nsu.ru", is_staff=True)

        resolved = resolve_google_user(google_claims())

        self.assertEqual(resolved.pk, staff.pk)

    def test_superuser_without_staff_is_rejected_by_default(self):
        User.objects.create_user(
            email="student@g.nsu.ru",
            is_staff=False,
            is_superuser=True,
        )

        with self.assertRaises(GoogleAuthError):
            resolve_google_user(google_claims())

        self.assertFalse(ExternalAccount.objects.exists())

    def test_external_account_flag_is_updated(self):
        user = User.objects.create_user(email="student@g.nsu.ru")
        external = ExternalAccount.objects.create(
            user=user,
            provider=ExternalAccount.Provider.GOOGLE,
            provider_uid="google-sub-1",
            email_verified=False,
        )

        resolve_google_user(google_claims())

        external.refresh_from_db()
        self.assertTrue(external.email_verified)


@override_settings(
    GOOGLE_OAUTH_CLIENT_ID="test-client",
    GOOGLE_OAUTH_CLIENT_SECRET="test-secret",
    GOOGLE_OAUTH_REDIRECT_URI="http://testserver/accounts/google/callback/",
)
class GoogleLoginViewTests(TestCase):
    def test_login_page_renders(self):
        response = self.client.get(reverse("accounts:login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Войти через Google")
        self.assertContains(response, "@g.nsu.ru")

    @override_settings(ALLOWED_EMAIL_DOMAIN="example.org")
    def test_login_page_uses_configured_domain(self):
        response = self.client.get(reverse("accounts:login"))

        self.assertContains(response, "@example.org")
        self.assertNotContains(response, "@g.nsu.ru")

    @override_settings(
        GOOGLE_OAUTH_CLIENT_ID="",
        GOOGLE_OAUTH_CLIENT_SECRET="",
        GOOGLE_OAUTH_REDIRECT_URI="",
    )
    def test_login_page_shows_disabled_state_without_config(self):
        response = self.client.get(reverse("accounts:login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "не настроен")
        self.assertNotContains(response, "Войти через Google")

    def test_login_page_redirects_authenticated_user(self):
        user = User.objects.create_user(email="student@g.nsu.ru")
        self.client.force_login(user)

        response = self.client.get(reverse("accounts:login"))

        self.assertRedirects(
            response,
            reverse("accounts:profile"),
            fetch_redirect_response=False,
        )

    def test_google_login_starts_redirect(self):
        oauth = fake_oauth_client()

        with mock.patch("apps.accounts.views.get_oauth", return_value=oauth):
            response = self.client.get(reverse("accounts:google_login"))

        self.assertEqual(response.status_code, 302)
        oauth.google.authorize_redirect.assert_called_once()
        args, kwargs = oauth.google.authorize_redirect.call_args
        self.assertEqual(args[1], settings.GOOGLE_OAUTH_REDIRECT_URI)
        self.assertEqual(kwargs["prompt"], "select_account")
        self.assertEqual(kwargs["access_type"], "online")

    def test_google_login_stores_safe_next(self):
        oauth = fake_oauth_client()

        with mock.patch("apps.accounts.views.get_oauth", return_value=oauth):
            self.client.get(
                reverse("accounts:google_login"),
                {"next": "/accounts/profile/"},
            )

        self.assertEqual(
            self.client.session["google_oauth_next"],
            "/accounts/profile/",
        )

    def test_google_login_ignores_unsafe_next(self):
        oauth = fake_oauth_client()

        with mock.patch("apps.accounts.views.get_oauth", return_value=oauth):
            self.client.get(
                reverse("accounts:google_login"),
                {"next": "https://evil.example/steal"},
            )

        self.assertNotIn("google_oauth_next", self.client.session)

    @override_settings(
        GOOGLE_OAUTH_CLIENT_ID="",
        GOOGLE_OAUTH_CLIENT_SECRET="",
        GOOGLE_OAUTH_REDIRECT_URI="",
    )
    def test_google_login_reports_missing_configuration(self):
        with mock.patch("apps.accounts.views.logger"):
            response = self.client.get(reverse("accounts:google_login"))

        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "не настроен", status_code=503)

    def test_google_login_reports_redirect_failure(self):
        oauth = fake_oauth_client()
        oauth.google.authorize_redirect.side_effect = Exception("network")

        with mock.patch("apps.accounts.views.logger"):
            with mock.patch("apps.accounts.views.get_oauth", return_value=oauth):
                response = self.client.get(reverse("accounts:google_login"))

        self.assertEqual(response.status_code, 502)
        self.assertContains(response, "Не удалось связаться", status_code=502)


class GoogleCallbackViewTests(TestCase):
    def setUp(self):
        self.approved_user = User.objects.create_user(email="student@g.nsu.ru")

    def _patch_oauth(self, oauth):
        return mock.patch("apps.accounts.views.get_oauth", return_value=oauth)

    def test_callback_logs_user_in(self):
        oauth = fake_oauth_client()

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertRedirects(
            response,
            reverse("accounts:profile"),
            fetch_redirect_response=False,
        )
        user = User.objects.get(email="student@g.nsu.ru")
        self.assertEqual(
            int(self.client.session["_auth_user_id"]),
            user.pk,
        )

    def test_callback_uses_safe_next_from_session(self):
        oauth = fake_oauth_client()
        session = self.client.session
        session["google_oauth_next"] = "/accounts/profile/"
        session.save()

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertRedirects(
            response,
            "/accounts/profile/",
            fetch_redirect_response=False,
        )

    def test_callback_drops_unsafe_next(self):
        oauth = fake_oauth_client()
        session = self.client.session
        session["google_oauth_next"] = "https://evil.example/steal"
        session.save()

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertRedirects(
            response,
            reverse("accounts:profile"),
            fetch_redirect_response=False,
        )

    def test_callback_reports_pending_user(self):
        oauth = fake_oauth_client()
        oauth.google.authorize_access_token.return_value = {
            "userinfo": google_claims(email="pending@g.nsu.ru")
        }

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response,
            "ожидает одобрения",
            status_code=403,
        )
        pending = User.objects.get(email="pending@g.nsu.ru")
        self.assertFalse(pending.is_approved)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_callback_reports_google_error(self):
        response = self.client.get(
            reverse("accounts:google_callback"),
            {"error": "access_denied"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "отменён или отклонён", status_code=400)

    @override_settings(
        GOOGLE_OAUTH_CLIENT_ID="",
        GOOGLE_OAUTH_CLIENT_SECRET="",
        GOOGLE_OAUTH_REDIRECT_URI="",
    )
    def test_callback_reports_missing_configuration(self):
        with mock.patch("apps.accounts.views.logger"):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "не настроен", status_code=503)

    def test_callback_reports_token_exchange_failure(self):
        oauth = fake_oauth_client()
        oauth.google.authorize_access_token.side_effect = Exception("network")

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "Не удалось завершить вход", status_code=400)

    def test_callback_reports_missing_userinfo(self):
        oauth = fake_oauth_client()
        oauth.google.authorize_access_token.return_value = {}

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "не вернул данные профиля", status_code=400)

    def test_callback_reports_domain_error(self):
        oauth = fake_oauth_client()
        oauth.google.authorize_access_token.return_value = {
            "userinfo": google_claims(email="student@example.com")
        }

        with self._patch_oauth(oauth):
            response = self.client.get(reverse("accounts:google_callback"))

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "@g.nsu.ru", status_code=403)


class GoogleOAuthChecksTests(SimpleTestCase):
    @override_settings(
        GOOGLE_OAUTH_CLIENT_ID="",
        GOOGLE_OAUTH_CLIENT_SECRET="",
        GOOGLE_OAUTH_REDIRECT_URI="",
    )
    def test_disabled_configuration_has_no_errors(self):
        self.assertEqual(google_oauth_checks(None), [])

    @override_settings(
        GOOGLE_OAUTH_CLIENT_ID="client",
        GOOGLE_OAUTH_CLIENT_SECRET="",
        GOOGLE_OAUTH_REDIRECT_URI="",
    )
    def test_partial_configuration_reports_missing_values(self):
        ids = {error.id for error in google_oauth_checks(None)}

        self.assertIn("accounts.E002", ids)
        self.assertIn("accounts.E003", ids)

    @override_settings(
        DEBUG=False,
        GOOGLE_OAUTH_CLIENT_ID="client",
        GOOGLE_OAUTH_CLIENT_SECRET="secret",
        GOOGLE_OAUTH_REDIRECT_URI="http://localhost:8000/accounts/google/callback/",
    )
    def test_production_rejects_http_and_localhost(self):
        ids = {error.id for error in google_oauth_checks(None)}

        self.assertIn("accounts.E004", ids)
        self.assertIn("accounts.E005", ids)

    @override_settings(
        DEBUG=False,
        GOOGLE_OAUTH_CLIENT_ID="client",
        GOOGLE_OAUTH_CLIENT_SECRET="secret",
        GOOGLE_OAUTH_REDIRECT_URI="https://fiplpeople.ru/accounts/google/callback/",
    )
    def test_valid_production_configuration_has_no_errors(self):
        self.assertEqual(google_oauth_checks(None), [])


class AccountProfileTests(TestCase):
    def test_profile_requires_login(self):
        response = self.client.get(reverse("accounts:profile"))

        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next=/accounts/profile/",
            fetch_redirect_response=False,
        )

    def test_profile_is_available_after_login(self):
        user = User.objects.create_user(email="student@g.nsu.ru")
        self.client.force_login(user)

        response = self.client.get(reverse("accounts:profile"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "student@g.nsu.ru")

    def test_logout_requires_post_and_redirects(self):
        user = User.objects.create_user(email="student@g.nsu.ru")
        self.client.force_login(user)

        response = self.client.post(reverse("accounts:logout"))

        self.assertRedirects(
            response,
            reverse("accounts:login"),
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
