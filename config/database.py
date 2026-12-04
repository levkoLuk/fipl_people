"""Разбор PostgreSQL service URI для настроек Django."""

from urllib.parse import parse_qs, unquote, urlparse

POSTGRES_SCHEMES = {"postgres", "postgresql"}
SUPPORTED_OPTIONS = (
    "sslmode",
    "connect_timeout",
    "application_name",
    "options",
)


def postgres_config_from_url(url: str) -> dict:
    """Преобразует ``postgresql://...`` в конфигурацию Django.

    Поддерживаются схемы ``postgres``, ``postgresql`` и варианты с драйвером
    (``postgresql+psycopg``, ``postgresql+psycopg2``). Пароль и имя базы
    декодируются из percent-encoding. Параметры ``sslmode``,
    ``connect_timeout``, ``application_name`` и ``options`` переносятся в
    ``OPTIONS``.
    """
    raw = (url or "").strip()
    if not raw:
        raise ValueError("пустой DATABASE_URL")

    try:
        parsed = urlparse(raw)
    except ValueError as exc:
        raise ValueError(f"некорректный DATABASE_URL: {exc}") from exc

    scheme = parsed.scheme.split("+", 1)[0].lower()
    if scheme not in POSTGRES_SCHEMES:
        raise ValueError(
            "DATABASE_URL должен начинаться с postgres:// или postgresql://."
        )

    database = unquote(parsed.path.lstrip("/"))
    if not database:
        raise ValueError("в DATABASE_URL не указано имя базы данных.")

    try:
        port = str(parsed.port or 5432)
    except ValueError as exc:
        raise ValueError("в DATABASE_URL указан некорректный порт.") from exc

    query = parse_qs(parsed.query, keep_blank_values=False)
    options = {}
    for key in SUPPORTED_OPTIONS:
        values = query.get(key)
        if values and values[0]:
            options[key] = values[0]

    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": database,
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "",
        "PORT": port,
        "OPTIONS": options,
    }
