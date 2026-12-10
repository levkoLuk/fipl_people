from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from apps.content.forms import CommentForm
from apps.content.models import ArticleVersion, Comment, FileAttachment
from apps.content.services import InvalidCommentParent, create_comment
from config.media import deliver_media


def _public_comments(article_id):
    return Comment.objects.published().for_article(article_id).filter(author__is_active=True)


@require_safe
def material_detail(request, pk):
    version = get_object_or_404(ArticleVersion.objects.for_catalog().public(), article_id=pk)
    return render(request, "content/detail.html", {
        "version": version,
        "attachments": version.attachments.all(),
        "comments": _public_comments(version.article_id).select_related("parent", "parent__author"),
    })


@require_safe
def download_attachment(request, pk, file_id):
    attachment = get_object_or_404(
        FileAttachment,
        pk=file_id,
        version__in=ArticleVersion.objects.public().filter(article_id=pk),
    )
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not request.user.has_community_access:
        raise PermissionDenied
    return serve_attachment(request, attachment)


def serve_attachment(request, attachment):
    """Отдаёт уже проверенное на доступность вложение как скачиваемый файл."""
    basename = attachment.original_name.replace("\\", "/").rsplit("/", 1)[-1]
    filename = "".join(char for char in basename if ord(char) >= 32 and ord(char) != 127)
    return deliver_media(
        request, attachment.file, filename=filename or "download",
        content_type="application/octet-stream",
    )


@login_required
@permission_required("content.add_comment", raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def comment_create(request, pk, parent_id=None):
    version = get_object_or_404(ArticleVersion.objects.for_catalog().public(), article_id=pk)
    parent = get_object_or_404(_public_comments(pk), pk=parent_id) if parent_id else None
    url = reverse("content:detail", args=[pk]) + "#comments"
    form = CommentForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            create_comment(version.article, author=request.user, parent=parent, **form.cleaned_data)
        except (InvalidCommentParent, ValidationError) as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Комментарий отправлен модератору.")
            return redirect(url)
    return render(request, "form_page.html", {
        "form": form,
        "title": "Ответить на комментарий" if parent else "Оставить комментарий",
        "section": version.title,
        "description": "Комментарий появится после проверки модератором.",
        "submit_label": "Отправить на проверку",
        "back_url": url,
    })
