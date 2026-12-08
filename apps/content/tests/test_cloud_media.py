from io import BytesIO
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError, EndpointConnectionError
from django.contrib.auth.models import Group, Permission
from django.core.files.storage import storages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.accounts.roles import sync_roles
from apps.content.models import Article, FileAttachment
from apps.testing import create_article, create_moderator, create_published_article, create_student
from config.media import UPLOAD_ERROR, YandexMediaStorage


class FakeBucket(YandexMediaStorage):
    def __init__(self, bucket_name="test-bucket"):
        super().__init__(bucket_name=bucket_name, querystring_expire=60, file_overwrite=False)
        self.objects = {}
        self._connections.connection = Mock()
        self.client = self.connection.meta.client
        self.client.generate_presigned_url.return_value = "https://storage.example.test/signed"
        self.client.head_object.side_effect = self.head_object

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")
        return {"ContentLength": len(self.objects[Key])}

    def _save(self, name, content):
        name = name.replace("\\", "/")
        self.objects[name] = content.read()
        return name

    def _open(self, name, mode="rb"):
        raise AssertionError("Authorized cloud delivery must not open an object")

    def exists(self, name):
        return name in self.objects

    def delete(self, name):
        self.objects.pop(name, None)


@override_settings(STORAGES={
    "default": {"BACKEND": f"{__name__}.FakeBucket"},
    "public_media": {"BACKEND": f"{__name__}.FakeBucket", "OPTIONS": {"bucket_name": "public-bucket"}},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class CloudMediaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.author = create_student()
        cls.other = create_student("other@g.nsu.ru")
        cls.moderator = create_moderator(is_staff=True)
        cls.staff = User.objects.create_superuser(email="super@example.test", password="unused-password")

    def setUp(self):
        storage = storages["default"]
        storage.objects.clear()
        storage.client.reset_mock()
        public = storages["public_media"]
        public.objects.clear()
        public.client.reset_mock()

    def attachment(self, version):
        return FileAttachment.objects.create(
            version=version, uploaded_by=self.author, original_name="конспект.pdf",
            file=SimpleUploadedFile("конспект.pdf", b"notes"),
        )

    def set_avatar(self, *, is_public=True):
        profile = self.author.profile
        profile.is_public = is_public
        profile.display_name = "Student"
        profile.avatar.save("avatar.png", self.avatar_upload(), save=False)
        profile.save()
        return profile

    def avatar_upload(self, color="red"):
        image = BytesIO()
        Image.new("RGB", (2, 2), color).save(image, format="PNG")
        return SimpleUploadedFile("avatar.png", image.getvalue(), content_type="image/png")

    def test_public_attachment_signs_exact_key_and_head_only_reads_metadata(self):
        article, version = create_published_article(self.author, self.moderator)
        attachment = self.attachment(version)
        url = reverse("content:download", args=[article.pk, attachment.pk])
        client = attachment.file.storage.client
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.head(url).status_code, 302)
        client.generate_presigned_url.assert_not_called()
        client.head_object.assert_not_called()
        self.assertIn(attachment.file.name, storages["default"].objects)
        self.assertNotIn(attachment.file.name, storages["public_media"].objects)
        self.client.force_login(self.other)
        response = self.client.get(url)
        disposition = "attachment; filename*=utf-8''%D0%BA%D0%BE%D0%BD%D1%81%D0%BF%D0%B5%D0%BA%D1%82.pdf"
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], client.generate_presigned_url.return_value)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        client.generate_presigned_url.assert_called_once_with("get_object", Params={
            "Bucket": "test-bucket", "Key": attachment.file.name,
            "ResponseContentType": "application/octet-stream", "ResponseContentDisposition": disposition,
            "ResponseCacheControl": "private, no-store",
        }, ExpiresIn=60, HttpMethod="GET")
        client.head_object.assert_not_called()

        head = self.client.head(url)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b"")
        self.assertEqual(head["Content-Length"], "5")
        self.assertEqual(head["Content-Type"], "application/octet-stream")
        self.assertEqual(head["Content-Disposition"], disposition)
        self.assertEqual(head["Cache-Control"], "private, no-store")
        client.head_object.assert_called_once_with(Bucket="test-bucket", Key=attachment.file.name)
        self.assertEqual(client.generate_presigned_url.call_count, 1)

        attachment.file.storage.delete(attachment.file.name)
        self.assertEqual(self.client.head(url).status_code, 404)
        self.assertEqual(client.generate_presigned_url.call_count, 1)

    def test_draft_is_signed_only_for_author_and_permitted_staff(self):
        article, version = create_article(self.author)
        attachment = self.attachment(version)
        public = reverse("content:download", args=[article.pk, attachment.pk])
        private = reverse("content:private_download", args=[article.pk, version.pk, attachment.pk])
        signer = attachment.file.storage.client.generate_presigned_url
        self.assertEqual(self.client.get(public).status_code, 404)
        self.assertEqual(self.client.head(public).status_code, 404)
        self.assertEqual(self.client.get(f"/media/{attachment.file.name}").status_code, 404)
        self.assertEqual(self.client.get(private).status_code, 302)  # Login, not the bucket.
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(private).status_code, 404)
        self.assertEqual(self.client.head(private).status_code, 404)
        signer.assert_not_called()
        attachment.file.storage.client.head_object.assert_not_called()
        for user in (self.author, self.moderator):
            self.client.force_login(user)
            response = self.client.get(private)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], signer.return_value)
            self.assertIn("private", response["Cache-Control"])
            self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(signer.call_count, 2)

    def test_avatar_visibility_and_image_headers(self):
        profile = self.set_avatar()
        self.assertEqual(profile.avatar.storage.bucket_name, "public-bucket")
        self.assertIn(profile.avatar.name, storages["public_media"].objects)
        self.assertNotIn(profile.avatar.name, storages["default"].objects)
        url = reverse("accounts:avatar", args=[profile.pk])
        client = profile.avatar.storage.client
        self.assertEqual(self.client.get(url).status_code, 302)
        params = client.generate_presigned_url.call_args.kwargs["Params"]
        self.assertEqual(params["Key"], profile.avatar.name)
        self.assertEqual(params["ResponseContentType"], "image/png")
        self.assertEqual(params["ResponseContentDisposition"], "inline")
        self.assertEqual(self.client.head(url)["Content-Type"], "image/png")

        for fields in ({"is_public": False}, {"display_name": ""}, {"avatar": "avatars/test.svg"}):
            with self.subTest(fields=fields):
                type(profile).objects.filter(pk=profile.pk).update(
                    **({"is_public": True, "display_name": "Student", "avatar": profile.avatar.name} | fields),
                )
                self.assertEqual(self.client.get(url).status_code, 404)
        type(profile).objects.filter(pk=profile.pk).update(avatar=profile.avatar.name)
        User.objects.filter(pk=self.author.pk).update(is_active=False)
        self.assertEqual(self.client.head(url).status_code, 404)
        client.generate_presigned_url.assert_called_once()
        client.head_object.assert_called_once()

    def test_forms_and_admin_render_without_storage_urls(self):
        profile = self.set_avatar(is_public=False)
        article, version = create_article(self.author)
        attachment = self.attachment(version)
        self.client.force_login(self.author)
        self.assertContains(self.client.get(reverse("accounts:profile_edit")), 'name="avatar-clear"')
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("admin:accounts_profile_change", args=[profile.pk])),
                            'name="avatar-clear"')
        private = reverse("content:private_download", args=[article.pk, version.pk, attachment.pk])
        page = self.client.get(reverse("admin:content_fileattachment_change", args=[attachment.pk]))
        self.assertContains(page, private)
        self.assertContains(page, 'name="file"')
        self.assertContains(self.client.get(reverse("admin:content_articleversion_change", args=[version.pk])), private)
        viewer = User.objects.create_user(email="viewer@g.nsu.ru", is_staff=True)
        viewer.groups.add(Group.objects.get(name="MODERATOR"))
        viewer.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="view_profile"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(reverse("admin:accounts_profile_change", args=[profile.pk])).status_code, 200)
        attachment.file.storage.client.generate_presigned_url.assert_not_called()

    def test_failed_second_upload_rolls_back_and_does_not_mask_cleanup_failure(self):
        article, version = create_article(self.author)
        storage = storages["default"]
        save = storage._save

        def fail_second(name, content):
            if name.endswith("second.pdf"):
                raise EndpointConnectionError(endpoint_url="https://secret-storage.example.test")
            return save(name, content)

        def delete_then_raise(name):
            storage.objects.pop(name)
            raise ClientError({"Error": {"Message": "sensitive S3 response"}}, "DeleteObject")

        self.client.force_login(self.author)
        with patch.object(storage, "_save", side_effect=fail_second), patch.object(
            storage, "delete", side_effect=delete_then_raise,
        ) as delete, self.assertLogs("config.media", "WARNING") as logs:
            response = self.client.post(reverse("content:new_material"), {
                "semester_discipline": version.semester_discipline_id, "material_type": version.material_type_id,
                "title": "New draft", "uploads": [SimpleUploadedFile("first.pdf", b"first"),
                                                  SimpleUploadedFile("second.pdf", b"second")],
            })
        self.assertContains(response, UPLOAD_ERROR)
        self.assertEqual(list(Article.objects.values_list("pk", flat=True)), [article.pk])
        self.assertFalse(FileAttachment.objects.exists())
        self.assertFalse(storage.objects)
        delete.assert_called_once()
        self.assertNotIn("sensitive", str(logs.output))
        self.assertNotIn("secret-storage", str(logs.output))

    def test_avatar_replacement_rolls_back_then_replaces_same_filename(self):
        profile = self.set_avatar()
        old_name = profile.avatar.name
        storage = profile.avatar.storage
        original = storage.objects[old_name]
        self.client.force_login(self.author)
        url = reverse("accounts:profile_edit")
        data = {"display_name": "Updated", "is_public": "on", "links-TOTAL_FORMS": "0", "links-INITIAL_FORMS": "0"}
        with patch("apps.accounts.views.ProfileLinkFormSet.save", side_effect=RuntimeError("inline save failed")):
            with self.assertRaisesMessage(RuntimeError, "inline save failed"):
                self.client.post(url, data | {"avatar": self.avatar_upload("blue")})
        profile.refresh_from_db()
        self.assertEqual(profile.avatar.name, old_name)
        self.assertEqual(storage.objects, {old_name: original})

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url, data | {"avatar": self.avatar_upload("blue")})
            self.assertEqual(response.status_code, 302)
            self.assertIn(old_name, storage.objects)
        profile.refresh_from_db()
        self.assertNotEqual(profile.avatar.name, old_name)
        self.assertTrue(profile.avatar.name.startswith(f"avatars/{self.author.pk}/"))
        self.assertNotIn(old_name, storage.objects)
        self.assertEqual(storage.objects[profile.avatar.name], self.avatar_upload("blue").read())

        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url, data | {"avatar-clear": "on"}).status_code, 302)
        profile.refresh_from_db()
        self.assertFalse(profile.avatar)
        self.assertFalse(storage.objects)

    def test_admin_replacement_preserves_a_key_shared_by_another_attachment(self):
        _, version = create_article(self.author)
        attachment = self.attachment(version)
        old_name = attachment.file.name
        twin = FileAttachment.objects.create(
            version=version, uploaded_by=self.author, original_name=attachment.original_name,
            file=old_name, size_bytes=attachment.size_bytes,
        )
        self.client.force_login(self.staff)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("admin:content_fileattachment_change", args=[attachment.pk]), {
                "version": version.pk, "uploaded_by": self.author.pk, "original_name": "replacement.pdf",
                "file": SimpleUploadedFile("replacement.pdf", b"new notes"), "_save": "Save",
            })
            self.assertEqual(response.status_code, 302)
        attachment.refresh_from_db()
        storage = attachment.file.storage
        self.assertEqual(attachment.size_bytes, 9)
        self.assertEqual(storage.objects[attachment.file.name], b"new notes")
        self.assertEqual(storage.objects[old_name], b"notes")
        with self.captureOnCommitCallbacks(execute=True):
            twin.delete()
        self.assertNotIn(old_name, storage.objects)
