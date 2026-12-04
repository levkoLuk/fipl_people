"""Представления входа через Google OpenID Connect."""

import logging

from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.oauth import get_oauth, google_oauth_configured
from apps.accounts.oauth_service import GoogleAuthError, resolve_google_user

logger = logging.getLogger(__name__)
NEXT_SESSION_KEY = "google_oauth_next"


def _safe_next_url(request: HttpRequest, candidate: str) -> str:
    """Возвращает безопасный адрес возврата или пустую строку."""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def _auth_error(request: HttpRequest, message: str, status: int) -> HttpResponse:
    return render(
        request,
        "accounts/auth_error.html",
        {"message": message},
        status=status,
    )


@never_cache
def login_page(request: HttpRequest) -> HttpResponse:
    """Страница с кнопкой входа через Google."""
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(
        request,
        "accounts/login.html",
        {
            "allowed_email_domain": (
                getattr(settings, "ALLOWED_EMAIL_DOMAIN", "") or ""
            )
            .strip()
            .lstrip("@"),
            "google_oauth_configured": google_oauth_configured(),
        },
    )


@never_cache
@require_GET
def google_login(request: HttpRequest) -> HttpResponse:
    """Начинает authorization code flow в Google."""
    try:
        oauth = get_oauth()
        redirect_uri = (
            getattr(settings, "GOOGLE_OAUTH_REDIRECT_URI", "") or ""
        ).strip()
        if not redirect_uri:
            raise ImproperlyConfigured("Не задан GOOGLE_OAUTH_REDIRECT_URI.")

        next_url = _safe_next_url(request, request.GET.get("next", ""))
        if next_url:
            request.session[NEXT_SESSION_KEY] = next_url
        else:
            request.session.pop(NEXT_SESSION_KEY, None)

        return oauth.google.authorize_redirect(
            request,
            redirect_uri,
            prompt="select_account",
            access_type="online",
        )
    except ImproperlyConfigured:
        logger.exception("Google OAuth is not configured")
        return _auth_error(
            request,
            "Вход через Google не настроен. Обратитесь к администратору.",
            status=503,
        )
    except Exception:
        logger.exception("Google OAuth redirect failed")
        return _auth_error(
            request,
            "Не удалось связаться с Google. Попробуйте ещё раз.",
            status=502,
        )


@never_cache
@require_GET
def google_callback(request: HttpRequest) -> HttpResponse:
    """Принимает код авторизации и создаёт локальную сессию."""
    if request.GET.get("error"):
        return _auth_error(
            request,
            "Вход через Google отменён или отклонён.",
            status=400,
        )

    try:
        oauth = get_oauth()
    except ImproperlyConfigured:
        logger.exception("Google OAuth is not configured")
        return _auth_error(
            request,
            "Вход через Google не настроен. Обратитесь к администратору.",
            status=503,
        )

    try:
        token = oauth.google.authorize_access_token(request)
    except Exception:
        return _auth_error(
            request,
            "Не удалось завершить вход через Google. Попробуйте ещё раз.",
            status=400,
        )

    claims = token.get("userinfo")
    if not isinstance(claims, dict):
        return _auth_error(
            request,
            "Google не вернул данные профиля.",
            status=400,
        )

    try:
        user = resolve_google_user(claims)
    except GoogleAuthError as exc:
        return _auth_error(request, str(exc), status=403)

    login(
        request,
        user,
        backend="django.contrib.auth.backends.ModelBackend",
    )

    next_url = _safe_next_url(
        request,
        request.session.pop(NEXT_SESSION_KEY, ""),
    )
    return redirect(next_url or settings.LOGIN_REDIRECT_URL)


@login_required
def profile(request: HttpRequest) -> HttpResponse:
    """Минимальная страница после входа."""
    return render(request, "accounts/profile.html")
