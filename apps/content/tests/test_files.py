"""Тесты ограничения размера вложений и жизненного цикла файлов."""

import pathlib

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.test import TestCase, TransactionTestCase, override_settings

from apps.content.models import FileAttachment
from apps.testing import create_article, create_student


def _media_root() -> pathlib.Path:
    """Каталог для тестовых файлов внутри проекта (запись гарантированно разрешена)."""
    root = pathlib.Path(settings.BASE_DIR) / ".tmp" / "test-media" / "lifecycle"
    root.mkdir(parents=True, exist_ok=True)
    return root


class AttachmentSizeValidatorTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.article, self.version = create_article(self.author)

    def _attachment(self, payload: bytes) -> FileAttachment:
        return FileAttachment(
            version=self.version,
            uploaded_by=self.author,
            original_name="material.pdf",
            file=ContentFile(payload, name="material.pdf"),
        )

    @override_settings(MAX_ATTACHMENT_SIZE_BYTES=16)
    def test_oversized_file_fails_validation(self):
        attachment = self._attachment(b"x" * 32)
        with self.assertRaises(ValidationError) as ctx:
            attachment.full_clean(exclude=["version", "uploaded_by"])
        errors = ctx.exception.error_dict["file"]
        self.assertEqual(errors[0].code, "attachment_too_large")

    @override_settings(MAX_ATTACHMENT_SIZE_BYTES=16)
    def test_small_file_passes_validation(self):
        attachment = self._attachment(b"x" * 8)
        attachment.full_clean(exclude=["version", "uploaded_by"])

    @override_settings(MAX_ATTACHMENT_SIZE_BYTES=0)
    def test_disabled_limit_allows_anything(self):
        attachment = self._attachment(b"x" * 4096)
        attachment.full_clean(exclude=["version", "uploaded_by"])

    @override_settings(MAX_ATTACHMENT_SIZE_BYTES=16)
    def test_admin_form_is_invalid_for_oversized_file(self):
        from apps.content.admin import FileAttachmentAdmin
        from django.contrib.admin.sites import AdminSite

        model_admin = FileAttachmentAdmin(FileAttachment, AdminSite())
        form_class = model_admin.get_form(None)
        form = form_class(
            data={
                "version": self.version.pk,
                "uploaded_by": self.author.pk,
                "original_name": "material.pdf",
                "mime_type": "application/pdf",
                "size_bytes": 32,
            },
            files={"file": ContentFile(b"x" * 32, name="material.pdf")},
        )
        self.assertFalse(form.is_valid())
        self.assertIn("file", form.errors)


class AttachmentCommitDeferralTests(TestCase):
    """В транзакции удаление файла откладывается до коммита."""

    def setUp(self):
        self.media_root = _media_root()
        self.override = override_settings(MEDIA_ROOT=str(self.media_root))
        self.override.enable()
        self.author = create_student()
        self.article, self.version = create_article(self.author)

    def tearDown(self):
        self.override.disable()
        for path in sorted(self.media_root.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()

    def test_file_is_not_deleted_before_commit(self):
        attachment = FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name="material.pdf",
            file=ContentFile(b"data", name="material.pdf"),
        )
        path = pathlib.Path(attachment.file.path)
        self.assertTrue(path.exists())

        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            attachment.delete()

        # Удаление запланировано, но файл ещё на месте до коммита.
        self.assertEqual(len(callbacks), 1)
        self.assertTrue(path.exists())


class AttachmentFileLifecycleTests(TransactionTestCase):
    """Файл удаляется из хранилища только после успешного коммита."""

    def setUp(self):
        self.media_root = _media_root()
        self.override = override_settings(MEDIA_ROOT=str(self.media_root))
        self.override.enable()
        self.author = create_student()
        self.article, self.version = create_article(self.author)

    def tearDown(self):
        self.override.disable()
        for path in sorted(self.media_root.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()

    def _create_attachment(self, name: str = "material.pdf") -> FileAttachment:
        return FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name=name,
            file=ContentFile(b"data", name=name),
        )

    def test_file_is_deleted_after_commit(self):
        attachment = self._create_attachment()
        path = pathlib.Path(attachment.file.path)
        self.assertTrue(path.exists())

        attachment.delete()
        self.assertFalse(path.exists())
        self.assertFalse(FileAttachment.objects.filter(pk=attachment.pk).exists())

    def test_file_deleted_with_attachment_on_cascade(self):
        attachment = self._create_attachment()
        path = pathlib.Path(attachment.file.path)
        self.version.delete()
        self.assertFalse(path.exists())

    def test_shared_file_is_not_deleted(self):
        attachment = self._create_attachment()
        name = attachment.file.name
        # Вторая запись ссылается на тот же путь в хранилище.
        twin = FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name="twin.pdf",
            file=name,
        )
        path = pathlib.Path(attachment.file.path)
        self.assertTrue(path.exists())

        attachment.delete()
        twin.refresh_from_db()
        self.assertTrue(path.exists())

        twin.delete()
        self.assertFalse(path.exists())
