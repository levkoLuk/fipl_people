"""Личный кабинет автора: черновики, отправка на проверку и история."""

import logging

from django.contrib import admin, messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.content.forms import AuthorVersionForm, SubmitForReviewForm
from apps.content.models import Article, ArticleVersion, FileAttachment
from apps.content.services import InvalidStatusTransition, create_draft_version, submit_for_review
from apps.content.views import serve_attachment

logger = logging.getLogger(__name__)


@login_required
@permission_required("content.view_article", raise_exception=True)
@require_safe
def library(request):
    last_version = ArticleVersion.objects.filter(article_id=OuterRef("pk")).order_by("-version_number")
    articles = Article.objects.filter(author=request.user).order_by("-updated_at", "-pk").annotate(
        last_title=Subquery(last_version.values("title")[:1]),
        last_status=Subquery(last_version.values("status")[:1]),
    )
    statuses = dict(ArticleVersion.Status.choices)
    page_obj = Paginator(articles, 12).get_page(request.GET.get("page"))
    for article in page_obj:
        article.last_status_label = statuses.get(article.last_status, "Новая статья")
    return render(request, "content/library.html", {"page_obj": page_obj})


@login_required
@permission_required("content.view_article", raise_exception=True)
@require_safe
def workspace(request, pk):
    article = get_object_or_404(Article, pk=pk, author=request.user)
    return render(request, "content/workspace.html", {
        "article": article,
        "page_obj": Paginator(article.versions.order_by("-version_number"), 12).get_page(request.GET.get("page")),
        "public_version": ArticleVersion.objects.public().filter(article=article).exists(),
    })


@login_required
@permission_required("content.view_articleversion", raise_exception=True)
@require_safe
def revision(request, pk, version_id):
    version = get_object_or_404(ArticleVersion, pk=version_id, article_id=pk, article__author=request.user)
    return render(request, "content/revision.html", {"version": version, "review_form": SubmitForReviewForm()})


@login_required
@permission_required("content.view_fileattachment", raise_exception=True)
@never_cache
@require_safe
def private_download(request, pk, version_id, file_id):
    attachments = FileAttachment.objects.filter(version_id=version_id, version__article_id=pk)
    if not admin.site.has_permission(request):
        attachments = attachments.filter(version__article__author=request.user)
    return serve_attachment(get_object_or_404(attachments, pk=file_id))


@login_required
@permission_required(("content.add_article", "content.add_articleversion", "content.add_fileattachment"), raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def new_material(request):
    return _edit_material(request)


@login_required
@permission_required(("content.change_article", "content.change_articleversion", "content.add_articleversion", "content.add_fileattachment", "content.delete_fileattachment"), raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def edit_version(request, pk, version_id):
    source = get_object_or_404(
        ArticleVersion.objects.select_related("article"),
        pk=version_id, article_id=pk, article__author=request.user, article__deleted_at__isnull=True,
    )
    if source.status == ArticleVersion.Status.PENDING:
        messages.error(request, "Редакция на проверке. Дождитесь решения модератора.")
        return redirect("content:revision", pk, version_id)
    return _edit_material(request, source=source)


def _edit_material(request, source=None):
    post = request.method == "POST"
    form = AuthorVersionForm(request.POST if post else None, request.FILES if post else None, source=source)
    if post and form.is_valid():
        try:
            version = _save_draft(request.user, source, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        except InvalidStatusTransition as exc:
            form.add_error(None, str(exc))
        except OSError:
            logger.exception("Не удалось сохранить вложение редакции")
            form.add_error(None, "Не удалось сохранить файл. Проверьте имя файла и попробуйте ещё раз.")
        else:
            messages.success(request, "Черновик сохранён. Теперь его можно отправить на проверку.")
            return redirect("content:revision", version.article_id, version.pk)

    title = "Новый материал"
    back_url = reverse("content:library")
    if source is not None:
        title = "Редактировать черновик" if source.status == ArticleVersion.Status.DRAFT else "Создать черновик из редакции"
        back_url = reverse("content:revision", args=[source.article_id, source.pk])
    return render(request, "form_page.html", {
        "form": form,
        "title": title,
        "section": "Мои материалы",
        "description": "Материал появится в каталоге только после проверки модератором.",
        "submit_label": "Сохранить черновик",
        "back_url": back_url,
    })


def _save_draft(author, source, data):
    stored = []
    try:
        with transaction.atomic():
            version = _save_version(author, source, data)
            for upload in data["uploads"]:
                attachment = FileAttachment(version=version, uploaded_by=author, original_name=upload.name)
                attachment.file.save(upload.name, upload, save=False)
                stored.append((attachment.file.storage, attachment.file.name))
                attachment.save()
            if not version.content and not version.attachments.exists():
                raise ValidationError("Добавьте текст, ссылку или хотя бы один файл.")
    except Exception:
        for storage, name in stored:
            try:
                storage.delete(name)
            except OSError:
                logger.exception("Не удалось удалить файл после отката создания редакции")
        raise
    return version


def _save_version(author, source, data):
    """Блокировка статьи предшествует записи редакции и файлов, как при публикации."""
    fields = {name: data[name] for name in AuthorVersionForm.Meta.fields}
    if source is None:
        article = Article.objects.create(author=author)
        return create_draft_version(article, created_by=author, **fields)

    article = get_object_or_404(Article.objects.visible().select_for_update(), pk=source.article_id, author=author)
    version = get_object_or_404(article.versions, pk=source.pk)
    if version.status != source.status or version.status == ArticleVersion.Status.PENDING:
        raise InvalidStatusTransition("Статус редакции изменился. Обновите страницу.")

    exclude_ids = [attachment.pk for attachment in data.get("remove_files", ())]
    if version.status == ArticleVersion.Status.DRAFT:
        for key, value in fields.items():
            setattr(version, key, value)
        version.save(update_fields=list(fields))
        version.attachments.filter(pk__in=exclude_ids).delete()
        article.save(update_fields=["updated_at"])
        return version

    if article.versions.filter(status__in=[ArticleVersion.Status.DRAFT, ArticleVersion.Status.PENDING]).exists():
        raise InvalidStatusTransition("У материала уже есть незавершённая редакция. Откройте её в истории.")

    draft = create_draft_version(article, created_by=author, **fields)
    FileAttachment.objects.bulk_create([
        FileAttachment(
            version=draft, uploaded_by_id=attachment.uploaded_by_id, file=attachment.file.name,
            original_name=attachment.original_name, size_bytes=attachment.size_bytes, mime_type=attachment.mime_type,
        )
        for attachment in version.attachments.exclude(pk__in=exclude_ids)
    ])
    article.save(update_fields=["updated_at"])
    return draft


@login_required
@permission_required("content.change_articleversion", raise_exception=True)
@require_POST
def review_submit(request, pk, version_id):
    form = SubmitForReviewForm(request.POST)
    with transaction.atomic():
        article = get_object_or_404(Article.objects.visible().select_for_update(), pk=pk, author=request.user)
        version = get_object_or_404(article.versions, pk=version_id)
        if form.is_valid():
            try:
                if not version.content.strip() and not version.attachments.exists():
                    raise InvalidStatusTransition("Добавьте текст, ссылку или хотя бы один файл.")
                submit_for_review(version)
            except InvalidStatusTransition as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, "Материал отправлен на проверку.")
                return redirect("content:revision", pk, version_id)
    return render(request, "content/revision.html", {"version": version, "review_form": form}, status=400)


@login_required
@permission_required("content.change_article", raise_exception=True)
@require_POST
@transaction.atomic
def remove_material(request, pk):
    article = get_object_or_404(Article.objects.select_for_update(), pk=pk, author=request.user)
    if not article.is_deleted:
        article.soft_delete()
    messages.success(request, "Материал убран из каталога. Редакции остались в истории.")
    return redirect("content:workspace", pk)
