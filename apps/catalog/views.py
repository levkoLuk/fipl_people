import logging

from django import forms
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, F, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
from apps.catalog.search import match_text
from apps.content.ai import ai_suggestions_available
from apps.content.forms import TabUploadForm
from apps.content import rag
from apps.content.models import ArticleVersion
from apps.content.services import InvalidStatusTransition, submit_uploaded_materials
from config.media import MediaWriteError


MATERIAL_TAB_LABELS = {
    "lektsii": "Лекции",
    "seminary": "Семинары",
    "dopolnitelnaya-literatura": "Доп. литература",
    "ekzamenatsionnye-bilety": "Экзамен",
    "kontrolnye-raboty": "Контрольные",
}
UPLOAD_PERMISSIONS = (
    "content.add_article",
    "content.add_articleversion",
    "content.add_fileattachment",
    "content.change_articleversion",
)

logger = logging.getLogger(__name__)


class SearchForm(forms.Form):
    q = forms.CharField(
        max_length=120,
        required=False,
        label="Что ищем?",
        widget=forms.TextInput(attrs={"type": "search", "placeholder": "Например, фонема"}),
    )
    semester = forms.ModelChoiceField(
        queryset=Semester.objects.filter(is_active=True),
        to_field_name="number",
        required=False,
        empty_label="Все семестры",
        label="Семестр",
    )
    discipline = forms.ModelChoiceField(
        queryset=Discipline.objects.filter(
            is_active=True, semester_links__semester__is_active=True
        ).distinct(),
        to_field_name="slug",
        required=False,
        empty_label="Все дисциплины",
        label="Дисциплина",
    )


def _semester_cards():
    return Semester.objects.filter(is_active=True).annotate(
        discipline_count=Count(
            "discipline_links",
            filter=Q(discipline_links__discipline__is_active=True),
            distinct=True,
        ),
        material_count=Count(
            "discipline_links__versions",
            filter=Q(discipline_links__versions__in=ArticleVersion.objects.public()),
        ),
    )


def _catalog_links():
    return (
        SemesterDiscipline.objects.filter(semester__is_active=True, discipline__is_active=True)
        .select_related("discipline", "semester")
        .annotate(material_count=Count("versions", filter=Q(versions__in=ArticleVersion.objects.public())))
    )


def _materials():
    return ArticleVersion.objects.for_catalog().public().order_by("-published_at", "-pk")


def _material_tabs(materials):
    counts = dict(materials.values_list("material_type_id").annotate(total=Count("pk")).order_by())
    tabs = {
        slug: {"slug": slug, "name": name, "total": 0, "upload_type": None}
        for slug, name in MATERIAL_TAB_LABELS.items()
    }
    # Сохраняем вкладки других типов, если по ним уже есть публикации.
    material_types = MaterialType.objects.filter(Q(slug__in=tabs) | Q(pk__in=counts))
    for material_type in material_types:
        slug = material_type.slug
        tabs[slug] = {
            "slug": slug,
            "name": MATERIAL_TAB_LABELS.get(slug, material_type.name),
            "total": counts.get(material_type.pk, 0),
            "upload_type": material_type if material_type.is_active else None,
        }
    return tabs


@require_safe
def home(request):
    semesters = list(_semester_cards())
    return render(request, "home.html", {
        "semesters": semesters[:4],
        "semester_count": len(semesters),
        "discipline_count": _catalog_links().order_by().values("discipline_id").distinct().count(),
        "material_count": sum(semester.material_count for semester in semesters),
        "recent_materials": _materials()[:3],
    })


@require_safe
def catalog_home(request):
    return render(request, "catalog/catalog_home.html", {"semesters": _semester_cards()})


@require_safe
def semester_detail(request, number):
    semester = get_object_or_404(_semester_cards(), number=number)
    links = _catalog_links().filter(semester=semester).order_by("discipline__name", "pk")
    return render(request, "catalog/semester_detail.html", {"semester": semester, "links": links})


@require_safe
def disciplines_list(request):
    links = _catalog_links().order_by("semester__number")
    disciplines = (
        Discipline.objects.filter(is_active=True, semester_links__semester__is_active=True)
        .distinct()
        .prefetch_related(Prefetch("semester_links", queryset=links, to_attr="catalog_links"))
        .order_by("name", "pk")
    )
    return render(request, "catalog/disciplines.html", {"disciplines": disciplines})


@require_http_methods(["GET", "HEAD", "POST"])
def discipline_detail(request, slug, number=None):
    links = _catalog_links().filter(discipline__slug=slug)
    selected = get_object_or_404(links, semester__number=number) if number is not None else None
    semester = selected.semester if selected else None
    links = list(links)
    if not links:
        raise Http404("Дисциплина не найдена")

    discipline = links[0].discipline
    materials = _materials().filter(semester_discipline__discipline=discipline)
    if selected:
        materials = materials.filter(semester_discipline=selected)

    tabs = _material_tabs(materials)
    show_about = request.GET.get("section") == "about"
    active_tab = None if show_about else tabs.get(request.GET.get("type"))
    if active_tab:
        type_slug = active_tab["slug"]
        materials = materials.filter(material_type__slug=type_slug)
        if type_slug in MaterialType.NUMBERED_SLUGS:
            materials = materials.order_by(F("lesson_number").asc(nulls_last=True), "-published_at", "-pk")

    slot = selected or (links[0] if len(links) == 1 else None)
    upload_type = active_tab["upload_type"] if active_tab else None
    signed_in = request.user.is_authenticated
    can_upload = upload_type is not None and (not signed_in or request.user.has_perms(UPLOAD_PERMISSIONS))
    upload_url = None
    if slot and upload_type:
        upload_url = reverse(
            "catalog:semester_discipline",
            args=[slot.semester.number, discipline.slug],
            query={"type": upload_type.slug, "upload": "1"},
        )

    post = request.method == "POST"
    if post:
        if selected is None or upload_url is None:
            raise Http404("Раздел для загрузки файлов не найден")
        if not signed_in:
            return redirect_to_login(upload_url)
        if not can_upload:
            raise PermissionDenied

    upload_form = None
    if upload_url and signed_in and can_upload:
        upload_form = TabUploadForm(
            request.POST if post else None,
            request.FILES if post else None,
            numbered=upload_type.slug in MaterialType.NUMBERED_SLUGS,
            can_publish=request.user.can_publish_immediately,
        )
        if post and upload_form.is_valid():
            publish_now = upload_form.cleaned_data.get("publish_now", False)
            try:
                submit_uploaded_materials(
                    request.user, slot, upload_type, upload_form.cleaned_data["uploads"],
                    lesson_number=upload_form.cleaned_data.get("lesson_number"),
                    content=upload_form.cleaned_data.get("content", ""),
                    publish_now=publish_now,
                )
            except (InvalidStatusTransition, ValidationError, MediaWriteError) as exc:
                upload_form.add_error(None, str(exc))
            else:
                if publish_now:
                    messages.success(request, "Файлы опубликованы в каталоге.")
                else:
                    messages.success(request, "Файлы отправлены на проверку. После публикации они появятся в этом разделе.")
                return redirect(upload_url)

    return render(request, "catalog/discipline_detail.html", {
        "discipline": discipline,
        "semester": semester,
        "links": links,
        "tabs": tabs.values(),
        "active_tab": active_tab,
        "show_about": show_about,
        "can_upload": can_upload,
        "upload_url": upload_url,
        "upload_form": upload_form,
        "show_upload_form": post or request.GET.get("upload") == "1",
        "ai_suggestions_available": ai_suggestions_available(),
        "ai_max_file_bytes": settings.AI_MAX_FILE_BYTES,
        "total": sum(tab["total"] for tab in tabs.values()),
        "page_obj": None if show_about else Paginator(materials, 12).get_page(request.GET.get("page")),
    }, status=400 if post else 200)


def _apply_search_filters(queryset, form):
    if form.cleaned_data["semester"]:
        queryset = queryset.filter(
            semester_discipline__semester=form.cleaned_data["semester"]
        )
    if form.cleaned_data["discipline"]:
        queryset = queryset.filter(
            semester_discipline__discipline=form.cleaned_data["discipline"]
        )
    return queryset


def _keyword_materials(form):
    materials = _materials()
    materials = match_text(
        materials,
        form.cleaned_data["q"],
        "title",
        "content",
        "semester_discipline__discipline__name",
    )
    return _apply_search_filters(materials, form)


def _hybrid_materials(form):
    """Гибридная выдача: векторные кандидаты + ключевые слова через RRF.

    Возвращает список редакций в порядке слияния. Вызывающий код обязан
    обработать исключение и откатиться к ключевому поиску.
    """
    query = form.cleaned_data["q"]
    if not query:
        return None

    public_versions = _apply_search_filters(
        ArticleVersion.objects.public(), form
    )
    task_type = str(getattr(settings, "AI_EMBEDDING_TASK_QUERY", "")).strip()
    vectors = rag.embed_texts(
        [query],
        task_type=task_type,
        timeout=float(getattr(settings, "RAG_QUERY_TIMEOUT_SECONDS", 5)),
    )
    if not vectors:
        return None

    chunks = rag.vector_search(
        public_versions,
        vectors[0],
        limit=int(getattr(settings, "RAG_VECTOR_CANDIDATES", 50)),
    )
    best_chunk = {}
    vector_articles: list[int] = []
    for chunk in chunks:
        article_id = chunk.version.article_id
        if article_id not in best_chunk:
            best_chunk[article_id] = chunk
            vector_articles.append(article_id)

    keyword_articles = list(
        _keyword_materials(form).values_list("article_id", flat=True)[
            : int(getattr(settings, "RAG_KEYWORD_CANDIDATES", 50))
        ]
    )
    if not vector_articles and not keyword_articles:
        return []

    limit = int(getattr(settings, "RAG_VECTOR_CANDIDATES", 50)) + int(
        getattr(settings, "RAG_KEYWORD_CANDIDATES", 50)
    )
    merged = rag.merge_rrf([vector_articles, keyword_articles], limit=limit)

    versions = {
        version.article_id: version
        for version in ArticleVersion.objects.for_catalog()
        .public()
        .filter(article_id__in=merged)
    }
    ordered = []
    for article_id in merged:
        version = versions.get(article_id)
        if version is None:
            continue
        chunk = best_chunk.get(article_id)
        if chunk is not None:
            version.search_snippet = rag.snippet_for_chunk(chunk)
            version.search_reference = rag.reference_for_chunk(chunk)
        ordered.append(version)
    return ordered


@require_safe
def search(request):
    form = SearchForm(request.GET)
    if not form.is_valid():
        materials = _materials().none()
        page_obj = Paginator(materials, 12).get_page(request.GET.get("page"))
    else:
        results = None
        if (
            form.cleaned_data["q"]
            and request.user.is_authenticated
            and rag.rag_available()
        ):
            try:
                results = _hybrid_materials(form)
            except Exception:
                logger.warning("RAG: поиск недоступен, используется ключевой")
                results = None

        if results is None:
            materials = _keyword_materials(form)
            page_obj = Paginator(materials, 12).get_page(request.GET.get("page"))
        else:
            page_obj = Paginator(
                results, int(getattr(settings, "RAG_RESULT_LIMIT", 12))
            ).get_page(request.GET.get("page"))

    return render(request, "catalog/search.html", {
        "form": form,
        "page_obj": page_obj,
    })
