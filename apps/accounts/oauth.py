"""Клиент Google OpenID Connect для Django-приложения.

Модуль намеренно не импортирует Authlib на уровне пакета: проект должен
запускаться и проходить ``manage.py check`` даже до установки дополнительной
зависимости. Ошибка конфигурации возникает только при попытке входа.
"""

from functools import lru_cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

GOOGLE_SERVER_METADATA_URL = (
    "https://accounts.google.com/.well-known/openid-configuration"
)
GOOGLE_SCOPES = "openid email profile"
GOOGLE_HTTP_TIMEOUT = (3.05, 10)


def google_oauth_configured() -> bool:
    """Сообщает, заданы ли все настройки для входа через Google."""
    return bool(
        (getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "") or "").strip()
        and (getattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "") or "").strip()
        and (getattr(settings, "GOOGLE_OAUTH_REDIRECT_URI", "") or "").strip()
    )


@lru_cache(maxsize=1)
def get_oauth():
    """Возвращает настроенный клиент Authlib для Google."""
    client_id = (getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "") or "").strip()
    client_secret = (
        getattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "") or ""
    ).strip()

    if not client_id or not client_secret:
        raise ImproperlyConfigured(
            "Для входа через Google задайте GOOGLE_OAUTH_CLIENT_ID и "
            "GOOGLE_OAUTH_CLIENT_SECRET."
        )

    try:
        from authlib.integrations.django_client import OAuth
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise ImproperlyConfigured(
            "Для входа через Google установите зависимости: "
            "pip install -r requirements.txt."
        ) from exc

    oauth = OAuth()
    oauth.register(
        name="google",
        client_id=client_id,
        client_secret=client_secret,
        server_metadata_url=GOOGLE_SERVER_METADATA_URL,
        client_kwargs={
            "scope": GOOGLE_SCOPES,
            "code_challenge_method": "S256",
            "default_timeout": GOOGLE_HTTP_TIMEOUT,
        },
    )
    return oauth
