"""Ограничение доступа для учётных записей, ожидающих одобрения."""

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import Resolver404, resolve

from apps.accounts.models import User

#: Маршруты, доступные неодобренному пользователю.
ALLOWED_VIEW_NAMES = {
    "accounts:login",
    "accounts:logout",
    "accounts:pending",
    "accounts:approval_rejected",
}


def _url_prefix(value: str) -> str:
    """Приводит STATIC_URL/MEDIA_URL к пути запроса с ведущим слешем."""
    if not value or "://" in value:
        return ""
    return "/" + value.lstrip("/")


class ApprovalGateMiddleware:
    """Блокирует все страницы, кроме статуса одобрения и выхода.

    Гости сохраняют публичный доступ к каталогу. Персонал и суперпользователи
    обходят проверку, чтобы команда не могла заблокировать сама себя.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.allowed_prefixes = tuple(
            prefix
            for prefix in (
                _url_prefix(settings.STATIC_URL),
                _url_prefix(settings.MEDIA_URL),
            )
            if prefix
        )

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            if not user.is_active:
                logout(request)
                return redirect(settings.LOGIN_URL)
            restricted = not (
                user.is_staff
                or user.is_superuser
                or user.approval_status == User.ApprovalStatus.APPROVED
            )
            if restricted and not self._is_allowed(request):
                if user.approval_status == User.ApprovalStatus.REJECTED:
                    return redirect("accounts:approval_rejected")
                return redirect("accounts:pending")
        return self.get_response(request)

    def _is_allowed(self, request) -> bool:
        path = request.path_info
        if any(path.startswith(prefix) for prefix in self.allowed_prefixes):
            return True
        try:
            match = resolve(path)
        except Resolver404:
            return False
        return match.view_name in ALLOWED_VIEW_NAMES
