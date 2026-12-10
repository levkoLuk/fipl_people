import io
import zipfile
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.roles import sync_roles
from apps.content.ai import (
    _extract_docx,
    _extract_odt,
    _extract_pdf,
    _extract_plain_text,
    _extract_pptx,
    _extract_rtf,
    _image_to_data_url,
    _large_file_limits,
    _payload_content,
    _sample_indices,
)
from apps.catalog.models import MaterialType
from apps.content.models import ArticleVersion
from apps.testing import (
    build_text_pdf,
    create_catalog,
    create_moderator,
    create_published_article,
    create_student,
    create_user,
)

AI_CONFIG = {
    "AI_ENABLED": True,
    "AI_BASE_URL": "https://ai.example/v1",
    "AI_API_KEY": "test-key",
    "AI_TEXT_MODEL": "text-model",
    "AI_VISION_MODEL": "vision-model",
    "AI_VISION_BASE_URL": "",
    "AI_VISION_API_KEY": "",
    "AI_TIMEOUT_SECONDS": 30,
    "AI_MAX_FILE_BYTES": 400 * 1024 * 1024,
    "AI_MAX_FILES": 10,
    "AI_MAX_TEXT_CHARS": 20000,
    "AI_MAX_VISION_PAGES": 3,
    "AI_MAX_SUMMARY_CHARS": 400,
}

SUMMARY = "Краткое описание учебного материала по морфологии."


def settings_for(**overrides):
    return {**AI_CONFIG, **overrides}


def chat_response(content, status_code=200):
    response = Mock()
    response.status_code = status_code
    response.json.return_value = {"choices": [{"message": {"content": content}}]}
    return response


def text_upload(name="lecture.txt", text="Конспект лекции по морфологии.", encoding="utf-8"):
    return SimpleUploadedFile(name, text.encode(encoding), content_type="text/plain")


def build_image_pdf():
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (200, 120), "white").save(buffer, format="PDF")
    return buffer.getvalue()


def build_png():
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def build_docx(text="Текст из документа Word."):
    import docx

    document = docx.Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_docx_paragraphs(texts):
    import docx

    document = docx.Document()
    for text in texts:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_pptx(text="Текст из презентации."):
    from pptx import Presentation

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = text
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def build_pptx_slides(texts):
    from pptx import Presentation

    presentation = Presentation()
    for text in texts:
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = text
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def build_odt(text="Текст из OpenDocument."):
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0">'
        "<office:automatic-styles><style:style style:name=\"P1\"/></office:automatic-styles>"
        f"<office:body><office:text><text:p>{text}</text:p></office:text></office:body>"
        "</office:document-content>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", content)
    return buffer.getvalue()


@override_settings(**AI_CONFIG)
class AISuggestEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.catalog = create_catalog()
        cls.author = create_student()
        cls.moderator = create_moderator()
        cls.url = reverse("content:ai_suggest")

    def post_files(self, files=None, *, ai_enabled="1", title="", material_type="", **extra):
        data = {}
        if ai_enabled is not None:
            data["ai_enabled"] = ai_enabled
        if title:
            data["title"] = title
        if material_type:
            data["material_type"] = material_type
        if files is not None:
            data["files"] = files
        data.update(extra)
        return self.client.post(self.url, data)

    def test_anonymous_is_redirected(self):
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 302)

    def test_user_without_material_permissions_is_forbidden(self):
        plain = create_user("plain@g.nsu.ru")
        self.client.force_login(plain)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 403)

    @patch("apps.content.ai.requests.post")
    def test_ordinary_author_is_allowed(self, post):
        post.return_value = chat_response(SUMMARY)
        self.client.force_login(self.author)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"description": SUMMARY})

    @override_settings(AI_ENABLED=False)
    def test_disabled_configuration_returns_503(self):
        self.client.force_login(self.author)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "ai_unavailable")

    @override_settings(AI_BASE_URL="")
    def test_missing_base_url_returns_503(self):
        self.client.force_login(self.author)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 503)

    def test_missing_files_returns_400(self):
        self.client.force_login(self.author)
        response = self.post_files(None)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "no_files")

    def test_ai_enabled_absent_or_false_returns_400(self):
        self.client.force_login(self.author)
        for value in (None, "0", "false"):
            response = self.post_files([text_upload()], ai_enabled=value)
            self.assertEqual(response.status_code, 400, value)
            self.assertEqual(response.json()["error"]["code"], "ai_disabled")

    @override_settings(AI_MAX_FILES=1)
    def test_too_many_files_returns_400(self):
        self.client.force_login(self.author)
        response = self.post_files([text_upload("one.txt"), text_upload("two.txt")])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "too_many_files")

    @override_settings(AI_MAX_FILE_BYTES=10)
    def test_oversized_file_returns_413(self):
        self.client.force_login(self.author)
        response = self.post_files([text_upload(text="x" * 20)])
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "file_too_large")

    @override_settings(AI_MAX_FILE_BYTES=10)
    @patch("apps.content.ai.requests.post")
    def test_file_limit_is_per_file_not_total(self, post):
        post.return_value = chat_response(SUMMARY)
        self.client.force_login(self.author)
        response = self.post_files(
            [text_upload("one.txt", text="12345678"), text_upload("two.txt", text="12345678")]
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"description": SUMMARY})

    def test_unsupported_suffix_returns_415(self):
        self.client.force_login(self.author)
        upload = SimpleUploadedFile("scan.doc", b"legacy", content_type="application/msword")
        response = self.post_files([upload])
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.json()["error"]["code"], "unsupported_file")

    def test_file_without_text_returns_422(self):
        self.client.force_login(self.author)
        response = self.post_files([text_upload(text="   ")])
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "no_text")

    @patch("apps.content.ai.requests.post")
    def test_text_document_calls_only_text_model(self, post):
        post.return_value = chat_response(SUMMARY)
        self.client.force_login(self.author)
        response = self.post_files([text_upload()], title="Лекция", material_type="1")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(post.call_count, 1)
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "text-model")
        prompt = payload["messages"][1]["content"]
        self.assertIn("Лекция", prompt)
        self.assertIn("Конспект лекции", prompt)

    @patch("apps.content.ai.requests.post")
    def test_image_calls_vision_then_text_model(self, post):
        post.side_effect = [chat_response("Текст с изображения"), chat_response(SUMMARY)]
        self.client.force_login(self.author)
        upload = SimpleUploadedFile("scan.png", build_png(), content_type="image/png")
        response = self.post_files([upload])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(post.call_count, 2)
        vision_payload = post.call_args_list[0].kwargs["json"]
        self.assertEqual(vision_payload["model"], "vision-model")
        parts = vision_payload["messages"][1]["content"]
        self.assertTrue(any(part.get("type") == "image_url" for part in parts))
        self.assertTrue(
            any(
                part.get("image_url", {}).get("url", "").startswith("data:image/jpeg;base64,")
                for part in parts
            )
        )
        self.assertEqual(post.call_args_list[1].kwargs["json"]["model"], "text-model")

    @patch("apps.content.ai.requests.post")
    def test_scanned_pdf_uses_vision_then_text_model(self, post):
        post.side_effect = [chat_response("Распознанный текст"), chat_response(SUMMARY)]
        self.client.force_login(self.author)
        upload = SimpleUploadedFile("scan.pdf", build_image_pdf(), content_type="application/pdf")
        response = self.post_files([upload])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].kwargs["json"]["model"], "vision-model")

    @patch("apps.content.ai.requests.post")
    def test_multiple_files_produce_one_summary(self, post):
        post.return_value = chat_response(SUMMARY)
        self.client.force_login(self.author)
        response = self.post_files(
            [text_upload("one.txt", "Первый фрагмент текста."), text_upload("two.txt", "Второй фрагмент.")]
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(post.call_count, 1)
        prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn("Первый фрагмент", prompt)
        self.assertIn("Второй фрагмент", prompt)

    @override_settings(
        AI_LARGE_FILE_BYTES=100,
        AI_LARGE_FILE_SAMPLE_CHARS=50,
        AI_LARGE_FILE_READ_BYTES=1000,
    )
    @patch("apps.content.ai.requests.post")
    def test_large_text_file_sends_only_a_sample_to_ai(self, post):
        post.return_value = chat_response(SUMMARY)
        self.client.force_login(self.author)
        response = self.post_files(
            [text_upload("large.txt", text="A" * 120 + "TAILMARKER")]
        )
        self.assertEqual(response.status_code, 200)
        prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn("A" * 50, prompt)
        self.assertNotIn("TAILMARKER", prompt)

    @override_settings(AI_MAX_TEXT_CHARS=20)
    @patch("apps.content.ai._summarize", return_value=SUMMARY)
    def test_batch_text_is_capped_before_the_summary(self, summarize):
        self.client.force_login(self.author)
        response = self.post_files(
            [
                text_upload("one.txt", "x" * 100),
                text_upload("two.txt", "y" * 100),
            ]
        )
        self.assertEqual(response.status_code, 200)
        combined = summarize.call_args.args[0]
        self.assertLessEqual(len(combined), 20)

    @patch("apps.content.ai.requests.post")
    def test_provider_non_200_returns_502(self, post):
        post.return_value = chat_response("", status_code=500)
        self.client.force_login(self.author)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error"]["code"], "provider_error")

    @patch("apps.content.ai.requests.post")
    def test_provider_malformed_json_returns_502(self, post):
        response = Mock(status_code=200)
        response.json.side_effect = ValueError
        post.return_value = response
        self.client.force_login(self.author)
        result = self.post_files([text_upload()])
        self.assertEqual(result.status_code, 502)

    @patch("apps.content.ai.requests.post")
    def test_provider_timeout_returns_504(self, post):
        import requests

        post.side_effect = requests.Timeout
        self.client.force_login(self.author)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["code"], "provider_timeout")

    @patch("apps.content.ai.requests.post")
    def test_model_output_is_sanitized_and_capped(self, post):
        post.return_value = chat_response("<b>Описание</b> **материала** " + "слово " * 200)
        self.client.force_login(self.author)
        response = self.post_files([text_upload()])
        self.assertEqual(response.status_code, 200)
        description = response.json()["description"]
        self.assertNotIn("<", description)
        self.assertNotIn("*", description)
        self.assertLessEqual(len(description), 400)


@override_settings(**AI_CONFIG)
class AISuggestFormTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.catalog = create_catalog()
        cls.author = create_student()
        cls.moderator = create_moderator()

    def test_single_form_renders_toggle_first_and_script(self):
        self.client.force_login(self.author)
        response = self.client.get(reverse("content:new_material"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["form"].fields)[0], "ai_enabled")
        self.assertContains(response, 'name="ai_enabled"')
        self.assertContains(response, "checked")
        self.assertContains(response, 'data-ai-suggest-url="' + reverse("content:ai_suggest") + '"')
        self.assertContains(response, 'data-ai-max-bytes="419430400"')
        self.assertContains(response, "js/ai-suggest.js")

    def test_bulk_form_renders_toggle_first_and_script(self):
        self.client.force_login(self.moderator)
        response = self.client.get(reverse("content:bulk_new_materials"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["form"].fields)[0], "ai_enabled")
        self.assertContains(response, 'name="ai_enabled"')
        self.assertContains(response, 'data-ai-suggest-url="' + reverse("content:ai_suggest") + '"')
        self.assertContains(response, 'data-ai-max-bytes="419430400"')
        self.assertContains(response, "js/ai-suggest.js")

    def test_tab_upload_form_renders_ai_controls_and_content_field(self):
        semester, discipline, _, lecture = self.catalog
        tab = reverse(
            "catalog:semester_discipline",
            args=[semester.number, discipline.slug],
            query={"type": lecture.slug},
        )
        self.client.force_login(self.author)
        response = self.client.get(tab)
        self.assertEqual(response.status_code, 200)
        fields = list(response.context["upload_form"].fields)
        self.assertEqual(fields[0], "ai_enabled")
        self.assertIn("content", fields)
        self.assertContains(response, 'name="ai_enabled"')
        self.assertContains(response, "checked")
        self.assertContains(response, 'data-ai-suggest-url="' + reverse("content:ai_suggest") + '"')
        self.assertContains(response, "js/ai-suggest.js")

    @override_settings(AI_ENABLED=False)
    def test_toggle_and_script_hidden_when_not_configured(self):
        self.client.force_login(self.author)
        for url in (reverse("content:new_material"),):
            response = self.client.get(url)
            self.assertNotContains(response, 'name="ai_enabled"')
            self.assertNotContains(response, "js/ai-suggest.js")
            self.assertNotContains(response, "data-ai-suggest-url")

        self.client.force_login(self.moderator)
        response = self.client.get(reverse("content:bulk_new_materials"))
        self.assertNotContains(response, 'name="ai_enabled"')
        self.assertNotContains(response, "js/ai-suggest.js")
        self.assertNotContains(response, "data-ai-suggest-url")

    def test_comment_form_never_shows_ai_controls(self):
        article, _ = create_published_article(self.author, self.moderator, catalog=self.catalog)
        self.client.force_login(self.author)
        response = self.client.get(reverse("content:comment_create", args=[article.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="ai_enabled"')
        self.assertNotContains(response, "js/ai-suggest.js")
        self.assertNotContains(response, "data-ai-suggest-url")

    def test_report_form_never_shows_ai_controls(self):
        article, _ = create_published_article(self.author, self.moderator, catalog=self.catalog)
        self.client.force_login(self.author)
        response = self.client.get(reverse("moderation:report_material", args=[article.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="ai_enabled"')
        self.assertNotContains(response, "js/ai-suggest.js")
        self.assertNotContains(response, "data-ai-suggest-url")


@override_settings(**AI_CONFIG)
class AIExtractionTests(SimpleTestCase):
    def test_plain_text_utf8_and_cp1251(self):
        self.assertEqual(_extract_plain_text("Привет".encode("utf-8")), "Привет")
        self.assertEqual(_extract_plain_text("Привет".encode("cp1251")), "Привет")

    def test_rtf(self):
        self.assertIn("Hello world", _extract_rtf(rb"{\rtf1\ansi Hello world}", "doc.rtf"))

    def test_odt(self):
        self.assertIn("Текст из OpenDocument", _extract_odt(build_odt(), "doc.odt"))

    def test_docx(self):
        self.assertIn("Текст из документа Word", _extract_docx(build_docx(), "doc.docx"))

    def test_pptx(self):
        self.assertIn("Текст из презентации", _extract_pptx(build_pptx(), "doc.pptx"))

    def test_pdf_text_layer(self):
        text, images = _extract_pdf(build_text_pdf(), "text.pdf", 3)
        self.assertIn("Lecture notes", text)
        self.assertEqual(images, [])

    def test_image_only_pdf_is_rendered_for_vision(self):
        text, images = _extract_pdf(build_image_pdf(), "scan.pdf", 3)
        self.assertEqual(text, "")
        self.assertEqual(len(images), 1)
        self.assertTrue(images[0].startswith("data:image/jpeg;base64,"))

    def test_png_to_data_url(self):
        data_url = _image_to_data_url(build_png(), "scan.png")
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))

    def test_sample_indices_are_evenly_distributed(self):
        self.assertEqual(_sample_indices(0, 3), [])
        self.assertEqual(_sample_indices(2, 3), [0, 1])
        self.assertEqual(_sample_indices(5, 3), [0, 2, 4])
        self.assertEqual(_sample_indices(10, 3), [0, 4, 9])
        self.assertEqual(_sample_indices(10, 1), [0])

    @override_settings(
        AI_LARGE_FILE_BYTES=100,
        AI_LARGE_FILE_SAMPLE_CHARS=50,
        AI_LARGE_FILE_SAMPLE_PAGES=2,
    )
    def test_large_file_limits_apply_only_above_threshold(self):
        self.assertEqual(_large_file_limits(100), (None, None))
        self.assertEqual(_large_file_limits(101), (50, 2))

    def test_docx_sampling_caps_text(self):
        data = build_docx_paragraphs(
            ["Первая часть материала. " * 5, "Вторая часть материала. " * 5, "ХВОСТ"]
        )
        text = _extract_docx(data, "doc.docx", max_chars=30)
        self.assertLessEqual(len(text), 30)
        self.assertNotIn("ХВОСТ", text)

    def test_pptx_sampling_limits_slides(self):
        data = build_pptx_slides(["Слайд один", "Слайд два", "Слайд три"])
        text = _extract_pptx(data, "deck.pptx", slide_limit=1)
        self.assertIn("Слайд один", text)
        self.assertNotIn("Слайд два", text)

    def test_payload_content_accepts_text_parts(self):
        payload = {
            "choices": [
                {
                    "message": {
                        "content": [
                            {"type": "text", "text": "Первая часть"},
                            {"type": "text", "text": "Вторая часть"},
                        ]
                    }
                }
            ]
        }
        content = _payload_content(payload)
        self.assertIn("Первая часть", content)
        self.assertIn("Вторая часть", content)


@override_settings(**AI_CONFIG)
class AISuggestModelDefaultsTests(TestCase):
    """Неизменность существующей загрузки: новые поля не ломают payload."""

    @classmethod
    def setUpTestData(cls):
        sync_roles()
        cls.catalog = create_catalog()
        cls.moderator = create_moderator()
        cls.material_type, _ = MaterialType.objects.get_or_create(
            slug="seminary", defaults={"name": "Семинары"}
        )

    def test_bulk_payload_without_ai_fields_still_works(self):
        self.client.force_login(self.moderator)
        _, _, slot, material_type = self.catalog
        # Поля AI отсутствуют: форма не должна требовать их при сохранении.
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            response = self.client.post(
                reverse("content:bulk_new_materials"),
                {
                    "semester_discipline": slot.pk,
                    "material_type": material_type.pk,
                    "form-TOTAL_FORMS": "1",
                    "form-INITIAL_FORMS": "0",
                    "form-MIN_NUM_FORMS": "0",
                    "form-MAX_NUM_FORMS": "1000",
                    "form-0-title": "Материал",
                    "form-0-content": "",
                    "form-0-material_type": "",
                    "form-0-file": SimpleUploadedFile("x.txt", b"payload"),
                },
            )
        self.assertRedirects(response, reverse("content:library"))
        self.assertEqual(ArticleVersion.objects.filter(article__author=self.moderator).count(), 1)
