from django import forms
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from apps.catalog.models import Discipline, Semester, SemesterDiscipline
from apps.catalog.search import match_text
from apps.content.models import ArticleVersion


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


@require_safe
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

    tabs = list(
        materials.values("material_type__slug", "material_type__name")
        .annotate(total=Count("pk"))
        .order_by("material_type__name")
    )
    selected_type = request.GET.get("type", "")
    active_tab = next((tab for tab in tabs if tab["material_type__slug"] == selected_type), None)
    if active_tab:
        materials = materials.filter(material_type__slug=selected_type)

    return render(request, "catalog/discipline_detail.html", {
        "discipline": discipline,
        "semester": semester,
        "links": links,
        "tabs": tabs,
        "active_tab": active_tab,
        "total": sum(tab["total"] for tab in tabs),
        "page_obj": Paginator(materials, 12).get_page(request.GET.get("page")),
    })


@require_safe
def search(request):
    form = SearchForm(request.GET)
    materials = _materials()
    if form.is_valid():
        query = form.cleaned_data["q"]
        materials = match_text(materials, query, "title", "content", "semester_discipline__discipline__name")
        if form.cleaned_data["semester"]:
            materials = materials.filter(semester_discipline__semester=form.cleaned_data["semester"])
        if form.cleaned_data["discipline"]:
            materials = materials.filter(semester_discipline__discipline=form.cleaned_data["discipline"])
    else:
        materials = materials.none()

    return render(request, "catalog/search.html", {
        "form": form,
        "page_obj": Paginator(materials, 12).get_page(request.GET.get("page")),
    })
