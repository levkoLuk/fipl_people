"""Тесты семантического поиска (RAG).

Тесты не обращаются к реальному провайдеру: клиент эмбеддингов замокан, а
векторный SQL выполняется только в тестах на PostgreSQL (на SQLite ветка RAG
отключена). Это позволяет прогонять набор и на SQLite, и на PostgreSQL.
"""

import io
import pathlib
from unittest import skipUnless
from unittest.mock import Mock, patch

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.content import rag
from apps.content.models import (
    ArticleVersion,
    ContentChunk,
    FileAttachment,
    VersionIndexState,
)
from apps.content.services import (
    create_draft_version,
    publish_version,
    submit_for_review,
)
from apps.testing import (
    build_text_pdf,
    create_catalog,
    create_moderator,
    create_pending_article,
    create_published_article,
    create_student,
)

RAG_SETTINGS = {
    "AI_ENABLED": True,
    "RAG_ENABLED": True,
    "AI_EMBEDDING_BASE_URL": "https://embed.example/v1beta",
    "AI_EMBEDDING_API_KEY": "test-embedding-key",
    "AI_EMBEDDING_MODEL": "gemini-embedding-2",
    "AI_EMBEDDING_API_STYLE": "gemini",
    "AI_EMBEDDING_SEND_DIMENSIONS": True,
    "AI_EMBEDDING_SEND_TASK_TYPE": False,
    "AI_EMBEDDING_IMAGE_INPUT": "data_url",
    "AI_EMBEDDING_ENCODING_FORMAT": "float",
    "AI_EMBEDDING_DIMENSIONS": 1536,
    "AI_EMBEDDING_TIMEOUT_SECONDS": 5,
    "AI_EMBEDDING_TASK_DOCUMENT": "RETRIEVAL_DOCUMENT",
    "AI_EMBEDDING_TASK_QUERY": "RETRIEVAL_QUERY",
    "AI_EMBED_BATCH_SIZE": 6,
    "AI_EMBED_TEXT_BATCH_SIZE": 20,
    "RAG_TEXT_CHUNK_CHARS": 1500,
    "RAG_TEXT_OVERLAP_CHARS": 200,
    "RAG_PDF_DPI": 120,
    "RAG_IMAGE_MAX_DIMENSION": 1600,
    "RAG_MAX_FILE_BYTES": 200 * 1024 * 1024,
    "RAG_MAX_PDF_PAGES": 300,
    "RAG_PUBLISH_MAX_PAGES": 20,
    "RAG_PUBLISH_MAX_FILE_BYTES": 50 * 1024 * 1024,
    "RAG_PUBLISH_BUDGET_SECONDS": 45,
    "RAG_VECTOR_CANDIDATES": 50,
    "RAG_KEYWORD_CANDIDATES": 50,
    "RAG_QUERY_TIMEOUT_SECONDS": 5,
    "RAG_RESULT_LIMIT": 12,
}


def embedding(values=None):
    return [0.01] * 1536 if values is None else values


def embedding_response(count=1, dimensions=1536):
    response = Mock()
    response.status_code = 200
    response.json.return_value = {
        "embeddings": [{"values": [0.01] * dimensions} for _ in range(count)]
    }
    return response


def openai_embedding_response(count=1, dimensions=1536):
    response = Mock()
    response.status_code = 200
    response.json.return_value = {
        "data": [
            {"embedding": [0.01] * dimensions, "index": index}
            for index in range(count)
        ]
    }
    return response


class VectorFieldTests(SimpleTestCase):
    def test_db_type_depends_on_vendor(self):
        field = ContentChunk._meta.get_field("embedding")
        if connection.vendor == "postgresql":
            self.assertEqual(field.db_type(connection), "vector(1536)")
        else:
            self.assertEqual(field.db_type(connection), "text")

    def test_round_trip_json(self):
        field = ContentChunk._meta.get_field("embedding")
        self.assertEqual(field.to_python("[1, 2.5]"), [1.0, 2.5])
        self.assertEqual(field.get_prep_value([1, 2]), "[1.0,2.0]")


class SplitTextTests(SimpleTestCase):
    def test_overlap(self):
        self.assertEqual(
            rag.split_text("abcdefghij", size=4, overlap=2),
            ["abcd", "cdef", "efgh", "ghij"],
        )

    def test_empty(self):
        self.assertEqual(rag.split_text("   ", size=10, overlap=2), [])


class RrfTests(SimpleTestCase):
    def test_merges_and_prefers_top_ranks(self):
        merged = rag.merge_rrf([[1, 2, 3], [3, 2, 4]], limit=10)
        self.assertEqual(merged[:2], [3, 2])
        self.assertIn(1, merged)
        self.assertIn(4, merged)


@override_settings(**RAG_SETTINGS)
class EmbeddingClientTests(SimpleTestCase):
    @patch("apps.content.rag.requests.post")
    def test_text_payload(self, post):
        post.return_value = embedding_response()
        vectors = rag.embed_texts(["привет"], task_type="RETRIEVAL_DOCUMENT")
        self.assertEqual(len(vectors), 1)
        self.assertEqual(len(vectors[0]), 1536)
        _, kwargs = post.call_args
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "test-embedding-key")
        item = kwargs["json"]["requests"][0]
        self.assertEqual(item["content"]["parts"][0]["text"], "привет")
        self.assertEqual(item["taskType"], "RETRIEVAL_DOCUMENT")
        self.assertEqual(item["outputDimensionality"], 1536)

    @patch("apps.content.rag.requests.post")
    def test_image_payload(self, post):
        post.return_value = embedding_response()
        rag.embed_images([(b"jpeg-bytes", "image/jpeg")], task_type="RETRIEVAL_DOCUMENT")
        _, kwargs = post.call_args
        part = kwargs["json"]["requests"][0]["content"]["parts"][0]
        self.assertEqual(part["inline_data"]["mime_type"], "image/jpeg")
        self.assertEqual(part["inline_data"]["data"], "anBlZy1ieXRlcw==")

    def test_image_embedding_enabled(self):
        self.assertTrue(rag.image_embedding_enabled())

    @patch("apps.content.rag.requests.post")
    def test_wrong_dimension_rejected(self, post):
        post.return_value = embedding_response(dimensions=10)
        with self.assertRaises(rag.EmbeddingResponseError):
            rag.embed_texts(["text"], task_type="RETRIEVAL_DOCUMENT")

    @patch("apps.content.rag.requests.post")
    def test_timeout_is_typed(self, post):
        import requests

        post.side_effect = requests.Timeout()
        with self.assertRaises(rag.EmbeddingTimeout):
            rag.embed_texts(["text"], task_type="RETRIEVAL_DOCUMENT")

    @patch("apps.content.rag.time.sleep")
    @patch("apps.content.rag.requests.post")
    def test_retry_on_5xx(self, post, sleep):
        error = Mock(status_code=500)
        post.side_effect = [error, embedding_response()]
        vectors = rag.embed_texts(["text"], task_type="RETRIEVAL_DOCUMENT")
        self.assertEqual(len(vectors), 1)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once()

    @patch("apps.content.rag.time.sleep")
    @patch("apps.content.rag.requests.post")
    def test_429_exhausts_retries(self, post, sleep):
        post.return_value = Mock(status_code=429)
        with self.assertRaises(rag.EmbeddingProviderError):
            rag.embed_texts(["text"], task_type="RETRIEVAL_DOCUMENT")
        self.assertEqual(post.call_count, 3)


OPENAI_SETTINGS = {
    **RAG_SETTINGS,
    "AI_EMBEDDING_API_STYLE": "openai",
    "AI_EMBEDDING_IMAGE_INPUT": "skip",
}


@override_settings(**OPENAI_SETTINGS)
class OpenAIEmbeddingClientTests(SimpleTestCase):
    @patch("apps.content.rag.requests.post")
    def test_text_payload(self, post):
        post.return_value = openai_embedding_response()
        vectors = rag.embed_texts(["привет"], task_type="RETRIEVAL_DOCUMENT")
        self.assertEqual(len(vectors), 1)
        self.assertEqual(len(vectors[0]), 1536)
        self.assertEqual(
            post.call_args.args[0], "https://embed.example/v1beta/embeddings"
        )
        headers = post.call_args.kwargs["headers"]
        self.assertEqual(headers["Authorization"], "Bearer test-embedding-key")
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["model"], "gemini-embedding-2")
        self.assertEqual(body["input"], ["привет"])
        self.assertEqual(body["dimensions"], 1536)
        self.assertEqual(body["encoding_format"], "float")
        self.assertNotIn("input_type", body)

    @override_settings(AI_EMBEDDING_SEND_TASK_TYPE=True)
    @patch("apps.content.rag.requests.post")
    def test_task_type_maps_to_input_type(self, post):
        post.return_value = openai_embedding_response()
        rag.embed_texts(["документ"], task_type="RETRIEVAL_DOCUMENT")
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["input_type"], "search_document")

    @override_settings(AI_EMBEDDING_SEND_DIMENSIONS=False)
    @patch("apps.content.rag.requests.post")
    def test_dimensions_can_be_disabled(self, post):
        post.return_value = openai_embedding_response()
        rag.embed_texts(["текст"], task_type="RETRIEVAL_DOCUMENT")
        self.assertNotIn("dimensions", post.call_args.kwargs["json"])

    @patch("apps.content.rag.requests.post")
    def test_response_sorted_by_index(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {
            "data": [
                {"embedding": [0.02] * 1536, "index": 1},
                {"embedding": [0.01] * 1536, "index": 0},
            ]
        }
        post.return_value = response
        vectors = rag.embed_texts(["a", "b"], task_type="RETRIEVAL_DOCUMENT")
        self.assertEqual(vectors[0][0], 0.01)
        self.assertEqual(vectors[1][0], 0.02)

    def test_image_embedding_disabled_by_default(self):
        self.assertFalse(rag.image_embedding_enabled())

    @override_settings(AI_EMBEDDING_IMAGE_INPUT="data_url")
    @patch("apps.content.rag.requests.post")
    def test_image_payload_uses_data_url(self, post):
        post.return_value = openai_embedding_response()
        rag.embed_images(
            [(b"jpeg-bytes", "image/jpeg")], task_type="RETRIEVAL_DOCUMENT"
        )
        body = post.call_args.kwargs["json"]
        url = body["input"][0]["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))

    @override_settings(AI_EMBEDDING_IMAGE_INPUT="data_url")
    @patch("apps.content.rag.requests.post")
    def test_one_image_per_request(self, post):
        post.return_value = openai_embedding_response()
        rag.embed_images(
            [(b"one", "image/jpeg"), (b"two", "image/jpeg")],
            task_type="RETRIEVAL_DOCUMENT",
        )
        self.assertEqual(post.call_count, 2)


@override_settings(**RAG_SETTINGS)
class IndexVersionTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.moderator = create_moderator()
        _, self.version = create_published_article(self.author, self.moderator)

    def test_indexes_article_text(self):
        with patch(
            "apps.content.rag.embed_texts", return_value=[embedding()]
        ) as embed:
            state = rag.index_version(self.version)
        self.assertEqual(state.status, VersionIndexState.Status.INDEXED)
        self.assertEqual(state.chunks_total, 1)
        self.assertEqual(state.chunks_done, 1)
        self.assertEqual(
            ContentChunk.objects.filter(version=self.version).count(), 1
        )
        embed.assert_called_once()

    def test_idempotent_hash_skip(self):
        with patch("apps.content.rag.embed_texts", return_value=[embedding()]):
            rag.index_version(self.version)
        with patch(
            "apps.content.rag.embed_texts", side_effect=AssertionError("network")
        ) as embed:
            state = rag.index_version(self.version)
        self.assertEqual(state.status, VersionIndexState.Status.INDEXED)
        embed.assert_not_called()

    @patch("apps.content.rag._budget_exceeded", return_value=True)
    def test_partial_budget(self, budget):
        with override_settings(RAG_TEXT_CHUNK_CHARS=20, RAG_TEXT_OVERLAP_CHARS=0):
            state = rag.index_version(self.version, budget_seconds=1)
        self.assertEqual(state.status, VersionIndexState.Status.PARTIAL)
        self.assertGreater(state.chunks_total, 0)

    def test_failure_state(self):
        with patch(
            "apps.content.rag.embed_texts",
            side_effect=rag.EmbeddingProviderError("boom"),
        ):
            state = rag.index_version(self.version)
        self.assertEqual(state.status, VersionIndexState.Status.FAILED)
        self.assertEqual(state.attempts, 1)
        self.assertIn("EmbeddingProviderError", state.error)

    def test_archived_version_is_skipped(self):
        ArticleVersion.objects.filter(pk=self.version.pk).update(
            status=ArticleVersion.Status.ARCHIVED
        )
        state = rag.index_version(ArticleVersion.objects.get(pk=self.version.pk))
        self.assertEqual(state.status, VersionIndexState.Status.SKIPPED)


@override_settings(**RAG_SETTINGS)
class PdfDualIndexTests(TestCase):
    """Страница PDF индексируется и текстовым слоем, и изображением."""

    def setUp(self):
        self.media_root = (
            pathlib.Path(settings.BASE_DIR) / ".tmp" / "test-media" / "rag-pdf"
        )
        self.media_root.mkdir(parents=True, exist_ok=True)
        self.override = override_settings(MEDIA_ROOT=str(self.media_root))
        self.override.enable()
        self.author = create_student()
        self.moderator = create_moderator()
        _, self.version = create_published_article(self.author, self.moderator)

    def tearDown(self):
        self.override.disable()
        for path in sorted(self.media_root.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()

    def _attach_pdf(self):
        return FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name="deck.pdf",
            file=ContentFile(build_text_pdf(), name="deck.pdf"),
        )

    def _pdf_chunks(self):
        return ContentChunk.objects.filter(
            version=self.version,
            source_kind=ContentChunk.SourceKind.PDF_PAGE,
        ).order_by("page_number", "chunk_index")

    def test_page_indexed_as_text_and_image(self):
        self._attach_pdf()
        with patch(
            "apps.content.rag.ai._render_pdf_page", return_value=b"jpeg-bytes"
        ), patch(
            "apps.content.rag.embed_texts",
            side_effect=lambda texts, **kwargs: [embedding() for _ in texts],
        ) as embed_text, patch(
            "apps.content.rag.embed_images",
            side_effect=lambda items, **kwargs: [embedding() for _ in items],
        ) as embed_image:
            state = rag.index_version(self.version)

        self.assertEqual(state.status, VersionIndexState.Status.INDEXED)
        chunks = self._pdf_chunks()
        self.assertEqual(chunks.count(), 2)
        self.assertEqual(
            [(item.page_number, item.chunk_index) for item in chunks],
            [(1, 0), (1, 1)],
        )
        self.assertTrue(all(item.embedding is not None for item in chunks))
        self.assertIn("Lecture notes", chunks[0].text)
        self.assertIn("Lecture notes", chunks[1].text)
        embed_text.assert_called_once()
        embed_image.assert_called_once()

    @override_settings(
        AI_EMBEDDING_API_STYLE="openai",
        AI_EMBEDDING_IMAGE_INPUT="skip",
    )
    def test_page_indexed_as_text_only_when_images_disabled(self):
        self._attach_pdf()
        with patch("apps.content.rag.ai._render_pdf_page") as render, patch(
            "apps.content.rag.embed_texts",
            side_effect=lambda texts, **kwargs: [embedding() for _ in texts],
        ), patch("apps.content.rag.embed_images") as embed_image:
            state = rag.index_version(self.version)

        self.assertEqual(state.status, VersionIndexState.Status.INDEXED)
        chunks = self._pdf_chunks()
        self.assertEqual(chunks.count(), 1)
        self.assertEqual(chunks.get().chunk_index, 0)
        render.assert_not_called()
        embed_image.assert_not_called()


class IndexVersionTruncationTests(TestCase):
    """Ограничения публикации оставляют редакцию partial для дозаполнения."""

    def setUp(self):
        self.media_root = (
            pathlib.Path(settings.BASE_DIR) / ".tmp" / "test-media" / "rag"
        )
        self.media_root.mkdir(parents=True, exist_ok=True)
        self.override = override_settings(MEDIA_ROOT=str(self.media_root))
        self.override.enable()
        self.author = create_student()
        self.moderator = create_moderator()
        _, self.version = create_published_article(self.author, self.moderator)

    def tearDown(self):
        self.override.disable()
        for path in sorted(self.media_root.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()

    def test_size_cap_marks_partial_and_resumes(self):
        FileAttachment.objects.create(
            version=self.version,
            uploaded_by=self.author,
            original_name="notes.txt",
            file=ContentFile(b"abcdef", name="notes.txt"),
        )
        with patch("apps.content.rag.embed_texts", return_value=[embedding()]):
            state = rag.index_version(self.version, max_file_bytes=2)
        self.assertEqual(state.status, VersionIndexState.Status.PARTIAL)

        with patch("apps.content.rag.embed_texts", return_value=[embedding()]):
            state = rag.index_version(self.version)
        self.assertEqual(state.status, VersionIndexState.Status.INDEXED)
        self.assertTrue(
            ContentChunk.objects.filter(
                version=self.version,
                source_kind=ContentChunk.SourceKind.ATTACHMENT_TEXT,
            ).exists()
        )


@override_settings(**RAG_SETTINGS)
class PublishHookTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.moderator = create_moderator()

    def test_index_runs_after_commit(self):
        _, version = create_pending_article(self.author)
        with patch("apps.content.rag.rag_available", return_value=True), patch(
            "apps.content.rag.index_version",
            return_value=Mock(status=VersionIndexState.Status.INDEXED),
        ) as index:
            with self.captureOnCommitCallbacks(execute=True):
                publish_version(version, moderator=self.moderator)
        index.assert_called_once()

    def test_noop_when_rag_disabled(self):
        _, version = create_pending_article(self.author)
        with patch("apps.content.rag.rag_available", return_value=False), patch(
            "apps.content.rag.index_version"
        ) as index:
            with self.captureOnCommitCallbacks(execute=True):
                publish_version(version, moderator=self.moderator)
        index.assert_not_called()

    def test_failure_does_not_break_publish(self):
        _, version = create_pending_article(self.author)
        with patch("apps.content.rag.rag_available", return_value=True), patch(
            "apps.content.rag.index_version", side_effect=RuntimeError("boom")
        ):
            with self.captureOnCommitCallbacks(execute=True):
                published = publish_version(version, moderator=self.moderator)
        self.assertEqual(published.status, ArticleVersion.Status.PUBLISHED)

    def test_archived_chunks_are_pruned(self):
        article, first = create_published_article(self.author, self.moderator)
        second = create_draft_version(
            article,
            created_by=self.author,
            semester_discipline=first.semester_discipline,
            material_type=first.material_type,
            title="Вторая редакция",
            content="Новый текст.",
        )
        submit_for_review(second)
        with patch("apps.content.rag.rag_available", return_value=True), patch(
            "apps.content.rag.index_version",
            return_value=Mock(status=VersionIndexState.Status.INDEXED),
        ), patch("apps.content.rag.delete_version_chunks") as prune:
            with self.captureOnCommitCallbacks(execute=True):
                publish_version(second, moderator=self.moderator)
        prune.assert_called_once_with([first.pk])


@override_settings(**RAG_SETTINGS)
class BackfillCommandTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.moderator = create_moderator()
        _, self.version = create_published_article(self.author, self.moderator)

    def test_requires_postgres_and_config(self):
        with patch("apps.content.rag.backfill_available", return_value=False):
            with self.assertRaises(CommandError):
                call_command("index_materials")

    def test_limit_selects_unindexed(self):
        with patch(
            "apps.content.rag.backfill_available", return_value=True
        ), patch(
            "apps.content.rag.index_version",
            return_value=Mock(status=VersionIndexState.Status.INDEXED),
        ) as index:
            call_command("index_materials", "--limit", "1", stdout=io.StringIO())
        index.assert_called_once()

    def test_dry_run_does_not_call_provider(self):
        with patch(
            "apps.content.rag.backfill_available", return_value=True
        ), patch("apps.content.rag.index_version") as index:
            out = io.StringIO()
            call_command("index_materials", "--dry-run", stdout=out)
        index.assert_not_called()
        self.assertIn("К индексации", out.getvalue())

    def test_skipped_is_retried(self):
        VersionIndexState.objects.create(
            version=self.version, status=VersionIndexState.Status.SKIPPED
        )
        with patch(
            "apps.content.rag.backfill_available", return_value=True
        ), patch(
            "apps.content.rag.index_version",
            return_value=Mock(status=VersionIndexState.Status.INDEXED),
        ) as index:
            call_command("index_materials", "--limit", "1", stdout=io.StringIO())
        index.assert_called_once()

    def test_reindex_includes_indexed(self):
        VersionIndexState.objects.create(
            version=self.version, status=VersionIndexState.Status.INDEXED
        )
        with patch(
            "apps.content.rag.backfill_available", return_value=True
        ), patch(
            "apps.content.rag.index_version",
            return_value=Mock(status=VersionIndexState.Status.INDEXED),
        ) as index:
            call_command("index_materials", "--reindex", stdout=io.StringIO())
        index.assert_called_once()

    def test_prune_removes_non_public_state(self):
        _, archived = create_published_article(self.author, self.moderator)
        ArticleVersion.objects.filter(pk=archived.pk).update(
            status=ArticleVersion.Status.ARCHIVED
        )
        VersionIndexState.objects.create(
            version=archived, status=VersionIndexState.Status.INDEXED
        )
        with patch(
            "apps.content.rag.backfill_available", return_value=True
        ), patch(
            "apps.content.rag.index_version",
            return_value=Mock(status=VersionIndexState.Status.INDEXED),
        ):
            call_command("index_materials", "--prune", stdout=io.StringIO())
        self.assertFalse(
            VersionIndexState.objects.filter(version=archived).exists()
        )


@skipUnless(connection.vendor == "postgresql", "требуется pgvector")
@override_settings(**RAG_SETTINGS)
class VectorSearchPostgresTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.moderator = create_moderator()
        _, self.version = create_published_article(self.author, self.moderator)
        self.query = [1.0] + [0.0] * 1535
        self.chunk = ContentChunk.objects.create(
            version=self.version,
            source_kind=ContentChunk.SourceKind.ARTICLE,
            chunk_index=0,
            text="векторный фрагмент",
            embedding=self.query,
            embedding_model="gemini-embedding-2",
            dimensions=1536,
            content_hash="b" * 64,
        )

    def test_vector_search_returns_public_chunk(self):
        results = rag.vector_search(
            ArticleVersion.objects.public(), self.query, limit=10
        )
        self.assertEqual([item.pk for item in results], [self.chunk.pk])

    def test_vector_search_excludes_archived(self):
        ArticleVersion.objects.filter(pk=self.version.pk).update(
            status=ArticleVersion.Status.ARCHIVED
        )
        results = rag.vector_search(
            ArticleVersion.objects.public(), self.query, limit=10
        )
        self.assertEqual(results, [])


@override_settings(**RAG_SETTINGS)
class SearchIntegrationTests(TestCase):
    def setUp(self):
        self.author = create_student()
        self.moderator = create_moderator()
        self.article, self.version = create_published_article(
            self.author, self.moderator
        )
        self.url = reverse("catalog:search")

    def _chunk(self, text="Морфология и синтаксис"):
        return ContentChunk.objects.create(
            version=self.version,
            source_kind=ContentChunk.SourceKind.ARTICLE,
            chunk_index=0,
            text=text,
            embedding=embedding(),
            embedding_model="gemini-embedding-2",
            dimensions=1536,
            content_hash="a" * 64,
        )

    def test_guest_uses_keyword_only(self):
        with patch(
            "apps.content.rag.embed_texts", side_effect=AssertionError("network")
        ):
            response = self.client.get(self.url, {"q": "Конспект"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.version.title)

    def test_authenticated_hybrid_returns_snippet(self):
        chunk = self._chunk("Уникальный фрагмент про морфологию")
        self.client.force_login(self.author)
        with patch("apps.content.rag.rag_available", return_value=True), patch(
            "apps.content.rag.embed_texts", return_value=[embedding()]
        ), patch("apps.content.rag.vector_search", return_value=[chunk]):
            response = self.client.get(self.url, {"q": "морфология"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Уникальный фрагмент про морфологию")

    def test_fallback_on_embedding_error(self):
        self.client.force_login(self.author)
        with patch("apps.content.rag.rag_available", return_value=True), patch(
            "apps.content.rag.embed_texts",
            side_effect=rag.EmbeddingProviderError("down"),
        ):
            response = self.client.get(self.url, {"q": "Конспект"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.version.title)

    def test_guest_does_not_see_attachment_snippet(self):
        self._chunk("секретный текст вложения")
        response = self.client.get(self.url, {"q": "секретный"})
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "секретный текст вложения")
