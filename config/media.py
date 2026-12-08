import logging

from boto3.exceptions import Boto3Error
from botocore.exceptions import BotoCoreError, ClientError
from django.contrib import messages
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import storages
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect
from django.test.signals import setting_changed
from django.utils.http import content_disposition_header
from django.utils.functional import LazyObject, empty
from storages.backends.s3 import S3Storage

logger = logging.getLogger(__name__)
STORAGE_ERRORS = (OSError, Boto3Error, BotoCoreError, ClientError)
CACHE_CONTROL = "private, no-store"
UPLOAD_ERROR = "Не удалось сохранить файл. Попробуйте загрузить его ещё раз."


class MediaWriteError(Exception):
    pass


class AvatarStorage(LazyObject):
    def _setup(self):
        self._wrapped = storages["public_media"] if "public_media" in storages.backends else storages["default"]


_avatar_storage = AvatarStorage()


def avatar_storage():
    return _avatar_storage


def reset_avatar_storage(*, setting, **kwargs):
    if setting == "STORAGES":
        _avatar_storage._wrapped = empty


setting_changed.connect(reset_avatar_storage, dispatch_uid="config.reset_avatar_storage")


class YandexMediaStorage(S3Storage):
    def url(self, name, *args, **kwargs):
        raise NotImplementedError("Use a permission-checked Django media route.")

    def download_url(self, name, *, content_type, disposition):
        return self.connection.meta.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": name,
                "ResponseContentType": content_type,
                "ResponseContentDisposition": disposition,
                "ResponseCacheControl": CACHE_CONTROL,
            },
            ExpiresIn=self.querystring_expire,
            HttpMethod="GET",
        )

    def download_size(self, name):
        try:
            return self.connection.meta.client.head_object(Bucket=self.bucket_name, Key=name)["ContentLength"]
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                raise FileNotFoundError from exc
            raise


def deliver_media(request, file, *, content_type, filename=None):
    """Deliver a stored file only after the calling view has authorized access."""
    if not file:
        raise Http404
    disposition = content_disposition_header(filename is not None, filename) or "inline"
    storage = file.storage
    try:
        if request.method == "HEAD":
            size = storage.download_size(file.name) if isinstance(storage, YandexMediaStorage) else file.size
            response = HttpResponse(content_type=content_type, headers={
                "Content-Length": size,
                "Content-Disposition": disposition,
            })
        elif isinstance(storage, YandexMediaStorage):
            response = HttpResponseRedirect(storage.download_url(
                file.name, content_type=content_type, disposition=disposition,
            ))
        else:
            response = FileResponse(file.open("rb"), content_type=content_type)
            response.headers["Content-Disposition"] = disposition
    except FileNotFoundError:
        raise Http404 from None
    except STORAGE_ERRORS:
        logger.warning("Could not deliver media from storage")
        response = HttpResponse(status=503)
    response.headers["Cache-Control"] = CACHE_CONTROL
    return response


def store_upload(field_file, upload, stored):
    try:
        field_file.save(upload.name, upload, save=False)
    except (*STORAGE_ERRORS, SuspiciousFileOperation):
        logger.warning("Could not save media to storage")
        raise MediaWriteError(UPLOAD_ERROR) from None
    stored.append((field_file.storage, field_file.name))


def delete_media(storage, name):
    try:
        storage.delete(name)
    except Exception:
        # Backend errors can contain signed URLs, credentials or request details.
        logger.warning("Could not clean up a media object")


def retire_media(model, field, file, using):
    if not file:
        return
    storage, name = file.storage, file.name

    def remove_if_unreferenced():
        if not model._base_manager.using(using).filter(**{field: name}).exists():
            delete_media(storage, name)

    transaction.on_commit(remove_if_unreferenced, using=using, robust=True)


class MediaAdminMixin:
    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        if request.method != "POST":
            return super().changeform_view(request, object_id, form_url, extra_context)
        # Django's changeform_view wraps the model and inline saves in one transaction.
        request.stored_media = []
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except Exception as exc:
            for storage, name in request.stored_media:
                delete_media(storage, name)
            if not isinstance(exc, MediaWriteError):
                raise
            self.message_user(request, str(exc), level=messages.ERROR)
            return redirect(request.path)
