"""Проверка согласованности документации и ER-диаграмм.

Тесты не обращаются к базе данных: они следят за тем, чтобы встроенная в
документацию диаграмма не разошлась с исходным файлом, а все файлы диаграмм
были описаны в документации.
"""

from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

BASE_DIR = Path(settings.BASE_DIR)
DIAGRAMS = BASE_DIR / "docs" / "diagrams"
SCHEMA_DOC = BASE_DIR / "docs" / "database-schema.md"

REQUIRED_DIAGRAMS = {
    "database-overview.mmd",
    "accounts.mmd",
    "catalog.mmd",
    "content.mmd",
    "moderation.mmd",
    "notifications.mmd",
}


class DocumentationTests(SimpleTestCase):
    def setUp(self):
        self.doc_text = SCHEMA_DOC.read_text(encoding="utf-8")

    def test_required_diagrams_exist(self):
        existing = {path.name for path in DIAGRAMS.glob("*.mmd")}
        missing = REQUIRED_DIAGRAMS - existing
        self.assertFalse(missing, f"нет файлов диаграмм: {sorted(missing)}")

    def test_all_diagrams_are_linked_in_documentation(self):
        for path in sorted(DIAGRAMS.glob("*.mmd")):
            with self.subTest(diagram=path.name):
                self.assertIn(path.name, self.doc_text)

    def test_overview_diagram_is_embedded_verbatim(self):
        source = (DIAGRAMS / "database-overview.mmd").read_text(encoding="utf-8").strip()
        self.assertIn(
            source,
            self.doc_text,
            "встроенная диаграмма разошлась с docs/diagrams/database-overview.mmd",
        )

    def test_documentation_covers_key_sections(self):
        for heading in (
            "# Схема базы данных FIPLPEOPLE.RU",
            "## 5. Ограничения целостности",
            "## 7. Механизм версионирования статей",
            "## 8. Жизненный цикл модерации",
            "## 9. Роли и разрешения",
            "## 10. Общая ER-диаграмма",
        ):
            with self.subTest(heading=heading):
                self.assertIn(heading, self.doc_text)

    def test_documentation_mentions_migrations(self):
        for migration in (
            "0002_user_email_case_insensitive_unique",
            "0003_externalaccount_user_provider_unique",
            "0002_attachment_validators_and_pending_unique",
            "0002_status_check_constraints",
        ):
            with self.subTest(migration=migration):
                self.assertIn(migration, self.doc_text)


class ReadmeTests(SimpleTestCase):
    """README должен описывать фактический механизм конфигурации."""

    def setUp(self):
        self.readme = (BASE_DIR / "README.md").read_text(encoding="utf-8")

    def test_readme_links_database_docs_and_diagram(self):
        self.assertIn("docs/database-schema.md", self.readme)
        self.assertIn("docs/diagrams/database-overview.mmd", self.readme)

    def test_readme_describes_env_loading(self):
        self.assertIn(".env", self.readme)
        self.assertIn("config/env.py", self.readme)

    def test_readme_lists_setup_commands(self):
        for command in (
            "python manage.py check",
            "python manage.py migrate",
            "python manage.py init_roles",
            "python manage.py createsuperuser",
            "python manage.py test",
        ):
            with self.subTest(command=command):
                self.assertIn(command, self.readme)
