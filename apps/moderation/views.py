from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from apps.content.models import ArticleVersion, Comment
from apps.moderation.forms import FeedbackForm, ReportForm


@login_required
@permission_required("moderation.add_report", raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def report_create(request, pk, comment_id=None):
    version = get_object_or_404(ArticleVersion.objects.public(), article_id=pk)
    comment = None
    if comment_id is not None:
        comment = get_object_or_404(Comment.objects.published(), pk=comment_id, article_id=pk, author__is_active=True)
    url = reverse("content:detail", args=[pk])
    if comment:
        url += f"#comment-{comment.pk}"

    form = ReportForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        report = form.save(commit=False)
        report.reporter = request.user
        if comment:
            report.comment = comment
        else:
            report.article_id = pk
        report.save()
        messages.success(request, "Жалоба отправлена. Решение появится в уведомлениях.")
        return redirect(url)
    return render(request, "form_page.html", {
        "form": form,
        "title": "Жалоба на комментарий" if comment else "Жалоба на материал",
        "section": version.title,
        "description": "Выберите причину и, если нужно, поясните её модератору.",
        "submit_label": "Отправить жалобу",
        "back_url": url,
    })


@login_required
@permission_required("moderation.add_feedbackmessage", raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def feedback(request):
    form = FeedbackForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        entry = form.save(commit=False)
        entry.user = request.user
        entry.save()
        messages.success(request, "Обращение отправлено. Ответ появится на этой странице.")
        return redirect("moderation:feedback")
    entries = request.user.feedback_messages.order_by("-created_at", "-pk")
    return render(request, "feedback.html", {
        "form": form,
        "page_obj": Paginator(entries, 12).get_page(request.GET.get("page")),
    })
