"""Проверка подключения горячих клавиш в административной панели."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class AdminHotkeysTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            email="root@g.nsu.ru", password="root-pass-123"
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def test_hotkeys_script_included_on_admin_pages(self):
        names = (
            "admin:index",
            "admin:catalog_discipline_changelist",
            "admin:catalog_discipline_add",
            "admin:catalog_semesterdiscipline_changelist",
        )
        for name in names:
            with self.subTest(view=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "js/admin-hotkeys.js")
