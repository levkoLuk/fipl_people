"""Тесты ограничения доступа для неодобренных учётных записей."""

from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.roles import sync_roles
from apps.testing import create_student, create_user


class ApprovalGateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.pending = create_user(
            "pending@g.nsu.ru", approval_status=User.ApprovalStatus.PENDING
        )
        cls.rejected = create_user(
            "rejected@g.nsu.ru", approval_status=User.ApprovalStatus.REJECTED
        )
        cls.approved = create_student("approved@g.nsu.ru")

    def test_pending_user_is_redirected_from_protected_pages(self):
        self.client.force_login(self.pending)
        for url in (
            reverse("home"),
            reverse("catalog:catalog_home"),
            reverse("content:detail", args=[1]),
            reverse("content:download", args=[1, 1]),
            reverse("accounts:dashboard"),
            reverse("accounts:people"),
        ):
            with self.subTest(url=url):
                self.assertRedirects(
                    self.client.get(url),
                    reverse("accounts:pending"),
                    fetch_redirect_response=False,
                )

    def test_pending_user_can_open_status_page_and_log_out(self):
        self.client.force_login(self.pending)
        self.assertContains(self.client.get(reverse("accounts:pending")), "Заявка на рассмотрении")
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("home"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_rejected_user_is_redirected_to_rejected_page(self):
        self.client.force_login(self.rejected)
        self.assertRedirects(
            self.client.get(reverse("home")),
            reverse("accounts:approval_rejected"),
            fetch_redirect_response=False,
        )
        self.assertContains(
            self.client.get(reverse("accounts:approval_rejected")), "Заявка отклонена"
        )

    def test_approved_user_passes(self):
        self.client.force_login(self.approved)
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:dashboard")).status_code, 200)

    def test_inactive_session_is_logged_out(self):
        user = create_student("inactive@g.nsu.ru", is_active=False)
        self.client.force_login(self.approved)
        with patch("django.contrib.auth.middleware.get_user", return_value=user):
            response = self.client.get(reverse("home"))
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
