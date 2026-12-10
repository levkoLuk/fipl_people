"""Настройки Django-проекта FIPLPEOPLE.RU.

Параметры читаются из переменных окружения. Дополнительно поддерживается файл
``.env`` в корне проекта (см. ``.env.example``): он загружается модулем
:mod:`config.env` до чтения настроек, при этом настоящие переменные окружения
имеют приоритет.

Целевая СУБД — PostgreSQL. Для локальных проверок без сервера PostgreSQL
можно переключиться на SQLite: ``DJANGO_DB_ENGINE=sqlite``.
"""

import os
import re
from datetime import date
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.env import load_env_file

BASE_DIR = Path(__file__).resolve().parent.parent

#: Путь к загруженному файлу ``.env`` (``None``, если файла нет).
LOADED_ENV_FILE = load_env_file(BASE_DIR)


def env_bool(name: str, default: bool = False) -> bool:
    """Читает логическое значение из переменной среды."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: tuple[str, ...] = ()) -> list[str]:
    """Читает список значений, разделённых запятой."""
    raw = os.getenv(name)
    if not raw:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def env_month_day(name: str, default: str) -> tuple[int, int] | None:
    """Читает дату сезонного периода в формате ``ММ-ДД``.

    Пустое значение отключает сезонное оформление. Некорректная дата
    останавливает запуск, чтобы ошибка конфигурации не проявлялась в рантайме.
    """
    raw = os.getenv(name, default).strip()
    if not raw:
        return None
    try:
        month, day = (int(part) for part in raw.split("-", 1))
        date(2000, month, day)
    except ValueError as exc:
        raise ImproperlyConfigured(
            f"{name} должен быть в формате ММ-ДД, получено {raw!r}."
        ) from exc
    return month, day


DEBUG = env_bool("DJANGO_DEBUG", True)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY обязателен при DJANGO_DEBUG=false."
        )
    SECRET_KEY = "dev-only-insecure-key-change-me"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ("localhost", "127.0.0.1"))
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "config.admin.FiplAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Приложения проекта FIPLPEOPLE.RU.
    "apps.accounts",
    "apps.catalog",
    "apps.content",
    "apps.moderation",
    "apps.notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.ApprovalGateMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "config.theme.christmas_theme",
                "config.version.footer_version",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# База данных
# ---------------------------------------------------------------------------
# Целевая СУБД — PostgreSQL. Значение DJANGO_DB_ENGINE=sqlite предназначено
# только для локальных проверок и автотестов на машинах без сервера PostgreSQL.
DB_ENGINE = os.getenv("DJANGO_DB_ENGINE", "postgresql").strip().lower()

if DB_ENGINE == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": os.getenv("DJANGO_DB_NAME", str(BASE_DIR / "db.sqlite3")),
            "OPTIONS": {"timeout": 20},
        }
    }
elif DB_ENGINE in {"postgresql", "postgres", "psql"}:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("POSTGRES_DB", "fiplpeople"),
            "USER": os.getenv("POSTGRES_USER", "fiplpeople"),
            "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
            "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": int(os.getenv("POSTGRES_CONN_MAX_AGE", "60")),
            # Проверять живость переиспользуемого соединения перед запросом:
            # облачный PostgreSQL может разорвать соединение (failover,
            # обслуживание, сеть), и без этой проверки первый запрос после
            # разрыва падает с OperationalError.
            "CONN_HEALTH_CHECKS": env_bool("POSTGRES_CONN_HEALTH_CHECKS", True),
            "OPTIONS": {
                "connect_timeout": int(
                    os.getenv("POSTGRES_CONNECT_TIMEOUT", "10")
                )
            },
            "TEST": {"NAME": os.getenv("POSTGRES_TEST_DB", "test_fiplpeople")},
        }
    }
    if env_bool("POSTGRES_REQUIRE_SSL", True):
        DATABASES["default"]["OPTIONS"]["sslmode"] = os.getenv(
            "POSTGRES_SSLMODE", "prefer"
        )
else:
    raise ImproperlyConfigured(
        f"Неподдерживаемое значение DJANGO_DB_ENGINE={DB_ENGINE!r}. "
        "Допустимо: 'postgresql' или 'sqlite'."
    )

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Аутентификация
# ---------------------------------------------------------------------------
# Пользовательская модель с email в качестве идентификатора.
AUTH_USER_MODEL = "accounts.User"

# Штатные группы и разрешения Django — единственный механизм ролей.
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
]
LOGIN_URL = "accounts:login"

# Пользователи входят через Google (см. ExternalAccount); пароли для них
# не задаются (set_unusable_password). Валидаторы применяются только к
# служебным учётным записям персонала, создаваемым через createsuperuser.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Интернационализация
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "ru-ru"
TIME_ZONE = "Asia/Novosibirsk"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Сезонное оформление
# ---------------------------------------------------------------------------
# Период указан в формате ММ-ДД и повторяется каждый год; диапазон может
# переходить через границу года. Пустое значение отключает оформление.
CHRISTMAS_THEME_START = env_month_day("CHRISTMAS_THEME_START", "12-15")
CHRISTMAS_THEME_END = env_month_day("CHRISTMAS_THEME_END", "01-14")

# ---------------------------------------------------------------------------
# Версия в подвале сайта
# ---------------------------------------------------------------------------
# off — скрыть; git — короткий SHA текущего коммита; file — значение из
# version.txt; auto — version.txt, если он заполнен, иначе короткий SHA.
FOOTER_VERSION_SOURCE = os.getenv("FOOTER_VERSION_SOURCE", "auto").strip().lower()
if FOOTER_VERSION_SOURCE not in {"off", "git", "file", "auto"}:
    raise ImproperlyConfigured(
        "FOOTER_VERSION_SOURCE должен быть одним из: off, git, file, auto; "
        f"получено {FOOTER_VERSION_SOURCE!r}."
    )

# ---------------------------------------------------------------------------
# Статические файлы и пользовательские загрузки
# ---------------------------------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = Path(os.getenv("DJANGO_MEDIA_ROOT", str(BASE_DIR / "media")))

MEDIA_STORAGE = os.getenv("DJANGO_MEDIA_STORAGE", "local" if DEBUG else "").strip().lower()
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
if MEDIA_STORAGE == "yandex":
    from botocore.config import Config

    media_options = {
        "private_bucket": "YANDEX_STORAGE_PRIVATE_BUCKET",
        "public_bucket": "YANDEX_STORAGE_PUBLIC_BUCKET",
        "access_key": "YANDEX_STORAGE_ACCESS_KEY_ID",
        "secret_key": "YANDEX_STORAGE_SECRET_ACCESS_KEY",
    }
    options = {key: os.getenv(env, "").strip() for key, env in media_options.items()}
    if missing := [env for key, env in media_options.items() if not options[key]]:
        raise ImproperlyConfigured("Missing Yandex media settings: " + ", ".join(missing))
    for key in ("private_bucket", "public_bucket"):
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", options[key]):
            raise ImproperlyConfigured(f"{media_options[key]} must be a bucket name, not a URL or path.")
    if options["private_bucket"] == options["public_bucket"]:
        raise ImproperlyConfigured("Public and private media buckets must be distinct.")
    region = os.getenv("YANDEX_STORAGE_REGION", "ru-central1").strip()
    if not region:
        raise ImproperlyConfigured("YANDEX_STORAGE_REGION must not be empty.")
    common_options = {
        "access_key": options["access_key"],
        "secret_key": options["secret_key"],
        "endpoint_url": "https://storage.yandexcloud.net",
        "region_name": region,
        "signature_version": "s3v4",
        "addressing_style": "path",
        "client_config": Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
        "default_acl": None,
        "file_overwrite": False,
        "object_parameters": {"CacheControl": "private, no-store"},
        "querystring_auth": True,
        "querystring_expire": 60,
    }
    STORAGES["default"] = {
        "BACKEND": "config.media.YandexMediaStorage",
        "OPTIONS": {**common_options, "bucket_name": options["private_bucket"]},
    }
    STORAGES["public_media"] = {
        "BACKEND": "config.media.YandexMediaStorage",
        "OPTIONS": {**common_options, "bucket_name": options["public_bucket"]},
    }
    if os.getenv("DJANGO_STATIC_STORAGE", "yandex") == "yandex":
        release = os.getenv("FIPLHUB_RELEASE_SHA", "")
        if not re.fullmatch(r"[0-9a-f]{40}", release):
            raise ImproperlyConfigured("FIPLHUB_RELEASE_SHA must be a full lowercase commit SHA for cloud static files.")
        STORAGES["staticfiles"] = {
            "BACKEND": "storages.backends.s3.S3Storage",
            "OPTIONS": {
                **common_options, "bucket_name": options["public_bucket"],
                "location": f"static/{release}", "querystring_auth": False,
                "file_overwrite": True, "object_parameters": {"CacheControl": "public, max-age=31536000, immutable"},
            },
        }
    elif os.getenv("DJANGO_STATIC_STORAGE") != "local":
        raise ImproperlyConfigured("DJANGO_STATIC_STORAGE must be 'local' or 'yandex'.")
elif MEDIA_STORAGE != "local":
    raise ImproperlyConfigured("DJANGO_MEDIA_STORAGE must be 'local' or 'yandex'.")

# Учебные материалы (PDF, DOCX, ZIP, DJVU) могут быть крупными: файлы
# целиком уходят в файловое хранилище, в БД остаются только метаданные.
FILE_UPLOAD_MAX_MEMORY_SIZE = int(
    os.getenv("FILE_UPLOAD_MAX_MEMORY_SIZE", str(10 * 1024 * 1024))
)
DATA_UPLOAD_MAX_MEMORY_SIZE = int(
    os.getenv("DATA_UPLOAD_MAX_MEMORY_SIZE", str(25 * 1024 * 1024))
)

# Ограничение размера одного прикреплённого файла (байт).
MAX_ATTACHMENT_SIZE_BYTES = int(
    os.getenv("MAX_ATTACHMENT_SIZE_BYTES", str(400 * 1024 * 1024))
)

# ---------------------------------------------------------------------------
# AI-подсказки для описаний материалов
# ---------------------------------------------------------------------------
# Интеграция необязательна: при пустых значениях подсказки скрыты, а endpoint
# возвращает 503. Отсутствие настроек не останавливает запуск приложения.
AI_ENABLED = env_bool("AI_ENABLED", True)
AI_BASE_URL = os.getenv("AI_BASE_URL", "").strip()
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_TEXT_MODEL = os.getenv("AI_TEXT_MODEL", "").strip()
AI_VISION_MODEL = os.getenv("AI_VISION_MODEL", "").strip()
# Необязательные переопределения для модели распознавания изображений.
AI_VISION_BASE_URL = os.getenv("AI_VISION_BASE_URL", "").strip()
AI_VISION_API_KEY = os.getenv("AI_VISION_API_KEY", "").strip()
AI_TIMEOUT_SECONDS = int(os.getenv("AI_TIMEOUT_SECONDS", "30"))
# Предел размера одного файла для AI-подсказок. Совпадает с лимитом вложения:
# обработка всё равно ограничена числом страниц и символов, поэтому файл,
# допустимый при загрузке материала, должен приниматься и здесь.
AI_MAX_FILE_BYTES = int(
    os.getenv(
        "AI_MAX_FILE_BYTES",
        str(MAX_ATTACHMENT_SIZE_BYTES or 400 * 1024 * 1024),
    )
)
AI_MAX_FILES = int(os.getenv("AI_MAX_FILES", "10"))
AI_MAX_TEXT_CHARS = int(os.getenv("AI_MAX_TEXT_CHARS", "20000"))
AI_MAX_VISION_PAGES = int(os.getenv("AI_MAX_VISION_PAGES", "3"))
AI_MAX_SUMMARY_CHARS = int(os.getenv("AI_MAX_SUMMARY_CHARS", "400"))
# Для больших файлов в AI отправляется только выборка: несколько страниц,
# изображений и тысяч символов, чтобы не перегружать запрос.
AI_LARGE_FILE_BYTES = int(os.getenv("AI_LARGE_FILE_BYTES", str(25 * 1024 * 1024)))
AI_LARGE_FILE_SAMPLE_CHARS = int(os.getenv("AI_LARGE_FILE_SAMPLE_CHARS", "4000"))
AI_LARGE_FILE_SAMPLE_PAGES = int(os.getenv("AI_LARGE_FILE_SAMPLE_PAGES", "3"))
AI_LARGE_FILE_READ_BYTES = int(os.getenv("AI_LARGE_FILE_READ_BYTES", str(64 * 1024)))

# ---------------------------------------------------------------------------
# Семантический поиск (RAG) по опубликованным материалам
# ---------------------------------------------------------------------------
# Все параметры необязательны: при выключенном RAG_ENABLED, отсутствии ключа
# Gemini или базе не на PostgreSQL поиск остаётся прежним (по ключевым словам),
# а индексация при публикации не выполняется. Размерность зафиксирована
# миграцией: смена модели требует новой миграции и полной переиндексации.
RAG_ENABLED = env_bool("RAG_ENABLED", False)
AI_EMBEDDING_BASE_URL = os.getenv(
    "AI_EMBEDDING_BASE_URL",
    os.getenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"),
).strip()
AI_EMBEDDING_API_KEY = os.getenv("AI_EMBEDDING_API_KEY", "").strip()
AI_EMBEDDING_MODEL = os.getenv("AI_EMBEDDING_MODEL", "gemini-embedding-2").strip()
# openai — шлюз с POST {base}/embeddings и Authorization: Bearer;
# gemini — нативный batchEmbedContents с x-goog-api-key.
AI_EMBEDDING_API_STYLE = os.getenv("AI_EMBEDDING_API_STYLE", "openai").strip().lower()
AI_EMBEDDING_SEND_DIMENSIONS = env_bool("AI_EMBEDDING_SEND_DIMENSIONS", True)
AI_EMBEDDING_SEND_TASK_TYPE = env_bool("AI_EMBEDDING_SEND_TASK_TYPE", False)
# skip (по умолчанию для OpenAI-совместимых шлюзов), data_url или inline.
AI_EMBEDDING_IMAGE_INPUT = os.getenv(
    "AI_EMBEDDING_IMAGE_INPUT", "skip"
).strip().lower()
AI_EMBEDDING_ENCODING_FORMAT = os.getenv(
    "AI_EMBEDDING_ENCODING_FORMAT", "float"
).strip()
AI_EMBEDDING_DIMENSIONS = int(os.getenv("AI_EMBEDDING_DIMENSIONS", "1536"))
AI_EMBEDDING_TIMEOUT_SECONDS = int(os.getenv("AI_EMBEDDING_TIMEOUT_SECONDS", "30"))
AI_EMBEDDING_TASK_DOCUMENT = os.getenv(
    "AI_EMBEDDING_TASK_DOCUMENT", "RETRIEVAL_DOCUMENT"
).strip()
AI_EMBEDDING_TASK_QUERY = os.getenv(
    "AI_EMBEDDING_TASK_QUERY", "RETRIEVAL_QUERY"
).strip()
# Размер пакета для batchEmbedContents: изображения и страницы PDF тяжелее
# текста, поэтому пакеты меньше.
AI_EMBED_BATCH_SIZE = int(os.getenv("AI_EMBED_BATCH_SIZE", "6"))
AI_EMBED_TEXT_BATCH_SIZE = int(os.getenv("AI_EMBED_TEXT_BATCH_SIZE", "20"))
RAG_TEXT_CHUNK_CHARS = int(os.getenv("RAG_TEXT_CHUNK_CHARS", "1500"))
RAG_TEXT_OVERLAP_CHARS = int(os.getenv("RAG_TEXT_OVERLAP_CHARS", "200"))
RAG_PDF_DPI = int(os.getenv("RAG_PDF_DPI", "120"))
RAG_IMAGE_MAX_DIMENSION = int(os.getenv("RAG_IMAGE_MAX_DIMENSION", "1600"))
RAG_MAX_FILE_BYTES = int(os.getenv("RAG_MAX_FILE_BYTES", str(400 * 1024 * 1024)))
RAG_MAX_PDF_PAGES = int(os.getenv("RAG_MAX_PDF_PAGES", "300"))
RAG_PUBLISH_MAX_PAGES = int(os.getenv("RAG_PUBLISH_MAX_PAGES", "20"))
RAG_PUBLISH_MAX_FILE_BYTES = int(
    os.getenv("RAG_PUBLISH_MAX_FILE_BYTES", str(50 * 1024 * 1024))
)
RAG_PUBLISH_BUDGET_SECONDS = int(os.getenv("RAG_PUBLISH_BUDGET_SECONDS", "45"))
RAG_VECTOR_CANDIDATES = int(os.getenv("RAG_VECTOR_CANDIDATES", "50"))
RAG_KEYWORD_CANDIDATES = int(os.getenv("RAG_KEYWORD_CANDIDATES", "50"))
RAG_QUERY_TIMEOUT_SECONDS = int(os.getenv("RAG_QUERY_TIMEOUT_SECONDS", "5"))
RAG_RESULT_LIMIT = int(os.getenv("RAG_RESULT_LIMIT", "12"))

# ---------------------------------------------------------------------------
# Почта (уведомления и обращения администрации)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = os.getenv(
    "DJANGO_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
DEFAULT_FROM_EMAIL = os.getenv("DJANGO_DEFAULT_FROM_EMAIL", "noreply@fiplpeople.ru")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# Домен, которому должны принадлежать подтверждённые адреса Google-аккаунтов.
ALLOWED_EMAIL_DOMAIN = os.getenv("ALLOWED_EMAIL_DOMAIN", "g.nsu.ru").strip().lower()
GOOGLE_OAUTH_CLIENT_ID = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
GOOGLE_OAUTH_CLIENT_SECRET = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()

# ---------------------------------------------------------------------------
# Безопасность (активируется на production-окружении)
# ---------------------------------------------------------------------------
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True

if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", True)
    CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", True)
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
