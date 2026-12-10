"""Семантический поиск (RAG) по опубликованным материалам.

Модуль отвечает за три вещи:

* обращение к Gemini Embedding 2 (``batchEmbedContents``) для текста и
  изображений;
* построение и сохранение фрагментов (:class:`~apps.content.models.ContentChunk`)
  для опубликованной редакции;
* вспомогательные функции гибридного поиска (векторная выдача и слияние RRF).

Инварианты:

* в журнал попадают только метаданные (id редакции, вид источника, число
  фрагментов, модель, длительность, класс ошибки) — никогда текст, изображения,
  эмбеддинги, поисковый запрос или ключ;
* сбой провайдера не ломает публикацию: :func:`index_version` возвращает
  состояние ``failed``/``partial``, а вызывающая сторона не получает исключения;
* индексация идемпотентна: неизменившиеся фрагменты (по хешу) не пересчитываются,
  устаревшие удаляются только после успешного прохода;
* векторный поиск выполняется только на PostgreSQL с расширением ``vector``;
  на SQLite и при выключенном RAG остаётся поиск по ключевым словам.
"""

import base64
import contextlib
import hashlib
import io
import json
import logging
import math
import os
import pathlib
import tempfile
import time
from dataclasses import dataclass

import requests
from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.content import ai
from apps.content.models import (
    ArticleVersion,
    ContentChunk,
    FileAttachment,
    VersionIndexState,
)

logger = logging.getLogger(__name__)

FIXED_DIMENSIONS = 1536
TEXT_SUFFIXES = frozenset({".docx", ".pptx", ".txt", ".md", ".rtf", ".odt"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".tif", ".tiff"})
SNIPPET_CHARS = 240
RRF_K = 60
LARGE_PDF_BYTES = 32 * 1024 * 1024
STREAM_BLOCK_BYTES = 1024 * 1024

_extension_cache: dict[str, bool] = {}


class EmbeddingError(Exception):
    """Базовая ошибка клиента эмбеддингов."""


class EmbeddingNotConfigured(EmbeddingError):
    """Не заданы ключ, модель или базовый URL."""


class EmbeddingTimeout(EmbeddingError):
    """Провайдер не ответил за отведённое время."""


class EmbeddingProviderError(EmbeddingError):
    """Сетевой сбой, HTTP-ошибка или исчерпанные повторы."""


class EmbeddingResponseError(EmbeddingError):
    """Некорректный или неполный ответ провайдера."""


class _AttachmentTooLarge(Exception):
    """Вложение больше допустимого размера для индексации."""


def _setting(name: str, default=None):
    return getattr(settings, name, default)


def _nonempty(value) -> bool:
    return bool(str(value or "").strip())


def embedding_model() -> str:
    return str(_setting("AI_EMBEDDING_MODEL", "")).strip()


def embedding_dimensions() -> int:
    try:
        return int(_setting("AI_EMBEDDING_DIMENSIONS", FIXED_DIMENSIONS))
    except (TypeError, ValueError):
        return -1


API_STYLES = frozenset({"openai", "gemini"})


def embedding_api_style() -> str:
    """``openai`` для шлюза с ``/embeddings``, ``gemini`` для нативного API."""
    return str(_setting("AI_EMBEDDING_API_STYLE", "openai")).strip().lower()


def embedding_configured() -> bool:
    """Настройки эмбеддингов заданы и размерность зафиксирована."""
    return bool(
        embedding_api_style() in API_STYLES
        and _nonempty(_setting("AI_EMBEDDING_BASE_URL", ""))
        and _nonempty(_embedding_key())
        and _nonempty(embedding_model())
        and embedding_dimensions() == FIXED_DIMENSIONS
    )


def image_embedding_enabled() -> bool:
    """Поддерживает ли выбранный режим эмбеддинги изображений.

    Нативный Gemini принимает изображения всегда. OpenAI-совместимые шлюзы
    часто умеют только текст, поэтому по умолчанию изображения пропускаются;
    ``AI_EMBEDDING_IMAGE_INPUT=data_url`` включает мультимодальную попытку.
    """
    if embedding_api_style() == "gemini":
        return True
    mode = str(_setting("AI_EMBEDDING_IMAGE_INPUT", "skip")).strip().lower()
    return mode in {"data_url", "auto", "inline"}


def _embedding_key() -> str:
    return str(
        _setting("AI_EMBEDDING_API_KEY", "") or _setting("AI_API_KEY", "")
    ).strip()


def _embedding_base_url() -> str:
    return str(_setting("AI_EMBEDDING_BASE_URL", "")).strip().rstrip("/")


def reset_rag_cache() -> None:
    """Сбрасывает кеш проверки расширения (используется тестами)."""
    _extension_cache.clear()


def _vector_extension_available() -> bool:
    alias = connection.alias
    if alias in _extension_cache:
        return _extension_cache[alias]
    if connection.vendor != "postgresql":
        _extension_cache[alias] = False
        return False
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            available = cursor.fetchone() is not None
    except Exception:  # pragma: no cover - зависит от состояния БД
        available = False
    _extension_cache[alias] = available
    return available


def rag_available() -> bool:
    """Полная проверка доступности семантического поиска.

    Не выполняет сетевых вызовов. Проверка расширения кешируется на процесс.
    """
    if not (_setting("AI_ENABLED", False) and _setting("RAG_ENABLED", False)):
        return False
    if connection.vendor != "postgresql":
        return False
    if not embedding_configured():
        return False
    return _vector_extension_available()


def backfill_available() -> bool:
    """Условия для явного запуска команды дозаполнения."""
    return connection.vendor == "postgresql" and embedding_configured()


# ---------------------------------------------------------------------------
# Клиент эмбеддингов
# ---------------------------------------------------------------------------


def _timeout() -> float:
    try:
        return max(1.0, float(_setting("AI_EMBEDDING_TIMEOUT_SECONDS", 30)))
    except (TypeError, ValueError):
        return 30.0


def _batch_size(setting_name: str, default: int) -> int:
    try:
        return max(1, int(_setting(setting_name, default)))
    except (TypeError, ValueError):
        return default


def _embedding_url() -> str:
    base = _embedding_base_url()
    if embedding_api_style() == "gemini":
        return f"{base}/models/{embedding_model()}:batchEmbedContents"
    if base.endswith("/embeddings"):
        return base
    return f"{base}/embeddings"


def _headers() -> dict:
    if embedding_api_style() == "gemini":
        return {
            "x-goog-api-key": _embedding_key(),
            "Content-Type": "application/json",
        }
    return {
        "Authorization": f"Bearer {_embedding_key()}",
        "Content-Type": "application/json",
    }


def _gemini_item(part: dict, task_type: str) -> dict:
    item = {
        "model": f"models/{embedding_model()}",
        "content": {"parts": [part]},
        "outputDimensionality": FIXED_DIMENSIONS,
    }
    if task_type:
        item["taskType"] = task_type
    return item


def _openai_input_type(task_type: str) -> str:
    normalized = str(task_type or "").strip().upper()
    if normalized in {"RETRIEVAL_QUERY", "SEARCH_QUERY"}:
        return "search_query"
    if normalized in {"RETRIEVAL_DOCUMENT", "SEARCH_DOCUMENT"}:
        return "search_document"
    return ""


def _openai_body() -> dict:
    body = {"model": embedding_model()}
    if bool(_setting("AI_EMBEDDING_SEND_DIMENSIONS", True)):
        body["dimensions"] = FIXED_DIMENSIONS
    encoding = str(_setting("AI_EMBEDDING_ENCODING_FORMAT", "float")).strip()
    if encoding:
        body["encoding_format"] = encoding
    return body


def _with_input_type(body: dict, task_type: str) -> dict:
    if bool(_setting("AI_EMBEDDING_SEND_TASK_TYPE", False)):
        input_type = _openai_input_type(task_type)
        if input_type:
            body["input_type"] = input_type
    return body


def _text_body(texts: list[str], task_type: str) -> dict:
    if embedding_api_style() == "gemini":
        return {
            "requests": [
                _gemini_item({"text": text}, task_type) for text in texts
            ]
        }
    body = _openai_body()
    body["input"] = list(texts)
    return _with_input_type(body, task_type)


def _data_url(data: bytes, mime_type: str) -> str:
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type or 'image/jpeg'};base64,{encoded}"


def _image_body(items: list[tuple[bytes, str]], task_type: str) -> dict:
    if embedding_api_style() == "gemini":
        return {
            "requests": [
                _gemini_item(
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(data).decode("ascii"),
                        }
                    },
                    task_type,
                )
                for data, mime_type in items
            ]
        }
    body = _openai_body()
    body["input"] = [
        {"type": "image_url", "image_url": {"url": _data_url(data, mime_type)}}
        for data, mime_type in items
    ]
    return _with_input_type(body, task_type)


def _post_batch(
    body: dict, *, expected: int, timeout: float | None = None
) -> list[list[float]]:
    if not embedding_configured():
        raise EmbeddingNotConfigured()
    started = time.monotonic()
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            response = requests.post(
                _embedding_url(),
                json=body,
                headers=_headers(),
                timeout=timeout if timeout is not None else _timeout(),
            )
        except requests.Timeout as exc:
            raise EmbeddingTimeout("Таймаут провайдера эмбеддингов.") from exc
        except requests.RequestException as exc:
            raise EmbeddingProviderError(
                "Сетевой сбой провайдера эмбеддингов."
            ) from exc

        if response.status_code == 200:
            vectors = _parse_response(response, expected=expected)
            logger.info(
                "RAG embed: style=%s model=%s count=%s duration=%.2fs",
                embedding_api_style(),
                embedding_model(),
                expected,
                time.monotonic() - started,
            )
            return vectors

        if response.status_code == 429 or 500 <= response.status_code < 600:
            last_error = EmbeddingProviderError(
                f"Провайдер эмбеддингов вернул HTTP {response.status_code}."
            )
            if attempt < 2:
                time.sleep(min(2 ** attempt, 8))
                continue
            raise last_error

        logger.warning("RAG embed: провайдер вернул HTTP %s", response.status_code)
        raise EmbeddingProviderError(
            f"Провайдер эмбеддингов вернул HTTP {response.status_code}."
        )

    raise last_error or EmbeddingProviderError("Провайдер эмбеддингов недоступен.")


def _vector_values(item) -> list | None:
    if isinstance(item, list):
        return item
    if not isinstance(item, dict):
        return None
    values = item.get("values")
    if isinstance(values, list):
        return values
    embedding = item.get("embedding")
    if isinstance(embedding, list):
        return embedding
    if isinstance(embedding, dict) and isinstance(embedding.get("values"), list):
        return embedding["values"]
    return None


def _parse_response(response, *, expected: int) -> list[list[float]]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise EmbeddingResponseError("Провайдер вернул некорректный JSON.") from exc
    if not isinstance(payload, dict):
        raise EmbeddingResponseError("Провайдер вернул некорректный ответ.")

    raw = payload.get("embeddings")
    if isinstance(raw, list):
        entries = raw
    else:
        data = payload.get("data")
        if not isinstance(data, list):
            raise EmbeddingResponseError("Провайдер вернул некорректный ответ.")
        entries = sorted(
            data,
            key=lambda item: item.get("index", 0) if isinstance(item, dict) else 0,
        )
    if len(entries) != expected:
        raise EmbeddingResponseError("Провайдер вернул неверное число векторов.")

    vectors: list[list[float]] = []
    for item in entries:
        values = _vector_values(item)
        if not isinstance(values, list) or len(values) != FIXED_DIMENSIONS:
            raise EmbeddingResponseError("Вектор неверной размерности.")
        try:
            vector = [float(value) for value in values]
        except (TypeError, ValueError) as exc:
            raise EmbeddingResponseError("Вектор содержит нечисловые значения.") from exc
        if not all(math.isfinite(value) for value in vector):
            raise EmbeddingResponseError("Вектор содержит недопустимые значения.")
        vectors.append(vector)
    return vectors


def embed_texts(
    texts: list[str], *, task_type: str, timeout: float | None = None
) -> list[list[float]]:
    """Возвращает эмбеддинги текстов, разбивая запрос на пакеты."""
    if not texts:
        return []
    batch_size = _batch_size("AI_EMBED_TEXT_BATCH_SIZE", 20)
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        vectors.extend(
            _post_batch(
                _text_body(batch, task_type),
                expected=len(batch),
                timeout=timeout,
            )
        )
    return vectors


def embed_images(
    items: list[tuple[bytes, str]], *, task_type: str, timeout: float | None = None
) -> list[list[float]]:
    """Возвращает эмбеддинги изображений (байты, MIME-тип)."""
    if not items:
        return []
    if not image_embedding_enabled():
        raise EmbeddingNotConfigured("Эмбеддинги изображений отключены.")
    # OpenAI-совместимые шлюзы чаще принимают одно изображение на запрос.
    batch_size = (
        1
        if embedding_api_style() == "openai"
        else _batch_size("AI_EMBED_BATCH_SIZE", 6)
    )
    vectors: list[list[float]] = []
    for start in range(0, len(items), batch_size):
        batch = items[start : start + batch_size]
        vectors.extend(
            _post_batch(
                _image_body(batch, task_type),
                expected=len(batch),
                timeout=timeout,
            )
        )
    return vectors


# ---------------------------------------------------------------------------
# Построение фрагментов
# ---------------------------------------------------------------------------


@dataclass
class _Chunk:
    source_kind: str
    attachment: FileAttachment | None
    page_number: int | None
    chunk_index: int
    text: str
    kind: str
    payload: bytes | None
    content_hash: str
    embedding: list[float] | None = None

    @property
    def key(self) -> tuple:
        return (
            self.source_kind,
            self.attachment.pk if self.attachment else None,
            self.page_number,
            self.chunk_index,
        )


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").split())


def _text_hash(text: str) -> str:
    digest = hashlib.sha256()
    digest.update(embedding_model().encode("utf-8"))
    digest.update(str(FIXED_DIMENSIONS).encode("ascii"))
    digest.update(_normalize_text(text).encode("utf-8"))
    return digest.hexdigest()


def _image_hash(data: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(embedding_model().encode("utf-8"))
    digest.update(str(FIXED_DIMENSIONS).encode("ascii"))
    digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def split_text(text: str, *, size: int, overlap: int) -> list[str]:
    """Разбивает текст на перекрывающиеся фрагменты."""
    text = (text or "").strip()
    if not text:
        return []
    size = max(1, int(size))
    overlap = max(0, min(int(overlap), size - 1))
    step = max(1, size - overlap)
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        start += step
    return chunks


def _suffix(name: str) -> str:
    return pathlib.Path(name or "").suffix.lower()


def _read_attachment(attachment: FileAttachment, max_bytes: int) -> bytes:
    try:
        with attachment.file.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except Exception as exc:
        raise EmbeddingProviderError("Не удалось прочитать вложение.") from exc
    if len(data) > max_bytes:
        raise _AttachmentTooLarge()
    return data


def _text_chunks(attachment, text: str, *, size: int, overlap: int) -> list[_Chunk]:
    chunks = []
    for index, piece in enumerate(split_text(text, size=size, overlap=overlap)):
        chunks.append(
            _Chunk(
                source_kind=ContentChunk.SourceKind.ATTACHMENT_TEXT,
                attachment=attachment,
                page_number=None,
                chunk_index=index,
                text=piece,
                kind="text",
                payload=None,
                content_hash=_text_hash(piece),
            )
        )
    return chunks


@contextlib.contextmanager
def _pdf_source(attachment: FileAttachment, max_bytes: int):
    """Отдаёт PDF как байты (небольшой) или путь к временному файлу (крупный)."""
    size = int(attachment.size_bytes or 0)
    if size and size <= LARGE_PDF_BYTES:
        yield _read_attachment(attachment, max_bytes)
        return

    handle = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    path = handle.name
    try:
        total = 0
        try:
            with attachment.file.open("rb") as source:
                while True:
                    block = source.read(STREAM_BLOCK_BYTES)
                    if not block:
                        break
                    total += len(block)
                    if total > max_bytes:
                        raise _AttachmentTooLarge()
                    handle.write(block)
        except _AttachmentTooLarge:
            raise
        except Exception as exc:
            raise EmbeddingProviderError("Не удалось прочитать вложение.") from exc
        finally:
            handle.close()
        yield path
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _pdf_chunks(
    attachment, data, *, max_pages: int, embed_images: bool
) -> tuple[list[_Chunk], int]:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise EmbeddingProviderError("Разбор PDF недоступен.") from exc
    try:
        document = pdfium.PdfDocument(data)
    except Exception as exc:
        raise EmbeddingProviderError("Не удалось открыть PDF.") from exc

    text_chunks: list[_Chunk] = []
    image_chunks: list[_Chunk] = []
    dpi = int(_setting("RAG_PDF_DPI", 120))
    max_dimension = int(_setting("RAG_IMAGE_MAX_DIMENSION", 1600))
    try:
        total_pages = len(document)
        page_count = min(total_pages, max(0, int(max_pages)))
        for index in range(page_count):
            page = document[index]
            jpeg = None
            try:
                textpage = page.get_textpage()
                try:
                    page_text = (textpage.get_text_bounded() or "").strip()
                finally:
                    textpage.close()
                if embed_images:
                    try:
                        jpeg = ai._render_pdf_page(
                            page, dpi=dpi, max_dimension=max_dimension
                        )
                    except Exception:
                        logger.warning(
                            "RAG: не удалось отрисовать страницу PDF "
                            "(attachment=%s page=%s)",
                            attachment.pk,
                            index + 1,
                        )
            finally:
                page.close()

            # Текстовый слой индексируется всегда, когда он есть; при
            # включённых эмбеддингах изображений та же страница дополнительно
            # индексируется как картинка. Ключ уникален по chunk_index.
            if page_text:
                text_chunks.append(
                    _Chunk(
                        source_kind=ContentChunk.SourceKind.PDF_PAGE,
                        attachment=attachment,
                        page_number=index + 1,
                        chunk_index=0,
                        text=page_text,
                        kind="text",
                        payload=None,
                        content_hash=_text_hash(page_text),
                    )
                )
            if embed_images and jpeg is not None:
                image_chunks.append(
                    _Chunk(
                        source_kind=ContentChunk.SourceKind.PDF_PAGE,
                        attachment=attachment,
                        page_number=index + 1,
                        chunk_index=1,
                        text=page_text,
                        kind="image",
                        payload=jpeg,
                        content_hash=_image_hash(jpeg),
                    )
                )
    finally:
        document.close()
    return text_chunks + image_chunks, total_pages


def _image_chunk(attachment, data: bytes) -> _Chunk:
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:  # pragma: no cover - зависит от окружения
        raise EmbeddingProviderError("Обработка изображений недоступна.") from exc
    max_dimension = int(_setting("RAG_IMAGE_MAX_DIMENSION", 1600))
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            jpeg = ai._encode_jpeg(image, max_dimension)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise EmbeddingProviderError("Не удалось прочитать изображение.") from exc
    return _Chunk(
        source_kind=ContentChunk.SourceKind.IMAGE,
        attachment=attachment,
        page_number=None,
        chunk_index=0,
        text="",
        kind="image",
        payload=jpeg,
        content_hash=_image_hash(jpeg),
    )


def _extract_text(suffix: str, data: bytes, filename: str) -> str:
    if suffix == ".docx":
        return ai._extract_docx(data, filename)
    if suffix == ".pptx":
        return ai._extract_pptx(data, filename)
    if suffix == ".rtf":
        return ai._extract_rtf(data, filename)
    if suffix == ".odt":
        return ai._extract_odt(data, filename)
    return ai._extract_plain_text(data)


def build_chunks(
    version: ArticleVersion,
    *,
    max_pages: int,
    max_file_bytes: int,
) -> tuple[list[_Chunk], bool]:
    """Собирает фрагменты редакции без обращения к провайдеру.

    Возвращает ``(chunks, truncated)``. ``truncated`` истинно, когда вложение
    не вошло в переданные ограничения публикации, но помещается в абсолютные
    лимиты: такую редакцию нужно пометить ``partial`` и дозаполнить командой.
    """
    size = int(_setting("RAG_TEXT_CHUNK_CHARS", 1500))
    overlap = int(_setting("RAG_TEXT_OVERLAP_CHARS", 200))
    absolute_file_cap = int(_setting("RAG_MAX_FILE_BYTES", 200 * 1024 * 1024))
    absolute_page_cap = int(_setting("RAG_MAX_PDF_PAGES", 300))
    image_mode = image_embedding_enabled()
    truncated = False

    title = (version.title or "").strip()
    content = (version.content or "").strip()
    article_text = f"{title}\n\n{content}" if title and content else (title or content)
    chunks: list[_Chunk] = []
    for index, piece in enumerate(split_text(article_text, size=size, overlap=overlap)):
        chunks.append(
            _Chunk(
                source_kind=ContentChunk.SourceKind.ARTICLE,
                attachment=None,
                page_number=None,
                chunk_index=index,
                text=piece,
                kind="text",
                payload=None,
                content_hash=_text_hash(piece),
            )
        )

    for attachment in version.attachments.order_by("created_at", "pk"):
        suffix = _suffix(attachment.original_name)
        filename = attachment.original_name or "файл"
        try:
            if suffix == ".pdf":
                with _pdf_source(attachment, max_file_bytes) as source:
                    pdf_chunks, total_pages = _pdf_chunks(
                        attachment,
                        source,
                        max_pages=max_pages,
                        embed_images=image_mode,
                    )
                chunks.extend(pdf_chunks)
                if int(max_pages) < min(total_pages, absolute_page_cap):
                    truncated = True
            elif suffix in IMAGE_SUFFIXES:
                if not image_mode:
                    logger.info(
                        "RAG: изображение пропущено (image embeddings disabled, "
                        "attachment=%s)",
                        attachment.pk,
                    )
                    continue
                data = _read_attachment(attachment, max_file_bytes)
                chunks.append(_image_chunk(attachment, data))
            elif suffix in TEXT_SUFFIXES:
                data = _read_attachment(attachment, max_file_bytes)
                text = _extract_text(suffix, data, filename)
                chunks.extend(
                    _text_chunks(attachment, text, size=size, overlap=overlap)
                )
            else:
                logger.info(
                    "RAG: пропущен неподдерживаемый файл (attachment=%s suffix=%s)",
                    attachment.pk,
                    suffix,
                )
        except _AttachmentTooLarge:
            size_bytes = int(attachment.size_bytes or 0)
            if not size_bytes or size_bytes <= absolute_file_cap:
                truncated = True
            logger.info(
                "RAG: вложение пропущено из-за размера (attachment=%s)", attachment.pk
            )
        except Exception as exc:
            logger.warning(
                "RAG: не удалось разобрать вложение (attachment=%s error=%s)",
                attachment.pk,
                type(exc).__name__,
            )
    return chunks, truncated


# ---------------------------------------------------------------------------
# Индексация редакции
# ---------------------------------------------------------------------------


def _is_indexable(version: ArticleVersion) -> bool:
    if version.status != ArticleVersion.Status.PUBLISHED:
        return False
    if version.article.deleted_at is not None:
        return False
    catalog = version.semester_discipline
    return bool(catalog.semester.is_active and catalog.discipline.is_active)


def _save_state(state: VersionIndexState, *, fields: list[str]) -> None:
    state.save(update_fields=fields + ["updated_at"])


def _safe_error(exc: Exception) -> str:
    return f"Ошибка индексации: {type(exc).__name__}."


def _unchanged(chunk: _Chunk, existing: dict) -> ContentChunk | None:
    current = existing.get(chunk.key)
    if current is not None and current.content_hash == chunk.content_hash:
        return current
    return None


def _upsert_chunk(
    version: ArticleVersion, chunk: _Chunk, existing: dict
) -> None:
    current = existing.get(chunk.key)
    if current is None:
        current = ContentChunk.objects.create(
            version=version,
            attachment=chunk.attachment,
            source_kind=chunk.source_kind,
            chunk_index=chunk.chunk_index,
            page_number=chunk.page_number,
            text=chunk.text,
            embedding=chunk.embedding,
            embedding_model=embedding_model(),
            dimensions=FIXED_DIMENSIONS,
            content_hash=chunk.content_hash,
        )
        existing[chunk.key] = current
        return
    current.text = chunk.text
    current.embedding = chunk.embedding
    current.embedding_model = embedding_model()
    current.dimensions = FIXED_DIMENSIONS
    current.content_hash = chunk.content_hash
    current.save(
        update_fields=[
            "text",
            "embedding",
            "embedding_model",
            "dimensions",
            "content_hash",
        ]
    )


def _budget_exceeded(started: float, budget_seconds: int | None) -> bool:
    if not budget_seconds or budget_seconds <= 0:
        return False
    return time.monotonic() - started >= budget_seconds


def index_version(
    version: ArticleVersion,
    *,
    budget_seconds: int | None = None,
    max_pages: int | None = None,
    max_file_bytes: int | None = None,
) -> VersionIndexState:
    """Индексирует опубликованную редакцию; исключения не пробрасываются."""
    started = time.monotonic()
    state, _ = VersionIndexState.objects.get_or_create(version=version)
    try:
        if not _is_indexable(version):
            state.status = VersionIndexState.Status.SKIPPED
            state.error = ""
            state.chunks_total = 0
            state.chunks_done = 0
            _save_state(
                state,
                fields=["status", "error", "chunks_total", "chunks_done"],
            )
            return state

        state.status = VersionIndexState.Status.INDEXING
        state.error = ""
        _save_state(state, fields=["status", "error"])

        chunks, truncated = build_chunks(
            version,
            max_pages=int(
                max_pages
                if max_pages is not None
                else _setting("RAG_MAX_PDF_PAGES", 300)
            ),
            max_file_bytes=int(
                max_file_bytes
                if max_file_bytes is not None
                else _setting("RAG_MAX_FILE_BYTES", 200 * 1024 * 1024)
            ),
        )
        total = len(chunks)
        state.chunks_total = total
        state.chunks_done = 0
        _save_state(state, fields=["chunks_total", "chunks_done"])

        existing = {
            (item.source_kind, item.attachment_id, item.page_number, item.chunk_index): item
            for item in ContentChunk.objects.filter(version=version)
        }
        text_batch = _batch_size("AI_EMBED_TEXT_BATCH_SIZE", 20)
        image_batch = _batch_size("AI_EMBED_BATCH_SIZE", 6)
        document_task = str(_setting("AI_EMBEDDING_TASK_DOCUMENT", "")).strip()

        done = 0
        index = 0
        while index < total:
            current = chunks[index]
            if current.kind == "text":
                run: list[_Chunk] = []
                while (
                    index < total
                    and chunks[index].kind == "text"
                    and len(run) < text_batch
                ):
                    run.append(chunks[index])
                    index += 1
                unchanged = {
                    item.key for item in run if _unchanged(item, existing) is not None
                }
                pending = [item for item in run if item.key not in unchanged]
                if pending and _budget_exceeded(started, budget_seconds):
                    state.status = VersionIndexState.Status.PARTIAL
                    state.chunks_done = done
                    _save_state(state, fields=["status", "chunks_done"])
                    return state
                if pending:
                    vectors = embed_texts(
                        [item.text for item in pending], task_type=document_task
                    )
                    for item, vector in zip(pending, vectors):
                        item.embedding = vector
                for item in run:
                    if item.key in unchanged:
                        done += 1
                        continue
                    if item.embedding is None:
                        continue
                    _upsert_chunk(version, item, existing)
                    done += 1
            else:
                run = []
                while (
                    index < total
                    and chunks[index].kind == "image"
                    and len(run) < image_batch
                ):
                    run.append(chunks[index])
                    index += 1
                unchanged = {
                    item.key for item in run if _unchanged(item, existing) is not None
                }
                pending = [item for item in run if item.key not in unchanged]
                if pending and _budget_exceeded(started, budget_seconds):
                    state.status = VersionIndexState.Status.PARTIAL
                    state.chunks_done = done
                    _save_state(state, fields=["status", "chunks_done"])
                    return state
                if pending:
                    vectors = embed_images(
                        [(item.payload or b"", "image/jpeg") for item in pending],
                        task_type=document_task,
                    )
                    for item, vector in zip(pending, vectors):
                        item.embedding = vector
                for item in run:
                    if item.key in unchanged:
                        done += 1
                        continue
                    if item.embedding is None:
                        continue
                    _upsert_chunk(version, item, existing)
                    done += 1

        if truncated or done < total:
            # Ограничения публикации (страницы/размер) обрезали вложение или
            # часть фрагментов не получила вектор; команда index_materials
            # догонит редакцию с полными лимитами.
            state.status = VersionIndexState.Status.PARTIAL
            state.chunks_done = done
            _save_state(state, fields=["status", "chunks_done"])
            logger.info(
                "RAG index partial: version=%s chunks=%s duration=%.2fs",
                version.pk,
                total,
                time.monotonic() - started,
            )
            return state

        produced = {chunk.key for chunk in chunks}
        stale = [item.pk for key, item in existing.items() if key not in produced]
        if stale:
            ContentChunk.objects.filter(pk__in=stale).delete()

        state.status = VersionIndexState.Status.INDEXED
        state.chunks_done = total
        state.error = ""
        state.indexed_at = timezone.now()
        _save_state(
            state,
            fields=["status", "chunks_done", "error", "indexed_at"],
        )
        logger.info(
            "RAG index: version=%s chunks=%s duration=%.2fs",
            version.pk,
            total,
            time.monotonic() - started,
        )
        return state
    except Exception as exc:
        logger.warning(
            "RAG index failed: version=%s error=%s",
            version.pk,
            type(exc).__name__,
        )
        state.status = VersionIndexState.Status.FAILED
        state.error = _safe_error(exc)
        state.attempts = (state.attempts or 0) + 1
        try:
            _save_state(state, fields=["status", "error", "attempts"])
        except Exception:  # pragma: no cover - защита от сбоя записи состояния
            logger.warning("RAG index: не удалось сохранить состояние ошибки")
        return state


def delete_version_chunks(version_ids) -> int:
    """Удаляет фрагменты указанных редакций (например, архивных)."""
    ids = list(version_ids)
    if not ids:
        return 0
    deleted, _ = ContentChunk.objects.filter(version_id__in=ids).delete()
    return deleted


# ---------------------------------------------------------------------------
# Гибридный поиск
# ---------------------------------------------------------------------------


def vector_search(
    public_versions, query_vector: list[float], *, limit: int
) -> list[ContentChunk]:
    """Возвращает ближайшие фрагменты публичных редакций.

    ``public_versions`` обязан быть ``ArticleVersion.public()`` с уже
    применёнными фильтрами каталога: запрос не должен обходить проверку
    публичности.
    """
    from django.db.models import FloatField
    from django.db.models.expressions import RawSQL

    literal = json.dumps(
        [float(value) for value in query_vector], separators=(",", ":")
    )
    return list(
        ContentChunk.objects.filter(version__in=public_versions)
        .select_related(
            "version",
            "attachment",
            "version__article",
            "version__material_type",
            "version__semester_discipline",
            "version__semester_discipline__discipline",
            "version__semester_discipline__semester",
        )
        .annotate(
            distance=RawSQL(
                "embedding <=> %s::vector", [literal], output_field=FloatField()
            )
        )
        .order_by("distance")[: max(1, int(limit))]
    )


def merge_rrf(ranked_lists: list[list[int]], *, limit: int) -> list[int]:
    """Сливает ранжированные списки id статей по Reciprocal Rank Fusion."""
    scores: dict[int, float] = {}
    for ranked in ranked_lists:
        seen: set[int] = set()
        for rank, article_id in enumerate(ranked, start=1):
            if article_id in seen:
                continue
            seen.add(article_id)
            scores[article_id] = scores.get(article_id, 0.0) + 1.0 / (RRF_K + rank)
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [article_id for article_id, _ in ordered][: max(1, int(limit))]


def snippet_for_chunk(chunk: ContentChunk, *, max_chars: int = SNIPPET_CHARS) -> str:
    text = _normalize_text(chunk.text)
    if not text:
        return ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "…"


def reference_for_chunk(chunk: ContentChunk) -> str:
    name = ""
    if chunk.attachment_id and chunk.attachment is not None:
        name = chunk.attachment.original_name
    if chunk.page_number:
        return f"{name or 'PDF'} · стр. {chunk.page_number}"
    if chunk.source_kind == ContentChunk.SourceKind.IMAGE and name:
        return name
    return ""
