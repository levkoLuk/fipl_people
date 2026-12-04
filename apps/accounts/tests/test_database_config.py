"""Тесты разбора PostgreSQL service URI."""

from django.test import SimpleTestCase

from config.database import postgres_config_from_url


class DatabaseUrlTests(SimpleTestCase):
    def test_basic_postgresql_url(self):
        config = postgres_config_from_url(
            "postgresql://user:secret@db.example.com:5433/fiplpeople"
        )

        self.assertEqual(config["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(config["NAME"], "fiplpeople")
        self.assertEqual(config["USER"], "user")
        self.assertEqual(config["PASSWORD"], "secret")
        self.assertEqual(config["HOST"], "db.example.com")
        self.assertEqual(config["PORT"], "5433")
        self.assertEqual(config["OPTIONS"], {})

    def test_postgres_scheme_and_default_port(self):
        config = postgres_config_from_url("postgres://user@localhost/fiplpeople")

        self.assertEqual(config["PORT"], "5432")
        self.assertEqual(config["NAME"], "fiplpeople")

    def test_driver_suffix_is_supported(self):
        config = postgres_config_from_url(
            "postgresql+psycopg://user@localhost/fiplpeople"
        )

        self.assertEqual(config["NAME"], "fiplpeople")

    def test_percent_encoded_credentials_are_decoded(self):
        config = postgres_config_from_url(
            "postgresql://u%20ser:p%40ss@localhost/fiplpeople"
        )

        self.assertEqual(config["USER"], "u ser")
        self.assertEqual(config["PASSWORD"], "p@ss")

    def test_query_options_are_forwarded(self):
        config = postgres_config_from_url(
            "postgresql://user@localhost/fiplpeople"
            "?sslmode=require&connect_timeout=10&application_name=fipl"
        )

        self.assertEqual(
            config["OPTIONS"],
            {
                "sslmode": "require",
                "connect_timeout": "10",
                "application_name": "fipl",
            },
        )

    def test_unsupported_scheme_is_rejected(self):
        with self.assertRaises(ValueError):
            postgres_config_from_url("mysql://user@localhost/fiplpeople")

    def test_missing_database_name_is_rejected(self):
        with self.assertRaises(ValueError):
            postgres_config_from_url("postgresql://user@localhost/")

    def test_invalid_port_is_rejected(self):
        with self.assertRaises(ValueError):
            postgres_config_from_url(
                "postgresql://user@localhost:not-a-port/fiplpeople"
            )
