"""Системные проверки настроек входа через Google."""

from urllib.parse import urlparse

from django.conf import settings
from django.core.checks import Error, Tags, register

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _clean(name: str) -> str:
    return (getattr(settings, name, "") or "").strip()


@register(Tags.security)
def google_oauth_checks(app_configs, **kwargs):
    """Проверяет полноту и production-безопасность OAuth-настроек."""
    client_id = _clean("GOOGLE_OAUTH_CLIENT_ID")
    client_secret = _clean("GOOGLE_OAUTH_CLIENT_SECRET")
    redirect_uri = _clean("GOOGLE_OAUTH_REDIRECT_URI")

    if not client_id and not client_secret:
        return []

    errors = []
    if not client_id:
        errors.append(
            Error(
                "Не задан GOOGLE_OAUTH_CLIENT_ID.",
                hint="Скопируйте client ID из Google Cloud Console.",
                id="accounts.E001",
            )
        )
    if not client_secret:
        errors.append(
            Error(
                "Не задан GOOGLE_OAUTH_CLIENT_SECRET.",
                hint="Скопируйте client secret из Google Cloud Console.",
                id="accounts.E002",
            )
        )
    if not redirect_uri:
        errors.append(
            Error(
                "Не задан GOOGLE_OAUTH_REDIRECT_URI.",
                hint="Укажите адрес /accounts/google/callback/ из Google Cloud Console.",
                id="accounts.E003",
            )
        )
        return errors

    parsed = urlparse(redirect_uri)
    if not getattr(settings, "DEBUG", False):
        if parsed.scheme != "https":
            errors.append(
                Error(
                    "GOOGLE_OAUTH_REDIRECT_URI должен использовать HTTPS.",
                    hint="Google принимает production callback только по HTTPS.",
                    id="accounts.E004",
                )
            )
        if (parsed.hostname or "").lower() in LOCAL_HOSTS:
            errors.append(
                Error(
                    "GOOGLE_OAUTH_REDIRECT_URI указывает на localhost.",
                    hint="Для production укажите публичный адрес сайта.",
                    id="accounts.E005",
                )
            )
    return errors
