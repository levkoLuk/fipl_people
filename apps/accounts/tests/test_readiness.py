from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase
from django.urls import reverse


@patch("config.health.RELEASE", "a" * 40)
class ReadinessTests(TestCase):
    def test_returns_running_release_without_caching(self):
        response = self.client.get(reverse("readiness"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"a" * 40)
        self.assertIn("no-store", response["Cache-Control"])

    def test_database_failure_is_generic_and_not_cacheable(self):
        with patch("config.health.connection.cursor", side_effect=OperationalError("secret")):
            response = self.client.get(reverse("readiness"))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.content, b"unavailable")
        self.assertIn("no-store", response["Cache-Control"])

    def test_other_methods_are_not_readiness_probes(self):
        self.assertEqual(self.client.head(reverse("readiness")).status_code, 405)

    def test_missing_release_is_unavailable(self):
        with patch("config.health.RELEASE", ""):
            response = self.client.get(reverse("readiness"))
        self.assertEqual(response.status_code, 503)

    def test_postgres_query_has_statement_timeout(self):
        with patch("config.health.connection") as database:
            database.vendor = "postgresql"
            cursor = database.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = (1,)
            response = self.client.get(reverse("readiness"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(cursor.execute.call_args_list[0].args,
                         ("SET LOCAL statement_timeout = '2s'",))
