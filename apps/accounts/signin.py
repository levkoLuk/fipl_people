"""Вход по проверенному Google ID token, с привязкой к неизменному sub."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_safe

from apps.accounts import google
from apps.accounts.models import ExternalAccount, User, normalize_email_address
from apps.accounts.roles import RoleSyncError
from apps.accounts.services import ensure_member_role


def _google_configured():
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def _local_next(url):
    return url if url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts=set()) else ""


def _landing_for(user, next_url=""):
    """Куда направить пользователя после входа с учётом статуса одобрения."""
    if user.is_staff or user.is_superuser or user.is_approved:
        return next_url or reverse("accounts:dashboard")
    if user.approval_status == User.ApprovalStatus.REJECTED:
        return reverse("accounts:approval_rejected")
    return reverse("accounts:pending")


@transaction.atomic
def _account_for_claims(claims):
    address = claims.get("email")
    email = normalize_email_address(address) if isinstance(address, str) else ""
    uid = claims.get("sub")
    domain = settings.ALLOWED_EMAIL_DOMAIN
    if (
        claims.get("email_verified") is not True
        or not claims.get("hd")  # Адрес управляется Google Workspace.
        or email.rsplit("@", 1)[-1] != domain
        or not isinstance(uid, str)
        or not 0 < len(uid) <= 255
    ):
        raise ValidationError(f"Нужен подтверждённый Google-аккаунт @{domain}.")
    validate_email(email)

    user = User.objects.select_for_update().filter(email__iexact=email).first()
    account = ExternalAccount.objects.filter(
        provider=ExternalAccount.Provider.GOOGLE, provider_uid=uid,
    ).first()
    if user is not None and not user.is_active:
        raise ValidationError("Учётная запись заблокирована. Обратитесь к команде ФИПЛХАБа.")
    if account:
        if user is None or account.user_id != user.pk:
            raise ValidationError("Адрес учётной записи изменился. Обратитесь к команде ФИПЛХАБа.")
        if not account.email_verified:
            account.email_verified = True
            account.save(update_fields=["email_verified", "updated_at"])
        return user

    if user is None:
        user = User.objects.create_user(
            email, approval_status=User.ApprovalStatus.PENDING
        )
    elif (
        user.is_staff or user.is_superuser or user.last_login or user.has_usable_password()
        or user.external_accounts.exists() or user.user_permissions.exists()
    ):
        raise ValidationError("Этот адрес уже используется на сайте. Обратитесь к команде ФИПЛХАБа.")

    if user.approval_status == User.ApprovalStatus.APPROVED:
        ensure_member_role(user)
    ExternalAccount.objects.create(user=user, provider_uid=uid, email_verified=True)
    return user


@never_cache
@require_safe
def login_page(request):
    next_url = _local_next(request.GET.get("next", ""))
    if request.user.is_authenticated:
        return redirect(_landing_for(request.user, next_url))
    return render(request, "accounts/login.html", {
        "next": next_url,
        "google_configured": _google_configured(),
        "allowed_email_domain": settings.ALLOWED_EMAIL_DOMAIN,
    })


@never_cache
@require_POST
def google_start(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    if not _google_configured():
        return redirect("accounts:login")
    callback = request.build_absolute_uri(reverse("accounts:google_callback"))
    next_url = _local_next(request.POST.get("next", ""))
    return google.start(request, callback, next_url)


@never_cache
@require_GET
def google_callback(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    if not _google_configured():
        return redirect("accounts:login")
    try:
        claims, next_url = google.verified_identity(request)
        user = _account_for_claims(claims)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    except IntegrityError:
        messages.error(request, "Не удалось завершить вход через Google. Попробуйте ещё раз.")
    except Group.DoesNotExist:
        messages.error(request, "Регистрация пока недоступна. Обратитесь к команде ФИПЛХАБа.")
    except RoleSyncError:
        messages.error(request, "Регистрация пока недоступна. Обратитесь к команде ФИПЛХАБа.")
    else:
        login(request, user)
        return redirect(_landing_for(user, _local_next(next_url)))
    return redirect("accounts:login")
