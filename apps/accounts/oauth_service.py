"""Сопоставление подтверждённых данных Google с моделями accounts.

Сервис не зависит от Authlib и принимает уже проверенный набор claims
ID-токена. Это позволяет тестировать правила доступа без сетевых вызовов.
"""

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.accounts.models import ExternalAccount, User, normalize_email_address


class GoogleAuthError(Exception):
    """Данные Google не позволяют войти в приложение."""


def _is_true(value) -> bool:
    """Приводит булево утверждение из ID-токена к Python-значению."""
    if value is True:
        return True
    if value is False or value is None:
        return False
    return str(value).strip().lower() in {"true", "1"}


def _allowed_domain() -> str:
    domain = (getattr(settings, "ALLOWED_EMAIL_DOMAIN", "") or "").strip().lower()
    return domain.lstrip("@")


def _ensure_login_allowed(user: User) -> None:
    """Проверяет блокировку и политику доступа служебных учётных записей."""
    if not user.is_active:
        raise GoogleAuthError("Учётная запись заблокирована.")

    if (user.is_staff or user.is_superuser) and not getattr(
        settings, "GOOGLE_OAUTH_ALLOW_STAFF", False
    ):
        raise GoogleAuthError(
            "Служебные учётные записи входят в /admin/ только по паролю."
        )


def resolve_google_user(claims: dict) -> User:
    """Возвращает локального пользователя по проверенным claims Google.

    Правила:

    * email обязателен и должен принадлежать домену ``ALLOWED_EMAIL_DOMAIN``;
    * ``email_verified`` должен быть истинным;
    * повторный вход определяется по стабильному ``sub`` провайдера;
    * существующий локальный пользователь связывается по email, если к нему
      ещё не привязан другой аккаунт Google;
    * новый пользователь создаётся с непригодным паролем и без одобрения —
      администратор подтверждает учётную запись перед первым входом;
    * заблокированный, неодобренный пользователь и служебная учётная запись
      отклоняются.
    """
    if not isinstance(claims, dict):
        raise GoogleAuthError("Google не вернул данные профиля.")

    email = normalize_email_address(claims.get("email", ""))
    if not email:
        raise GoogleAuthError("Google не вернул адрес электронной почты.")
    if len(email) > 254:
        raise GoogleAuthError("Адрес электронной почты слишком длинный.")

    if not _is_true(claims.get("email_verified")):
        raise GoogleAuthError("Адрес электронной почты не подтверждён Google.")

    domain = _allowed_domain()
    if not domain:
        raise GoogleAuthError("Домен для входа через Google не настроен.")
    if email.rsplit("@", 1)[-1] != domain:
        raise GoogleAuthError(
            f"Разрешены только аккаунты в домене @{domain}."
        )

    provider_uid = str(claims.get("sub") or "").strip()
    if not provider_uid:
        raise GoogleAuthError("Google не вернул идентификатор пользователя.")
    if len(provider_uid) > 255:
        raise GoogleAuthError("Идентификатор пользователя Google слишком длинный.")

    with transaction.atomic():
        external = (
            ExternalAccount.objects.select_related("user")
            .filter(
                provider=ExternalAccount.Provider.GOOGLE,
                provider_uid=provider_uid,
            )
            .first()
        )

        if external is not None:
            user = external.user
            _ensure_login_allowed(user)
            if not external.email_verified:
                external.email_verified = True
                external.save(update_fields=["email_verified", "updated_at"])
        else:
            user = User.objects.select_for_update().filter(email=email).first()
            if user is None:
                try:
                    with transaction.atomic():
                        user = User.objects.create_user(
                            email=email,
                            is_approved=False,
                        )
                except IntegrityError:
                    # Параллельный первый вход уже создал пользователя.
                    user = User.objects.get(email=email)

            if ExternalAccount.objects.filter(
                user=user,
                provider=ExternalAccount.Provider.GOOGLE,
            ).exclude(provider_uid=provider_uid).exists():
                raise GoogleAuthError(
                    "К этой учётной записи уже привязан другой аккаунт Google. "
                    "Обратитесь к администратору."
                )

            _ensure_login_allowed(user)

            try:
                with transaction.atomic():
                    ExternalAccount.objects.create(
                        user=user,
                        provider=ExternalAccount.Provider.GOOGLE,
                        provider_uid=provider_uid,
                        email_verified=True,
                    )
            except IntegrityError:
                external = (
                    ExternalAccount.objects.select_related("user")
                    .filter(
                        provider=ExternalAccount.Provider.GOOGLE,
                        provider_uid=provider_uid,
                    )
                    .first()
                )
                if external is None:
                    raise GoogleAuthError(
                        "К этой учётной записи уже привязан другой аккаунт "
                        "Google. Обратитесь к администратору."
                    )
                user = external.user
                _ensure_login_allowed(user)

    if not user.is_approved:
        raise GoogleAuthError(
            "Учётная запись ожидает одобрения администратором."
        )

    return user
