"""Очередь одобрения учётных записей для модераторов."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.models import User
from apps.accounts.roles import RoleSyncError
from apps.accounts.services import approve_user, reject_user, reset_approval

STATUSES = (User.ApprovalStatus.PENDING, User.ApprovalStatus.REJECTED)


def _targets():
    return User.objects.filter(is_staff=False, is_superuser=False)


@login_required
@permission_required("accounts.approve_user", raise_exception=True)
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def approvals(request):
    if request.method == "POST":
        target = get_object_or_404(_targets(), pk=request.POST.get("user_id"))
        action = request.POST.get("action", "")
        note = (request.POST.get("note") or "").strip()
        try:
            if action == "approve":
                approve_user(target, actor=request.user)
            elif action == "reject":
                if not note:
                    messages.error(request, "Укажите причину отклонения.")
                    return redirect("moderation:approvals")
                reject_user(target, actor=request.user, note=note)
            elif action == "reset":
                reset_approval(target, actor=request.user)
            else:
                messages.error(request, "Неизвестное действие.")
                return redirect("moderation:approvals")
        except (RoleSyncError, ValidationError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Статус учётной записи обновлён.")
        return redirect("moderation:approvals")

    status = request.GET.get("status", User.ApprovalStatus.PENDING)
    if status not in STATUSES:
        status = User.ApprovalStatus.PENDING
    targets = (
        _targets()
        .filter(approval_status=status)
        .select_related("profile", "approval_reviewed_by")
        .order_by("date_joined", "pk")
    )
    return render(request, "moderation/approvals.html", {
        "page_obj": Paginator(targets, 20).get_page(request.GET.get("page")),
        "status": status,
        "pending_count": _targets()
        .filter(approval_status=User.ApprovalStatus.PENDING)
        .count(),
        "rejected_count": _targets()
        .filter(approval_status=User.ApprovalStatus.REJECTED)
        .count(),
    })
